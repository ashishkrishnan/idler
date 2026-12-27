from __future__ import annotations

import asyncio
import hmac
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from croniter import croniter
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .config import Config, JobSpec, Strict
from .engine import Engine, next_cron
from .store import TERMINAL, Job, Store

MAX_WAIT = 300
WEB = Path(__file__).parent / "web"


def title(spec: JobSpec) -> str:
    said = [m.get("content") for m in spec.messages or [] if m.get("role") == "user"]
    text = (
        spec.prompt
        or next((c for c in reversed(said) if isinstance(c, str)), None)
        or (spec.input if isinstance(spec.input, str) else None)
        or spec.audio_url
        or spec.image_url
        or spec.kind
    )
    line = " ".join(text.split())
    return line if len(line) <= 120 else line[:117] + "..."


def row(job: Job) -> dict[str, Any]:
    return {**job.public(), "kind": job.spec.kind, "title": title(job.spec), "route": job.spec.route}


class JobIn(JobSpec):
    template: str | None = None


class ScheduleIn(Strict):
    cron: str
    template: str | None = None
    job: JobSpec = JobSpec()


class Heartbeat(BaseModel):
    node: str
    busy: bool = False
    reasons: list[str] = []
    os: str | None = None


def create_app(
    cfg: Config,
    store: Store | None = None,
    engine: Engine | None = None,
    run_engine: bool = True,
) -> FastAPI:
    store = store or Store(cfg.hub.database)
    client = httpx.AsyncClient() if engine is None else None
    engine = engine or Engine(cfg, store, client)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine.start()
        loop = asyncio.create_task(engine.run()) if run_engine else None
        yield
        if loop:
            loop.cancel()
        await engine.stop()
        if client:
            await client.aclose()

    def authorize(request: Request) -> None:
        key = cfg.hub.api_key
        if not key:
            return
        given = request.headers.get("authorization", "")
        if not hmac.compare_digest(given.encode(), f"Bearer {key}".encode()):
            raise HTTPException(401, "missing or wrong API key")

    app = FastAPI(title="Idler", version=__version__, lifespan=lifespan)
    app.state.engine = engine
    app.state.store = store
    secured = [Depends(authorize)]

    def node_or_404(name: str) -> None:
        if name not in engine.nodes:
            raise HTTPException(404, f"unknown node {name!r}")

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @app.get("/", dependencies=secured)
    async def overview() -> dict[str, Any]:
        return {"version": __version__, "jobs": store.counts(), "nodes": engine.snapshot()}

    @app.get("/summary", dependencies=secured)
    async def summary(window: str = Query("today", pattern="^(today|24h)$")) -> dict[str, Any]:
        now = engine.clock()
        if window == "24h":
            since = now - 86400
        else:
            since = datetime.fromtimestamp(now).astimezone().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        waiting = store.waiting()
        running = store.list("running", 500)
        nodes = engine.snapshot()
        for node in nodes:
            node_cfg = cfg.nodes[node["name"]]
            node["can_wake"] = node_cfg.wake is not None
            node["can_sleep"] = node_cfg.shutdown is not None
        return {
            "version": __version__,
            "now": now,
            "since": since,
            "window": window,
            "counts": {"queued": len(waiting), "running": len(running), "done": 0, "failed": 0, "cancelled": 0}
            | store.counts_since(since),
            "nodes": nodes,
            "running": [row(job) for job in running],
            "queued": [
                {**row(job), "waiting_node": node, "waiting_on": reason}
                for job in waiting
                for node, reason in [engine.waiting_on(job)]
            ],
            "finished": [row(job) for job in store.finished_since(since)],
            "schedules": [schedule.public() for schedule in store.schedules()],
        }

    @app.post("/jobs", status_code=202, dependencies=secured)
    async def submit(body: JobIn, wait: float = Query(0, ge=0, le=MAX_WAIT)) -> dict[str, Any]:
        spec = JobSpec(**body.model_dump(exclude_unset=True, exclude={"template"}))
        try:
            job = engine.submit(spec, body.template, source="api")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        deadline = asyncio.get_running_loop().time() + wait
        while job.state not in TERMINAL and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.2)
            job = store.get(job.id)
        return job.public()

    @app.get("/jobs", dependencies=secured)
    async def list_jobs(
        state: str | None = None, client: str | None = None, limit: int = Query(50, ge=1, le=500)
    ) -> list[dict[str, Any]]:
        return [job.public() for job in store.list(state, limit, client)]

    @app.get("/jobs/{job_id}", dependencies=secured)
    async def get_job(job_id: str) -> dict[str, Any]:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(404, "unknown job")
        return job.public(full=True)

    @app.delete("/jobs/{job_id}", dependencies=secured)
    async def cancel_job(job_id: str) -> dict[str, Any]:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(404, "unknown job")
        if not engine.cancel(job_id):
            raise HTTPException(409, f"job is already {job.state}")
        return store.get(job_id).public()

    @app.get("/nodes", dependencies=secured)
    async def nodes() -> list[dict[str, Any]]:
        return engine.snapshot()

    @app.post("/nodes/{name}/wake", dependencies=secured)
    async def wake(name: str) -> dict[str, str]:
        node_or_404(name)
        try:
            await engine.wake(name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"status": "wake sent"}

    @app.post("/nodes/{name}/sleep", dependencies=secured)
    async def sleep(name: str) -> dict[str, str]:
        node_or_404(name)
        try:
            await engine.sleep(name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"status": "sleep sent"}

    @app.get("/schedules", dependencies=secured)
    async def schedules() -> list[dict[str, Any]]:
        return [schedule.public() for schedule in store.schedules()]

    @app.post("/schedules", status_code=201, dependencies=secured)
    async def add_schedule(body: ScheduleIn) -> dict[str, Any]:
        if not croniter.is_valid(body.cron):
            raise HTTPException(400, f"invalid cron expression {body.cron!r}")
        try:
            spec = cfg.expand(body.job, body.template)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return store.add_schedule(body.cron, spec, next_cron(body.cron, engine.clock())).public()

    @app.delete("/schedules/{schedule_id}", dependencies=secured)
    async def delete_schedule(schedule_id: str) -> dict[str, str]:
        if not store.delete_schedule(schedule_id):
            raise HTTPException(404, "unknown schedule, or one defined in the config file")
        return {"status": "deleted"}

    @app.post("/agent/heartbeat", dependencies=secured)
    async def heartbeat(body: Heartbeat) -> dict[str, Any]:
        node_or_404(body.node)
        return engine.heartbeat(body.node, body.busy, body.reasons, body.os)

    app.mount("/dashboard", StaticFiles(directory=WEB, html=True), name="dashboard")
    return app
