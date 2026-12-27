import asyncio
import json

import httpx
import pytest

from idler.config import Config, JobSpec
from idler.engine import Engine, next_cron
from idler.store import Store


class FakePower:
    def __init__(self):
        self.wakes = []
        self.sleeps = []
        self.reply = "sent"
        self.target = None
        self.restarts = []

    async def target_power(self, wake):
        return self.target

    async def restart(self, wake):
        self.restarts.append(wake.restart_url)
        return "sent"

    async def wake(self, wake):
        self.wakes.append(wake.mac or wake.url)
        return self.reply

    async def sleep(self, shutdown):
        self.sleeps.append(shutdown.via)


class FakeNotifier:
    def __init__(self):
        self.alerts = []
        self.callbacks = []

    async def alert(self, text):
        self.alerts.append(text)

    async def callback(self, url, job):
        self.callbacks.append((url, job))


class World:
    def __init__(self, nodes, routes=None, hub=None, schedules=None, templates=None):
        self.cfg = Config.model_validate(
            {
                "hub": {"probe_interval": 0, "retry_backoff": 10, "startup_grace": 0, **(hub or {})},
                "nodes": nodes,
                "routes": routes or {},
                "templates": templates or {},
                "schedules": schedules or [],
            }
        )
        self.now = 1000.0
        self.up = set()
        self.models = {}
        self.statuses = []
        self.calls = []
        self.gate = None
        self.power = FakePower()
        self.notifier = FakeNotifier()
        self.store = Store()
        self.engine = Engine(
            self.cfg,
            self.store,
            httpx.AsyncClient(transport=httpx.MockTransport(self.handle)),
            self.power,
            self.notifier,
            clock=lambda: self.now,
        )
        self.engine.start()

    async def handle(self, request):
        host = request.url.host
        if host not in self.up:
            raise httpx.ConnectError("down")
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models.get(host, [])]})
        self.calls.append((host, json.loads(request.content)["model"]))
        if self.gate:
            await self.gate.wait()
        status = self.statuses.pop(0) if self.statuses else 200
        if status != 200:
            return httpx.Response(status, text="error")
        return httpx.Response(200, json={"choices": [{"message": {"content": f"from {host}"}}]})

    async def tick(self, advance=0.0, settle=True):
        self.now += advance
        await self.engine.tick()
        if settle:
            await self.engine.drain()
            await asyncio.sleep(0)

    def submit(self, **kwargs):
        kwargs.setdefault("prompt", "hi")
        return self.engine.submit(JobSpec(**kwargs))

    def job(self, job):
        return self.store.get(job.id)

    def beat(self, node, busy, reasons=("fullscreen",)):
        return self.engine.heartbeat(node, busy, list(reasons), "windows")


PC = {"endpoint": "http://pc/v1", "wake": {"mac": "aa:bb:cc:dd:ee:ff", "timeout": 60, "resend": 15, "cooldown": 300}}
PI = {"endpoint": "http://pi/v1"}
CLOUD = {"endpoint": "http://cloud/v1", "always_on": True}


async def test_job_runs_on_online_node():
    world = World({"pc": PC})
    world.up.add("pc")
    job = world.submit(node="pc", model="m", callback_url="http://hook/x")
    await world.tick()
    done = world.job(job)
    assert (done.state, done.result, done.node, done.attempts) == ("done", "from pc", "pc", 1)
    assert world.power.wakes == []
    assert world.notifier.callbacks[0][0] == "http://hook/x"


async def test_sleeping_node_is_woken_then_used():
    world = World({"pc": PC})
    job = world.submit(node="pc", model="m")
    await world.tick()
    assert world.power.wakes == ["aabbccddeeff"]
    assert world.engine.nodes["pc"].status(world.now, 45) == "waking"
    await world.tick(5)
    assert len(world.power.wakes) == 1
    await world.tick(15)
    assert len(world.power.wakes) == 2
    world.up.add("pc")
    await world.tick(5)
    assert world.job(job).state == "done"
    assert world.engine.nodes["pc"].woken_by_us


async def test_wake_timeout_alerts_and_cools_down():
    world = World({"pc": PC})
    job = world.submit(node="pc", model="m")
    await world.tick()
    await world.tick(61)
    assert "did not wake" in world.notifier.alerts[0]
    assert world.engine.nodes["pc"].status(world.now, 45) == "unreachable"
    sent = len(world.power.wakes)
    await world.tick(100)
    assert len(world.power.wakes) == sent
    await world.tick(250)
    assert len(world.power.wakes) == sent + 1
    assert world.job(job).state == "queued"


