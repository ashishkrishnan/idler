import pytest
from pydantic import ValidationError

from idler.config import Config, JobSpec, load, parse_duration

BASE = {
    "nodes": {
        "pc": {"endpoint": "http://pc:11434/v1/", "models": ["llava"]},
        "cloud": {"endpoint": "https://api.example.com/v1", "always_on": True},
    },
    "routes": {
        "code": {
            "model": "coder",
            "nodes": ["pc", {"node": "cloud", "model": "big", "after": "30m"}],
        }
    },
    "templates": {"hello": {"route": "code", "prompt": "hi"}},
}


def test_durations():
    assert parse_duration("90") == 90
    assert parse_duration("5m") == 300
    assert parse_duration("1.5h") == 5400
    assert parse_duration(12) == 12
    with pytest.raises(ValueError):
        parse_duration("soon")


def test_endpoint_trailing_slash_removed():
    assert Config.model_validate(BASE).nodes["pc"].endpoint == "http://pc:11434/v1"


def test_route_candidates_inherit_model_and_delay():
    cfg = Config.model_validate(BASE)
    found = cfg.candidates(JobSpec(route="code", prompt="x"))
    assert [(c.node, c.model, c.after) for c in found] == [("pc", "coder", 0), ("cloud", "big", 1800)]


def test_model_only_job_finds_nodes_listing_it():
    cfg = Config.model_validate(BASE)
    assert [c.node for c in cfg.candidates(JobSpec(model="llava", prompt="x"))] == ["pc"]
    with pytest.raises(ValueError):
        cfg.candidates(JobSpec(model="missing", prompt="x"))


def test_default_route_used_when_nothing_given():
    cfg = Config.model_validate({**BASE, "routes": {"default": {"model": "m", "nodes": ["pc"]}}, "templates": {}})
    assert cfg.candidates(JobSpec(prompt="x"))[0].node == "pc"


def test_template_fields_overridden_by_job():
    cfg = Config.model_validate(BASE)
    spec = cfg.expand(JobSpec(prompt="bye"), "hello")
    assert (spec.route, spec.prompt) == ("code", "bye")


def test_job_without_content_rejected():
    cfg = Config.model_validate(BASE)
    with pytest.raises(ValueError):
        cfg.expand(JobSpec(route="code"))
    with pytest.raises(ValueError):
        cfg.expand(JobSpec(route="code", kind="embeddings", prompt="x"))
    with pytest.raises(ValueError):
        cfg.expand(JobSpec(route="code", kind="transcription", prompt="x"))
    assert cfg.expand(JobSpec(route="code", kind="embeddings", input="x")).input == "x"
    assert cfg.expand(JobSpec(route="code", kind="transcription", audio_url="http://f/a.wav")).kind == "transcription"


@pytest.mark.parametrize(
    "patch",
    [
        {"routes": {"r": {"model": "m", "nodes": ["ghost"]}}},
        {"routes": {"r": {"nodes": ["pc"]}}},
        {"templates": {"t": {"route": "ghost"}}},
        {"schedules": [{"cron": "not cron", "template": "hello"}]},
        {"schedules": [{"cron": "0 2 * * *", "template": "ghost"}]},
        {"nodes": {"pc": {"endpoint": "http://pc", "wake": {}}}},
        {"nodes": {"pc": {"endpoint": "http://pc", "wake": {"mac": "zz"}}}},
        {"nodes": {"pc": {"endpoint": "http://pc", "wake": {"url": "http://p/wake", "restart_url": "http://p/restart"}}}},
        {"nodes": {"pc": {"endpoint": "http://pc", "shutdown": {"via": "url"}}}},
        {"nodes": {"pc": {"endpoint": "http://pc", "typo": 1}}},
    ],
)
def test_invalid_configs_rejected(patch):
    with pytest.raises(ValidationError):
        Config.model_validate({**BASE, **patch})


def test_mac_normalised():
    cfg = Config.model_validate({"nodes": {"pc": {"endpoint": "http://pc", "wake": {"mac": "AA-BB-CC-DD-EE-FF"}}}})
    assert cfg.nodes["pc"].wake.mac == "aabbccddeeff"


def test_load_interpolates_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PC_KEY", "secret")
    path = tmp_path / "idler.yaml"
    path.write_text(
        "nodes:\n  pc:\n    endpoint: http://pc/v1\n    api_key: ${PC_KEY}\n"
        "hub:\n  api_key: ${MISSING:-fallback}\n"
    )
    cfg = load(path)
    assert cfg.nodes["pc"].api_key == "secret"
    assert cfg.hub.api_key == "fallback"


def test_load_fails_on_unset_variable(tmp_path):
    path = tmp_path / "idler.yaml"
    path.write_text("nodes:\n  pc:\n    endpoint: http://pc/v1\n    api_key: ${NOPE_NOT_SET}\n")
    with pytest.raises(ValueError):
        load(path)


def test_wake_more_after_staggers_route_candidates():
    cfg = Config.model_validate(
        {
            "nodes": {name: {"endpoint": f"http://{name}/v1"} for name in "abc"},
            "routes": {"r": {"model": "m", "wake_more_after": "5m", "nodes": ["a", "b", {"node": "c", "wake_after": 60}]}},
        }
    )
    assert [c.wake_after for c in cfg.candidates(JobSpec(route="r"))] == [0, 300, 60]
