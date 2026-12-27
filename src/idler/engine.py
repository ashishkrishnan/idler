from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx
from croniter import croniter

from . import runner
from .config import Config, JobSpec, Node
from .notify import Notifier
from .power import Power
from .store import Job, Store

log = logging.getLogger("idler")

SLEEP_RESEND = 120
PROBE_TIMEOUT = 3
ELSEWHERE_RECHECK = 60
OWN_LOAD_GRACE = 30
WAITING_ON = {
    "online": "waiting for a slot on {node}",
    "in_use": "{node} is in use",
    "waking": "waking {node}",
    "going_to_sleep": "{node} is going to sleep",
    "no_endpoint": "{node} is on but its model server is not answering",
    "unreachable": "{node} did not wake",
    "offline": "{node} is asleep",
}


def next_cron(cron: str, now: float) -> float:
    return croniter(cron, datetime.fromtimestamp(now).astimezone()).get_next(float)


class NodeRuntime:
    def __init__(self, name: str, cfg: Node):
        self.name = name
        self.cfg = cfg
        self.online = cfg.always_on
        self.failures = 0
        self.last_probe = 0.0
        self.discovered: list[str] = []
        self.running: dict[str, asyncio.Task] = {}
        self.waking_since: float | None = None
        self.wake_sent_at = 0.0
        self.wake_blocked_until = 0.0
        self.wake_reply: str | None = None
        self.wake_alerted = False
        self.restarting = False
        self.elsewhere = False
        self.woken_by_us = False
        self.last_active = 0.0
        self.sleep_sent_at = 0.0
        self.agent_seen = 0.0
        self.agent_busy = False
        self.agent_reasons: list[str] = []
        self.agent_os: str | None = None
        self.pending_action: str | None = None

    def agent_alive(self, now: float, ttl: float) -> bool:
        return self.agent_seen > 0 and now - self.agent_seen <= ttl

    def in_use(self, now: float, ttl: float) -> bool:
        return self.agent_busy and self.agent_alive(now, ttl)

    def going_down(self, now: float) -> bool:
        return self.sleep_sent_at > 0 and now - self.sleep_sent_at < SLEEP_RESEND

    def supports(self, model: str) -> bool:
        known = self.cfg.models or self.discovered
        return not known or model in known or f"{model}:latest" in known

    def status(self, now: float, ttl: float) -> str:
        if self.in_use(now, ttl):
            return "in_use"
        if self.online:
            return "going_to_sleep" if self.going_down(now) else "online"
        if self.waking_since is not None:
            return "waking"
        if self.agent_alive(now, ttl) or self.elsewhere:
            return "no_endpoint"
        if now < self.wake_blocked_until:
            return "unreachable"
        return "offline"