async def test_repeated_wake_failures_alert_once():
    world = World({"pc": PC})
    world.submit(node="pc", model="m")
    await world.tick()
    await world.tick(61)
    await world.tick(301)
    await world.tick(61)
    assert len(world.notifier.alerts) == 1


async def test_hook_saying_already_on_changes_the_alert():
    world = World({"pc": PC})
    world.power.reply = "already_on"
    world.submit(node="pc", model="m")
    await world.tick()
    await world.tick(61)
    assert "powered on but its endpoint did not answer" in world.notifier.alerts[0]


async def test_machine_running_without_endpoint_is_not_woken():
    routes = {"r": {"model": "m", "nodes": ["pc", "pi"]}}
    world = World({"pc": PC, "pi": {**PI, "wake": {"url": "http://plug/on"}}}, routes)
    world.beat("pc", False)
    world.submit(route="r")
    await world.tick()
    assert world.power.wakes == ["http://plug/on"]
    assert world.engine.nodes["pc"].status(world.now, 45) == "no_endpoint"


HOOKED = {
    "endpoint": "http://pc/v1",
    "wake": {"url": "http://plug/wake", "status_url": "http://plug/status", "timeout": 60, "cooldown": 300},
}
SWITCHABLE = {"endpoint": "http://pc/v1", "wake": {**HOOKED["wake"], "restart_url": "http://plug/restart", "restart_timeout": 400}}


async def test_controller_reporting_off_allows_wake():
    world = World({"pc": HOOKED})
    world.power.target = "off"
    world.submit(node="pc", model="m")
    await world.tick()
    assert world.power.wakes == ["http://plug/wake"]


async def test_controller_reporting_on_blocks_wake_and_alerts_once():
    routes = {"r": {"model": "m", "nodes": ["pc", "pi"]}}
    world = World({"pc": HOOKED, "pi": {**PI, "wake": {"url": "http://plug/pi"}}}, routes)
    world.power.target = "on"
    world.submit(route="r")
    await world.tick()
    assert world.power.wakes == []
    assert world.engine.nodes["pc"].status(world.now, 45) == "no_endpoint"
    await world.tick(1)
    assert world.power.wakes == ["http://plug/pi"]
    await world.tick(120)
    assert len(world.notifier.alerts) == 1
    assert "another OS" in world.notifier.alerts[0]


async def test_wake_resumes_once_controller_reports_off():
    world = World({"pc": HOOKED})
    world.power.target = "on"
    world.submit(node="pc", model="m")
    await world.tick()
    world.power.target = "off"
    await world.tick(61)
    assert world.power.wakes == ["http://plug/wake"]


async def test_controller_is_asked_again_before_every_wake():
    world = World({"pc": HOOKED})
    world.power.target = "off"
    first = world.submit(node="pc", model="m")
    await world.tick()
    world.up.add("pc")
    await world.tick(2)
    assert world.job(first).state == "done"
    world.up.discard("pc")
    await world.tick(2)
    await world.tick(2)
    world.power.target = "on"
    world.submit(node="pc", model="m")
    await world.tick(2)
    assert world.power.wakes == ["http://plug/wake"]
    assert world.engine.nodes["pc"].status(world.now, 45) == "no_endpoint"


async def test_idle_machine_in_other_os_is_restarted():
    world = World({"pc": SWITCHABLE})
    world.power.target = "on"
    world.beat("pc", False)
    job = world.submit(node="pc", model="m")
    await world.tick()
    assert world.power.restarts == ["http://plug/restart"]
    assert world.power.wakes == []
    assert world.engine.nodes["pc"].status(world.now, 45) == "waking"
    await world.tick(100)
    assert world.power.restarts == ["http://plug/restart"]
    assert world.power.wakes == []
    world.up.add("pc")
    await world.tick(5)
    assert world.job(job).state == "done"
    assert world.engine.nodes["pc"].woken_by_us


async def test_machine_in_use_in_other_os_is_never_restarted():
    world = World({"pc": SWITCHABLE})
    world.power.target = "on"
    world.beat("pc", True)
    world.submit(node="pc", model="m")
    await world.tick()
    assert world.power.restarts == []


