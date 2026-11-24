import base64

import httpx
import pytest

from idler import client, doctor
from idler.cli import _parser
from idler.config import Config
from tests.test_api import make


def run(http, *argv):
    lines = []
    args = _parser().parse_args(list(argv))
    code = client.COMMANDS[args.command](http, args, lines.append)
    return code, lines


def test_submit_wait_prints_result():
    with make() as http:
        assert run(http, "submit", "ping", "-m", "m", "--wait", "5") == (0, ["pong"])


def test_submit_without_wait_prints_id_then_job_shows_result():
    with make(run_engine=False) as http:
        code, lines = run(http, "submit", "-t", "hello")
        job_id = lines[0].split()[0]
        assert (code, lines[0]) == (0, f"{job_id} queued")
        assert run(http, "job", job_id) == (0, [f"{job_id} queued"])
        assert run(http, "cancel", job_id) == (0, [f"{job_id} cancelled"])
        assert run(http, "job", job_id) == (1, [f"{job_id} cancelled"])


def test_jobs_table_and_empty_list():
    with make(run_engine=False) as http:
        assert run(http, "jobs") == (0, ["no jobs"])
        run(http, "submit", "-t", "hello")
        _, lines = run(http, "jobs", "--state", "queued")
        assert lines[0].split() == ["ID", "STATE", "NODE", "SUBMITTED", "RESULT"]
        assert "queued" in lines[1]


def test_nodes_table_shows_agent_state():
    with make(run_engine=False) as http:
        http.post("/agent/heartbeat", json={"node": "pc", "busy": True, "reasons": ["fullscreen"]})
        _, lines = run(http, "nodes")
        assert lines[0].split() == ["NODE", "STATUS", "JOBS", "AGENT", "MODELS"]
        pc = next(line for line in lines if line.startswith("pc"))
        assert "in_use" in pc and "in use: fullscreen" in pc and "0/1" in pc


def test_wake_and_sleep_commands():
    with make(run_engine=False) as http:
        assert run(http, "sleep", "pc") == (0, ["pc: sleep sent"])
        with pytest.raises(client.ClientError, match="no wake settings"):
            run(http, "wake", "pc")


def test_errors_are_readable():
    with make(run_engine=False) as http:
        with pytest.raises(client.ClientError, match="unknown template"):
            run(http, "submit", "-t", "ghost")
    with make(api_key="secret", run_engine=False) as http:
        with pytest.raises(client.ClientError, match="API key"):
            run(http, "nodes")


def test_unreachable_hub_is_reported():
    def handler(request):
        raise httpx.ConnectError("refused")

    http = httpx.Client(base_url="http://hub:8000", transport=httpx.MockTransport(handler))
    with pytest.raises(client.ClientError, match="cannot reach the hub"):
        run(http, "nodes")


def job_for(*argv, stdin=lambda: ""):
    return client.build_job(_parser().parse_args(["submit", *argv]), stdin)


def test_build_job_variants(tmp_path):
    picture = tmp_path / "cat.jpg"
    picture.write_bytes(b"JPG")
    encoded = base64.b64encode(b"JPG").decode()
    assert job_for("hi", "-r", "code", "--priority", "3") == {"route": "code", "priority": 3, "prompt": "hi"}
    assert job_for("-", stdin=lambda: "from pipe\n") == {"prompt": "from pipe"}
    assert job_for("what", "--image", str(picture)) == {"prompt": "what", "image": encoded}
    assert job_for("what", "--image", "http://cam/x.jpg") == {"prompt": "what", "image_url": "http://cam/x.jpg"}
    assert job_for("some text", "--embed") == {"kind": "embeddings", "input": "some text"}
    assert job_for("--transcribe", "https://f/a.mp3") == {"kind": "transcription", "audio_url": "https://f/a.mp3"}
    assert job_for("--transcribe", str(picture)) == {"kind": "transcription", "audio": encoded}
    with pytest.raises(client.ClientError):
        job_for("--embed")
    with pytest.raises(client.ClientError):
        job_for("x", "--image", str(tmp_path / "missing.jpg"))


def probe(cfg, up):
    def handler(request):
        if request.url.host not in up:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"data": [{"id": name} for name in up[request.url.host]]})

    lines = []
    problems = doctor.probe(Config.model_validate(cfg), httpx.Client(transport=httpx.MockTransport(handler)), lines.append)
    return problems, lines


def test_init_writes_config_using_discovered_model(tmp_path):
    def handler(request):
        return httpx.Response(200, json={"data": [{"id": "qwen3"}, {"id": "llava"}]})

    path = tmp_path / "idler.yaml"
    lines = []
    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert doctor.init(str(path), "http://pc:11434/v1/", http, lines.append) == 0
    from idler.config import load

    cfg = load(path)
    assert cfg.nodes["local"].endpoint == "http://pc:11434/v1"
    assert cfg.routes["default"].model == "qwen3"
    assert doctor.init(str(path), "http://pc:11434/v1", http, lines.append) == 1
    assert "not overwriting" in lines[-1]


def test_init_falls_back_to_placeholder_model(tmp_path):
    def handler(request):
        raise httpx.ConnectError("down")

    path = tmp_path / "idler.yaml"
    lines = []
    assert doctor.init(str(path), "http://pc/v1", httpx.Client(transport=httpx.MockTransport(handler)), lines.append) == 0
    assert "placeholder" in lines[0]
    assert "llama3.2" in path.read_text()


def test_check_reports_models_and_missing_route_model():
    cfg = {
        "nodes": {"pc": {"endpoint": "http://pc/v1"}},
        "routes": {"ok": {"model": "llava", "nodes": ["pc"]}, "bad": {"model": "ghost", "nodes": ["pc"]}},
    }
    problems, lines = probe(cfg, {"pc": ["llava:latest", "mistral"]})
    assert problems == 1
    assert "pc: online, 2 models" in lines[0]
    assert "route bad: node pc does not list model 'ghost'" in lines[1]


def test_check_sleeping_node_with_wake_is_not_a_problem():
    cfg = {
        "nodes": {
            "pc": {"endpoint": "http://pc/v1", "wake": {"mac": "aa:bb:cc:dd:ee:ff"}},
            "pi": {"endpoint": "http://pi/v1"},
        }
    }
    problems, lines = probe(cfg, {})
    assert problems == 1
    assert "it can be woken" in lines[0]
    assert "jobs will wait" in lines[1]
