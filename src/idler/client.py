from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

Printer = Callable[[str], None]


class ClientError(Exception):
    pass


def connect(hub: str, api_key: str | None) -> httpx.Client:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    return httpx.Client(base_url=hub.rstrip("/"), headers=headers, timeout=30)


def _call(http: httpx.Client, method: str, path: str, **kwargs: Any) -> Any:
    try:
        response = http.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        raise ClientError(f"cannot reach the hub at {http.base_url}: {exc}") from exc
    if response.status_code == 401:
        raise ClientError("the hub rejected the API key (set --api-key or IDLER_API_KEY)")
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ClientError(str(detail))
    return response.json()


def _is_url(value: str) -> bool:
    return value.startswith(("http://", "https://"))


def _encoded(path: str) -> str:
    try:
        return base64.b64encode(Path(path).read_bytes()).decode()
    except OSError as exc:
        raise ClientError(f"cannot read {path}: {exc}") from exc


def _age(timestamp: float | None, now: float) -> str:
    if not timestamp:
        return "-"
    seconds = max(0, int(now - timestamp))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds // size}{unit} ago"
    return f"{seconds}s ago"


def _table(rows: list[list[str]], out: Printer) -> None:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        out("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def _preview(job: dict[str, Any]) -> str:
    text = job.get("error") if job["state"] == "failed" else job.get("result")
    text = " ".join((text or "").split())
    return text if len(text) <= 60 else text[:57] + "..."


def build_job(args: argparse.Namespace, stdin: Callable[[], str] = sys.stdin.read) -> dict[str, Any]:
    job: dict[str, Any] = {}
    for field in ("route", "node", "model", "template", "system", "priority", "ttl", "client"):
        value = getattr(args, field)
        if value is not None:
            job[field] = value
    text = stdin().strip() if args.prompt == "-" else args.prompt
    if args.transcribe:
        job["kind"] = "transcription"
        job["audio_url" if _is_url(args.transcribe) else "audio"] = (
            args.transcribe if _is_url(args.transcribe) else _encoded(args.transcribe)
        )
    elif args.embed:
        if not text:
            raise ClientError("--embed needs text to embed")
        job["kind"] = "embeddings"
        job["input"] = text
    elif text:
        job["prompt"] = text
    if args.image:
        job["image_url" if _is_url(args.image) else "image"] = (
            args.image if _is_url(args.image) else _encoded(args.image)
        )
    return job


def _show(job: dict[str, Any], out: Printer) -> int:
    if job["state"] == "done":
        out(job.get("result") or "")
        return 0
    if job["state"] in ("failed", "cancelled"):
        out(f"{job['id']} {job['state']}" + (f": {job['error']}" if job.get("error") else ""))
        return 1
    where = f" on {job['node']}" if job.get("node") else ""
    out(f"{job['id']} {job['state']}{where}")
    return 0


def submit(http: httpx.Client, args: argparse.Namespace, out: Printer = print) -> int:
    wait = max(0.0, min(args.wait, 300.0))
    job = _call(http, "POST", "/jobs", params={"wait": wait}, json=build_job(args), timeout=wait + 30)
    if args.json:
        out(json.dumps(job, indent=2))
        return 0 if job["state"] != "failed" else 1
    return _show(job, out)


def jobs(http: httpx.Client, args: argparse.Namespace, out: Printer = print) -> int:
    params = {"limit": args.limit}
    params.update({key: value for key in ("state", "client") if (value := getattr(args, key, None))})
    found = _call(http, "GET", "/jobs", params=params)
    if args.json:
        out(json.dumps(found, indent=2))
        return 0
    if not found:
        out("no jobs")
        return 0
    now = time.time()
    named = any(j.get("client") for j in found)
    rows = [["ID", "STATE", "NODE", *(["CLIENT"] if named else []), "SUBMITTED", "RESULT"]]
    rows += [
        [
            j["id"],
            j["state"],
            j.get("node") or "-",
            *([j.get("client") or "-"] if named else []),
            _age(j["created_at"], now),
            _preview(j),
        ]
        for j in found
    ]
    _table(rows, out)
    return 0


def job(http: httpx.Client, args: argparse.Namespace, out: Printer = print) -> int:
    found = _call(http, "GET", f"/jobs/{args.id}")
    if args.json:
        out(json.dumps(found, indent=2))
        return 0
    return _show(found, out)


def cancel(http: httpx.Client, args: argparse.Namespace, out: Printer = print) -> int:
    found = _call(http, "DELETE", f"/jobs/{args.id}")
    out(f"{found['id']} {found['state']}")
    return 0


def nodes(http: httpx.Client, args: argparse.Namespace, out: Printer = print) -> int:
    found = _call(http, "GET", "/nodes")
    if args.json:
        out(json.dumps(found, indent=2))
        return 0
    rows = [["NODE", "STATUS", "JOBS", "AGENT", "MODELS"]]
    for node in found:
        agent = node.get("agent")
        if agent is None:
            seen = "-"
        elif agent["busy"]:
            seen = "in use: " + ", ".join(agent["reasons"])
        else:
            seen = "idle"
        models = ", ".join(node["models"][:4]) + (" ..." if len(node["models"]) > 4 else "")
        rows.append([node["name"], node["status"], f"{node['running']}/{node['concurrency']}", seen, models or "-"])
    _table(rows, out)
    return 0


def power(http: httpx.Client, args: argparse.Namespace, out: Printer = print) -> int:
    reply = _call(http, "POST", f"/nodes/{args.node}/{args.command}")
    out(f"{args.node}: {reply['status']}")
    return 0


COMMANDS = {"submit": submit, "jobs": jobs, "job": job, "cancel": cancel, "nodes": nodes, "wake": power, "sleep": power}