async def test_no_restart_without_an_agent_report():
    world = World({"pc": SWITCHABLE})
    world.power.target = "on"
    world.submit(node="pc", model="m")
    await world.tick()
    assert world.power.restarts == []
    assert world.power.wakes == []


async def test_restart_timeout_alerts():
    world = World({"pc": SWITCHABLE})
    world.power.target = "on"
    world.beat("pc", False)
    world.submit(node="pc", model="m")
    await world.tick()
    await world.tick(200)
    assert world.notifier.alerts == []
    await world.tick(201)
    assert "did not come back from a restart" in world.notifier.alerts[0]


async def test_fallback_candidate_only_after_delay():
    routes = {"code": {"model": "m", "nodes": ["pc", {"node": "cloud", "model": "big", "after": "10m"}]}}
    world = World({"pc": PC, "cloud": CLOUD}, routes)
    world.up.add("cloud")
    job = world.submit(route="code")
    await world.tick()
    assert world.job(job).state == "queued"
    await world.tick(601)
    done = world.job(job)
    assert (done.state, done.node, done.model) == ("done", "cloud", "big")


async def test_earlier_candidate_preferred_when_both_ready():
    routes = {"r": {"model": "m", "nodes": ["pc", "pi"]}}
    world = World({"pc": PC, "pi": PI}, routes)
    world.up.update({"pc", "pi"})
    job = world.submit(route="r")
    await world.tick()
    assert world.job(job).node == "pc"


async def test_node_in_use_is_neither_used_nor_woken():
    world = World({"pc": PC})
    world.beat("pc", True)
    job = world.submit(node="pc", model="m")
    await world.tick()
    assert world.power.wakes == []
    world.up.add("pc")
    await world.tick(1)
    assert world.job(job).state == "queued"
    world.beat("pc", False)
    await world.tick(1)
    assert world.job(job).state == "done"


async def test_in_use_node_skipped_for_next_candidate():
    routes = {"r": {"model": "m", "nodes": ["pc", "pi"]}}
    world = World({"pc": PC, "pi": {**PI, "wake": {"url": "http://plug/on"}}}, routes)
    world.beat("pc", True)
    world.submit(route="r")
    await world.tick()
    assert world.power.wakes == ["http://plug/on"]


async def test_stale_agent_report_is_ignored():
    world = World({"pc": PC})
    world.up.add("pc")
    world.beat("pc", True)
    job = world.submit(node="pc", model="m")
    await world.tick(46)
    assert world.job(job).state == "done"


async def test_running_job_preempted_when_someone_sits_down():
    world = World({"pc": PC})
    world.up.add("pc")
    world.gate = asyncio.Event()
    job = world.submit(node="pc", model="m")
    await world.tick(settle=False)
    await asyncio.sleep(0.01)
    assert world.job(job).state == "running"
    world.beat("pc", True)
    await world.tick(1)
    preempted = world.job(job)
    assert (preempted.state, preempted.attempts) == ("queued", 0)
    assert "preempted" in preempted.error
    world.gate = None
    world.beat("pc", False)
    await world.tick(1)
    assert world.job(job).state == "done"
    assert len(world.calls) == 2


async def test_gpu_load_from_own_job_is_not_a_person():
    world = World({"pc": PC})
    world.up.add("pc")
    world.gate = asyncio.Event()
    job = world.submit(node="pc", model="m")
    await world.tick(settle=False)
    await asyncio.sleep(0.01)
    world.beat("pc", True, reasons=("gpu:97%",))
    await world.tick(1, settle=False)
    assert world.job(job).state == "running"
    world.beat("pc", True, reasons=("gpu:97%", "fullscreen"))
    await world.tick(1)
    assert world.job(job).state == "queued"
    world.gate.set()


async def test_gpu_load_without_own_job_blocks_node():
    world = World({"pc": PC})
    world.up.add("pc")
    await world.tick()
    await world.tick(31)
    world.beat("pc", True, reasons=("gpu:97%",))
    job = world.submit(node="pc", model="m")
    await world.tick(1)
    assert world.job(job).state == "queued"