class Engine:
    def __init__(
        self,
        cfg: Config,
        store: Store,
        client: httpx.AsyncClient,
        power: Power | None = None,
        notifier: Notifier | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.cfg = cfg
        self.store = store
        self.client = client
        self.power = power or Power(client)
        self.notifier = notifier or Notifier(client, cfg.hub.notify_webhook)
        self.clock = clock
        self.nodes = {name: NodeRuntime(name, node) for name, node in cfg.nodes.items()}
        self._nudge = asyncio.Event()
        self._background: set[asyncio.Task] = set()
        self._started = clock()

    def start(self) -> None:
        now = self.clock()
        self._started = now
        recovered = self.store.recover(now)
        if recovered:
            log.info("requeued %d jobs interrupted by the last shutdown", recovered)
        self.store.clear_config_schedules()
        for schedule in self.cfg.schedules:
            self.store.add_schedule(
                schedule.cron, self.cfg.schedule_spec(schedule), next_cron(schedule.cron, now), "config"
            )

    async def run(self) -> None:
        while True:
            self._nudge.clear()
            try:
                await self.tick()
            except Exception:
                log.exception("tick failed")
            try:
                await asyncio.wait_for(self._nudge.wait(), self.cfg.hub.tick)
            except TimeoutError:
                pass

    async def stop(self) -> None:
        await self.drain(cancel=True)

    async def drain(self, cancel: bool = False) -> None:
        tasks = [task for node in self.nodes.values() for task in node.running.values()]
        if cancel:
            for task in tasks:
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def submit(self, spec: JobSpec, template: str | None = None, source: str | None = None) -> Job:
        job = self.store.add(self.cfg.expand(spec, template), self.clock(), source)
        self._nudge.set()
        return job

    def cancel(self, job_id: str) -> bool:
        if not self.store.finish(job_id, "cancelled", self.clock()):
            return False
        for node in self.nodes.values():
            task = node.running.get(job_id)
            if task:
                task.cancel()
        return True

    def heartbeat(self, name: str, busy: bool, reasons: list[str], os_name: str | None) -> dict[str, Any]:
        node = self.nodes[name]
        now = self.clock()
        own_load = bool(node.running) or now - node.last_active < OWN_LOAD_GRACE
        if busy and own_load and all(reason.startswith("gpu") for reason in reasons):
            busy = False
        node.agent_seen = now
        node.agent_busy = busy
        node.agent_reasons = reasons
        node.agent_os = os_name
        action, node.pending_action = node.pending_action, None
        if busy:
            self._nudge.set()
        return {"running": len(node.running), "action": action}

    def snapshot(self) -> list[dict[str, Any]]:
        now = self.clock()
        ttl = self.cfg.hub.agent_ttl
        return [
            {
                "name": node.name,
                "status": node.status(now, ttl),
                "endpoint": node.cfg.endpoint,
                "models": node.cfg.models or node.discovered,
                "running": len(node.running),
                "concurrency": node.cfg.concurrency,
                "sleeps_when_idle": bool(
                    node.cfg.shutdown and (node.woken_by_us or not node.cfg.shutdown.only_if_woken)
                ),
                "agent": {
                    "seen_seconds_ago": round(now - node.agent_seen, 1),
                    "busy": node.agent_busy,
                    "reasons": node.agent_reasons,
                    "os": node.agent_os,
                }
                if node.agent_alive(now, ttl)
                else None,
            }
            for node in self.nodes.values()
        ]

    def waiting_on(self, job: Job) -> tuple[str | None, str]:
        now = self.clock()
        try:
            candidates = self.cfg.candidates(job.spec)
        except ValueError as exc:
            return None, str(exc)
        if not candidates:
            return None, "no node can run it"
        name = candidates[0].node
        if job.not_before > now:
            return name, f"retrying in {round(job.not_before - now)}s"
        status = self.nodes[name].status(now, self.cfg.hub.agent_ttl)
        return name, WAITING_ON.get(status, "{node} is " + status).format(node=name)

    async def wake(self, name: str) -> None:
        node = self.nodes[name]
        if not node.cfg.wake:
            raise ValueError(f"node {name!r} has no wake settings")
        await self._send_wake(node, self.clock(), manual=True)

    async def sleep(self, name: str) -> None:
        node = self.nodes[name]
        if not node.cfg.shutdown:
            raise ValueError(f"node {name!r} has no shutdown settings")
        await self._send_sleep(node, self.clock())

    async def tick(self) -> None:
        now = self.clock()
        await self._probe(now)
        self._fire_schedules(now)
        if now - self._started < self.cfg.hub.startup_grace:
            return
        self._preempt(now)
        demand, wanted = self._dispatch(now)
        await self._wake(wanted, now)
        await self._sleep(demand, now)

    async def _probe(self, now: float) -> None:
        interval = self.cfg.hub.probe_interval
        due = [
            node
            for node in self.nodes.values()
            if not node.cfg.always_on
            and now - node.last_probe >= (min(interval, 2) if node.waking_since is not None else interval)
        ]
        await asyncio.gather(*(self._probe_one(node, now) for node in due))

    async def _probe_one(self, node: NodeRuntime, now: float) -> None:
        node.last_probe = now
        headers = {"Authorization": f"Bearer {node.cfg.api_key}"} if node.cfg.api_key else {}
        try:
            response = await self.client.get(f"{node.cfg.endpoint}/models", headers=headers, timeout=PROBE_TIMEOUT)
            up = response.status_code == 200
            models = [item["id"] for item in response.json().get("data", [])] if up else []
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            up, models = False, []
        if up:
            node.failures = 0
            node.discovered = models
            node.waking_since = None
            node.wake_alerted = False
            node.restarting = False
            node.elsewhere = False
            if not node.online:
                log.info("node %s is online", node.name)
                node.online = True
                node.last_active = now
                node.sleep_sent_at = 0.0
            return
        node.failures += 1
        if node.online and node.failures >= 2:
            log.info("node %s went offline", node.name)
            node.online = False
            node.woken_by_us = False
            node.sleep_sent_at = 0.0
            node.discovered = []

    def _fire_schedules(self, now: float) -> None:
        for schedule in self.store.due_schedules(now):
            try:
                self.submit(schedule.spec, source=f"schedule:{schedule.id}")
            except ValueError as exc:
                log.warning("schedule %s skipped: %s", schedule.id, exc)
            self.store.set_next_run(schedule.id, next_cron(schedule.cron, now))

    def _preempt(self, now: float) -> None:
        ttl = self.cfg.hub.agent_ttl
        for node in self.nodes.values():
            if not node.in_use(now, ttl):
                continue
            node.woken_by_us = False
            node.last_active = now
            if node.cfg.when_busy != "requeue":
                continue
            for job_id, task in list(node.running.items()):
                log.info("job %s preempted: %s is in use (%s)", job_id, node.name, ", ".join(node.agent_reasons))
                self.store.requeue(job_id, now, error=f"preempted: {node.name} in use", refund=True)
                task.cancel()

    def _dispatch(self, now: float) -> tuple[set[str], set[str]]:
        ttl = self.cfg.hub.agent_ttl
        demand: set[str] = set()
        wanted: set[str] = set()
        for job in self.store.queued(now):
            if job.spec.ttl is not None and now - job.created_at > job.spec.ttl:
                self.store.finish(job.id, "failed", now, error="expired before a node became available")
                self._spawn(self._report(job.id))
                continue
            try:
                candidates = self.cfg.candidates(job.spec)
            except ValueError as exc:
                self.store.finish(job.id, "failed", now, error=str(exc))
                self._spawn(self._report(job.id))
                continue
            eligible = [c for c in candidates if now - job.created_at >= c.after]
            demand.update(c.node for c in eligible)
            started = False
            for candidate in eligible:
                node = self.nodes[candidate.node]
                if (
                    node.online
                    and not node.in_use(now, ttl)
                    and not node.going_down(now)
                    and len(node.running) < node.cfg.concurrency
                    and node.supports(candidate.model)
                    and self.store.start(job.id, node.name, candidate.model, now)
                ):
                    node.running[job.id] = asyncio.create_task(self._run_job(job, node, candidate.model))
                    started = True
                    break
            if started:
                continue
            waited = now - job.created_at
            busy_ahead = False
            for candidate in eligible:
                node = self.nodes[candidate.node]
                if node.in_use(now, ttl):
                    continue
                if node.waking_since is not None:
                    break
                if node.online:
                    busy_ahead = True
                    continue
                if busy_ahead and (candidate.wake_after is None or waited < candidate.wake_after):
                    break
                if node.agent_alive(now, ttl) and not (node.cfg.wake and node.cfg.wake.restart_url):
                    continue
                if node.cfg.wake and now >= node.wake_blocked_until:
                    wanted.add(node.name)
                    break
        return demand, wanted

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _run_job(self, job: Job, node: NodeRuntime, model: str) -> None:
        log.info("job %s started on %s (%s)", job.id, node.name, model)
        finished = False
        try:
            text, response = await runner.execute(self.client, node.cfg, model, job.spec)
            finished = self.store.finish(job.id, "done", self.clock(), result=text, response=response)
        except asyncio.CancelledError:
            self.store.requeue(job.id, self.clock(), refund=True)
        except runner.Retryable as exc:
            finished = self._retry_or_fail(job, str(exc))
        except Exception as exc:
            finished = self.store.finish(job.id, "failed", self.clock(), error=str(exc))
        finally:
            node.running.pop(job.id, None)
            node.last_active = self.clock()
            self._nudge.set()
        if finished:
            await self._report(job.id)

    def _retry_or_fail(self, job: Job, error: str) -> bool:
        now = self.clock()
        attempts = job.attempts + 1
        limit = job.spec.max_attempts or self.cfg.hub.max_attempts
        if attempts < limit:
            log.info("job %s attempt %d failed, retrying: %s", job.id, attempts, error)
            self.store.requeue(job.id, now + self.cfg.hub.retry_backoff * attempts, error=error)
            return False
        return self.store.finish(job.id, "failed", now, error=error)

    async def _report(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None:
            return
        log.info("job %s %s", job.id, job.state)
        if job.spec.callback_url:
            await self.notifier.callback(job.spec.callback_url, job.public())
        if job.state == "failed":
            await self.notifier.alert(f"job {job.id} failed: {job.error}")

    async def _send_wake(self, node: NodeRuntime, now: float, manual: bool = False) -> None:
        node.wake_sent_at = now
        if node.waking_since is None:
            node.waking_since = now
            node.woken_by_us = not manual
            log.info("waking node %s", node.name)
        self._spawn(self._do_wake(node))

    async def _do_wake(self, node: NodeRuntime) -> None:
        try:
            node.wake_reply = await self.power.wake(node.cfg.wake)
        except Exception as exc:
            node.wake_reply = None
            log.warning("wake of %s failed: %r", node.name, exc)

    async def _guard(self, what: str, action) -> None:
        try:
            await action
        except Exception as exc:
            log.warning("%s failed: %r", what, exc)

    async def _begin_wake(self, node: NodeRuntime, now: float) -> None:
        wake = node.cfg.wake
        agent_idle = node.agent_alive(now, self.cfg.hub.agent_ttl)
        powered = wake.status_url is not None and await self.power.target_power(wake) == "on"
        if not agent_idle and not powered:
            node.elsewhere = False
            await self._send_wake(node, now)
            return
        if wake.restart_url and agent_idle:
            log.info("restarting node %s into its model server OS", node.name)
            node.waking_since = now
            node.wake_sent_at = now
            node.restarting = True
            node.woken_by_us = True
            self._spawn(self._guard(f"restart of {node.name}", self.power.restart(wake)))
            return
        node.elsewhere = True
        node.wake_blocked_until = now + ELSEWHERE_RECHECK
        if not node.wake_alerted:
            node.wake_alerted = True
            await self.notifier.alert(
                f"node {node.name} is powered on but its endpoint is not answering; "
                "it may be running another OS, so jobs for it will wait"
            )

    async def _wake(self, wanted: set[str], now: float) -> None:
        for name in wanted:
            await self._begin_wake(self.nodes[name], now)
        for node in self.nodes.values():
            if node.waking_since is None or node.online or not node.cfg.wake:
                continue
            wake = node.cfg.wake
            timeout = wake.restart_timeout if node.restarting else wake.timeout
            if now - node.waking_since > timeout:
                restarted = node.restarting
                node.waking_since = None
                node.restarting = False
                node.woken_by_us = False
                node.wake_blocked_until = now + wake.cooldown
                if not node.wake_alerted:
                    node.wake_alerted = True
                    if restarted:
                        problem = "did not come back from a restart"
                    elif node.wake_reply == "already_on":
                        problem = "is powered on but its endpoint did not answer"
                    else:
                        problem = "did not wake"
                    await self.notifier.alert(
                        f"node {node.name} {problem} within {timeout:.0f}s; retrying every {wake.cooldown:.0f}s"
                    )
            elif not node.restarting and now - node.wake_sent_at >= wake.resend:
                await self._send_wake(node, now)

    async def _send_sleep(self, node: NodeRuntime, now: float) -> None:
        node.sleep_sent_at = now
        log.info("putting node %s to sleep", node.name)
        if node.cfg.shutdown.via == "agent":
            node.pending_action = "sleep"
            return
        self._spawn(self._guard(f"sleep of {node.name}", self.power.sleep(node.cfg.shutdown)))

    async def _sleep(self, demand: set[str], now: float) -> None:
        for node in self.nodes.values():
            shutdown = node.cfg.shutdown
            if not shutdown or not node.online or node.running or node.name in demand:
                continue
            if shutdown.only_if_woken and not node.woken_by_us:
                continue
            if now - node.last_active < shutdown.after_idle or node.going_down(now):
                continue
            if shutdown.via == "agent" and not node.agent_alive(now, self.cfg.hub.agent_ttl):
                continue
            await self._send_sleep(node, now)
