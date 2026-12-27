import httpx
import pytest
from fastapi.testclient import TestClient

from idler.api import create_app
from idler.config import Config, JobSpec
from idler.engine import Engine
from idler.store import Store


def upstream(request):
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "m"}]})
    return httpx.Response(200, json={"choices": [{"message": {"content": "pong"}}]})


def make(api_key=None, run_engine=True):
    cfg = Config.model_validate(
        {
            "hub": {"api_key": api_key, "tick": 0.05, "probe_interval": 0, "startup_grace": 0},
            "nodes": {
                "pc": {
                    "endpoint": "http://pc/v1",
                    "models": ["m"],
                    "shutdown": {"via": "agent"},
                },
                "pi": {"endpoint": "http://pi/v1"},
            },
            "templates": {"hello": {"node": "pc", "model": "m", "prompt": "hello"}},
        }
    )
    store = Store()
    engine = Engine(cfg, store, httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    return TestClient(create_app(cfg, store, engine, run_engine=run_engine))


def test_submit_and_wait_returns_result():
    with make() as client:
        response = client.post("/jobs?wait=5", json={"model": "m", "prompt": "ping"})
        assert response.status_code == 202
        body = response.json()
        assert (body["state"], body["result"], body["node"]) == ("done", "pong", "pc")
        detail = client.get(f"/jobs/{body['id']}").json()
        assert detail["response"]["choices"]
        assert detail["spec"]["prompt"] == "ping"


def test_submit_without_wait_returns_queued():
    with make(run_engine=False) as client:
        body = client.post("/jobs", json={"template": "hello"}).json()
        assert body["state"] == "queued"
        assert client.get("/jobs", params={"state": "queued"}).json()[0]["id"] == body["id"]


@pytest.mark.parametrize(
    "payload",
    [
        {"prompt": "no target"},
        {"node": "ghost", "model": "m", "prompt": "x"},
        {"node": "pc", "model": "m"},
        {"template": "ghost"},
    ],
)
def test_bad_jobs_rejected(payload):
    with make(run_engine=False) as client:
        assert client.post("/jobs", json=payload).status_code == 400


def test_unknown_field_rejected():
    with make(run_engine=False) as client:
        assert client.post("/jobs", json={"model": "m", "prompt": "x", "promt": "y"}).status_code == 422


def test_cancel():
    with make(run_engine=False) as client:
        job = client.post("/jobs", json={"template": "hello"}).json()
        assert client.delete(f"/jobs/{job['id']}").json()["state"] == "cancelled"
        assert client.delete(f"/jobs/{job['id']}").status_code == 409
        assert client.delete("/jobs/nope").status_code == 404


def test_api_key_enforced_except_health():
    with make(api_key="secret", run_engine=False) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/nodes").status_code == 401
        assert client.get("/nodes", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get("/nodes", headers={"Authorization": "Bearer secret"}).status_code == 200


def test_heartbeat_marks_node_in_use():
    with make(run_engine=False) as client:
        reply = client.post("/agent/heartbeat", json={"node": "pc", "busy": True, "reasons": ["steam.exe"], "os": "windows"})
        assert reply.json() == {"running": 0, "action": None}
        pc = next(node for node in client.get("/nodes").json() if node["name"] == "pc")
        assert pc["status"] == "in_use"
        assert pc["agent"]["reasons"] == ["steam.exe"]
        assert pc["sleeps_when_idle"] is False
        assert client.post("/agent/heartbeat", json={"node": "ghost"}).status_code == 404


def test_manual_sleep_reaches_agent_and_wake_needs_settings():
    with make(run_engine=False) as client:
        assert client.post("/nodes/pc/sleep").status_code == 200
        assert client.post("/agent/heartbeat", json={"node": "pc"}).json()["action"] == "sleep"
        assert client.post("/nodes/pc/wake").status_code == 400
        assert client.post("/nodes/pi/sleep").status_code == 400


def test_schedule_lifecycle():
    with make(run_engine=False) as client:
        assert client.post("/schedules", json={"cron": "bad", "template": "hello"}).status_code == 400
        created = client.post("/schedules", json={"cron": "0 2 * * *", "template": "hello"})
        assert created.status_code == 201
        schedule = created.json()
        assert schedule["job"]["prompt"] == "hello"
        assert [s["id"] for s in client.get("/schedules").json()] == [schedule["id"]]
        assert client.delete(f"/schedules/{schedule['id']}").status_code == 200
        assert client.delete(f"/schedules/{schedule['id']}").status_code == 404


def test_overview_counts_jobs():
    with make(run_engine=False) as client:
        client.post("/jobs", json={"template": "hello"})
        overview = client.get("/").json()
        assert overview["jobs"] == {"queued": 1}
        assert {node["name"] for node in overview["nodes"]} == {"pc", "pi"}


def test_summary_counts_and_explains_waiting_jobs():
    with make(run_engine=False) as client:
        client.post("/jobs", json={"node": "pc", "model": "m", "prompt": "first   line\nsecond"})
        gone = client.post("/jobs", json={"node": "pc", "model": "m", "prompt": "drop"}).json()["id"]
        client.delete(f"/jobs/{gone}")
        body = client.get("/summary").json()
        assert body["counts"] == {"queued": 1, "running": 0, "done": 0, "failed": 0, "cancelled": 1}
        assert body["queued"][0]["title"] == "first line second"
        assert body["queued"][0]["waiting_on"] == "pc is asleep"
        assert body["queued"][0]["waiting_node"] == "pc"
        assert [job["id"] for job in body["finished"]] == [gone]
        assert body["nodes"][0]["can_sleep"] is True
        assert body["nodes"][0]["can_wake"] is False


def test_summary_leaves_out_jobs_finished_before_the_window():
    with make(run_engine=False) as client:
        store = client.app.state.store
        old = store.add(client.app.state.engine.cfg.expand(JobSpec(), "hello"), 1000.0)
        store.finish(old.id, "cancelled", 1000.0)
        assert client.get("/summary?window=24h").json()["counts"]["cancelled"] == 0
        assert client.get("/summary?window=week").status_code == 422


def test_summary_needs_the_api_key_but_the_page_does_not():
    with make(api_key="secret", run_engine=False) as client:
        assert client.get("/summary").status_code == 401
        page = client.get("/dashboard/")
        assert page.status_code == 200
        assert "app.js" in page.text
        assert client.get("/dashboard/app.js").status_code == 200


def test_jobs_carry_and_filter_by_client():
    with make(run_engine=False) as client:
        client.post("/jobs", json={"node": "pc", "model": "m", "prompt": "a", "client": "mailer"})
        client.post("/jobs", json={"node": "pc", "model": "m", "prompt": "b"})
        assert [job["client"] for job in client.get("/jobs").json()] == [None, "mailer"]
        assert [job["client"] for job in client.get("/jobs?client=mailer").json()] == ["mailer"]
        assert client.get("/summary").json()["queued"][0]["client"] == "mailer"