async def test_when_busy_finish_lets_job_complete():
    world = World({"pc": {**PC, "when_busy": "finish"}})
    world.up.add("pc")
    world.gate = asyncio.Event()
    job = world.submit(node="pc", model="m")
    await world.tick(settle=False)
    await asyncio.sleep(0.01)
    world.beat("pc", True)
    await world.tick(1, settle=False)
    assert world.job(job).state == "running"
    world.gate.set()
    await world.engine.drain()
    assert world.job(job).state == "done"


async def test_server_error_retried_with_backoff():
    world = World({"pc": PC})
    world.up.add("pc")
    world.statuses = [500]
    job = world.submit(node="pc", model="m")
    await world.tick()
    assert (world.job(job).state, world.job(job).attempts) == ("queued", 1)
    await world.tick(5)
    assert world.job(job).state == "queued"
    await world.tick(6)
    assert (world.job(job).state, world.job(job).attempts) == ("done", 2)


async def test_retries_exhausted_fails_and_alerts():
    world = World({"pc": PC}, hub={"max_attempts": 2})
    world.up.add("pc")
    world.statuses = [500, 503]
    job = world.submit(node="pc", model="m")
    await world.tick()
    await world.tick(11)
    failed = world.job(job)
    assert (failed.state, failed.attempts) == ("failed", 2)
    assert job.id in world.notifier.alerts[0]


async def test_client_error_fails_immediately():
    world = World({"pc": PC})
    world.up.add("pc")
    world.statuses = [404]
    job = world.submit(node="pc", model="m")
    await world.tick()
    assert (world.job(job).state, world.job(job).attempts) == ("failed", 1)


async def test_concurrency_limit_respected():
    world = World({"pc": PC})
    world.up.add("pc")
    world.gate = asyncio.Event()
    first = world.submit(node="pc", model="m")
    second = world.submit(node="pc", model="m")
    await world.tick(settle=False)
    assert (world.job(first).state, world.job(second).state) == ("running", "queued")
    world.gate.set()
    await world.engine.drain()
    await world.tick()
    assert world.job(second).state == "done"


async def test_priority_runs_first():
    world = World({"pc": PC})
    world.up.add("pc")
    world.gate = asyncio.Event()
    low = world.submit(node="pc", model="m")
    high = world.submit(node="pc", model="m", priority=9)
    await world.tick(settle=False)
    assert (world.job(low).state, world.job(high).state) == ("queued", "running")
    world.gate.set()
    await world.engine.drain()


async def test_node_without_model_is_skipped():
    routes = {"r": {"model": "llava", "nodes": ["pc", "pi"]}}
    world = World({"pc": PC, "pi": PI}, routes)
    world.up.update({"pc", "pi"})
    world.models = {"pc": ["mistral"], "pi": ["llava:latest"]}
    job = world.submit(route="r")
    await world.tick()
    await world.tick()
    assert world.job(job).node == "pi"


async def test_job_expires_after_ttl():
    world = World({"pi": PI})
    job = world.submit(node="pi", model="m", ttl="1m")
    await world.tick()
    assert world.job(job).state == "queued"
    await world.tick(61)
    assert world.job(job).state == "failed"
    assert "expired" in world.job(job).error


async def test_cancel_queued_and_running():
    world = World({"pc": PC})
    queued = world.submit(node="pc", model="m")
    assert world.engine.cancel(queued.id)
    assert not world.engine.cancel(queued.id)
    world.up.add("pc")
    world.gate = asyncio.Event()
    running = world.submit(node="pc", model="m")
    await world.tick(settle=False)
    await asyncio.sleep(0.01)
    assert world.engine.cancel(running.id)
    await world.engine.drain()
    assert world.job(running).state == "cancelled"
    assert world.engine.nodes["pc"].running == {}


SLEEPY = {**PC, "shutdown": {"via": "url", "url": "http://plug/off", "after_idle": "5m"}}


async def test_node_we_woke_sleeps_after_idle():
    world = World({"pc": SLEEPY})
    job = world.submit(node="pc", model="m")
    await world.tick()
    world.up.add("pc")
    await world.tick(10)
    assert world.job(job).state == "done"
    await world.tick(200)
    assert world.power.sleeps == []
    await world.tick(101)
    assert world.power.sleeps == ["url"]
    await world.tick(30)
    assert world.power.sleeps == ["url"]
    assert world.engine.nodes["pc"].status(world.now, 45) == "going_to_sleep"
    world.up.discard("pc")
    await world.tick(5)
    await world.tick(5)
    node = world.engine.nodes["pc"]
    assert (node.online, node.woken_by_us) == (False, False)


async def test_node_started_by_hand_is_left_on():
    world = World({"pc": SLEEPY})
    world.up.add("pc")
    job = world.submit(node="pc", model="m")
    await world.tick()
    assert world.job(job).state == "done"
    await world.tick(3600)
    assert world.power.sleeps == []


async def test_pending_job_keeps_node_awake():
    world = World({"pc": SLEEPY})
    world.submit(node="pc", model="m")
    await world.tick()
    world.up.add("pc")
    world.gate = asyncio.Event()
    await world.tick(10, settle=False)
    await world.tick(3600, settle=False)
    assert world.power.sleeps == []
    world.gate.set()
    await world.engine.drain()


async def test_person_taking_over_cancels_auto_sleep():
    world = World({"pc": SLEEPY})
    world.submit(node="pc", model="m")
    await world.tick()
    world.up.add("pc")
    await world.tick(10)
    world.beat("pc", True)
    await world.tick(10)
    world.beat("pc", False)
    await world.tick(3600)
    assert world.power.sleeps == []


async def test_sleep_via_agent_is_delivered_on_heartbeat():
    world = World({"pc": {**PC, "shutdown": {"via": "agent", "after_idle": "5m"}}})
    world.submit(node="pc", model="m")
    await world.tick()
    world.up.add("pc")
    await world.tick(10)
    await world.tick(301)
    assert world.engine.nodes["pc"].pending_action is None
    world.beat("pc", False)
    await world.tick(1)
    assert world.beat("pc", False)["action"] == "sleep"
    assert world.beat("pc", False)["action"] is None
    assert world.power.sleeps == []


async def test_schedule_submits_job_and_advances():
    schedules = [{"cron": "*/5 * * * *", "job": {"node": "pi", "model": "m", "prompt": "nightly"}}]
    world = World({"pi": PI}, schedules=schedules)
    world.up.add("pi")
    first = world.store.schedules()[0].next_run
    assert 0 < first - world.now <= 300
    await world.tick()
    assert world.store.list() == []
    await world.tick(first - world.now)
    jobs = world.store.list()
    assert len(jobs) == 1
    assert jobs[0].source.startswith("schedule:")
    assert world.store.schedules()[0].next_run == first + 300


async def test_interrupted_jobs_requeued_on_start():
    world = World({"pc": PC})
    job = world.submit(node="pc", model="m")
    world.store.start(job.id, "pc", "m", world.now)
    world.engine.start()
    assert (world.job(job).state, world.job(job).attempts) == ("queued", 0)


async def test_nothing_woken_or_started_during_startup_grace():
    world = World({"pc": PC}, hub={"startup_grace": 15})
    job = world.submit(node="pc", model="m")
    await world.tick(5)
    assert world.power.wakes == []
    world.beat("pc", True)
    await world.tick(11)
    assert world.power.wakes == []
    assert world.job(job).state == "queued"


def test_next_cron_is_in_the_future():
    assert next_cron("* * * * *", 1_700_000_000) == 1_700_000_040


async def test_manual_wake_requires_settings():
    world = World({"pi": PI})
    with pytest.raises(ValueError):
        await world.engine.wake("pi")


SPARE = {**PI, "wake": {"url": "http://plug/on"}}


async def backlog(route):
    world = World({"pc": PC, "pi": SPARE}, {"r": {"model": "m", "nodes": ["pc", "pi"], **route}})
    world.up.add("pc")
    world.gate = asyncio.Event()
    world.submit(route="r")
    world.submit(route="r")
    await world.tick(settle=False)
    await asyncio.sleep(0.01)
    return world


async def test_backlog_on_a_busy_node_does_not_wake_the_next_one_by_default():
    world = await backlog({})
    await world.tick(3600, settle=False)
    await asyncio.sleep(0.01)
    assert world.power.wakes == []
    world.gate.set()


async def test_backlog_wakes_the_next_node_once_a_job_has_waited_long_enough():
    world = await backlog({"wake_more_after": "5m"})
    await world.tick(299, settle=False)
    assert world.power.wakes == []
    await world.tick(2, settle=False)
    await asyncio.sleep(0.01)
    assert world.power.wakes == ["http://plug/on"]
    world.gate.set()
