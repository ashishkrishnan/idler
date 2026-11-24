from idler.agent import duration, parse_args


def test_settings_from_environment(monkeypatch):
    monkeypatch.setenv("IDLER_HUB", "http://hub:8000")
    monkeypatch.setenv("IDLER_NODE", "pc")
    monkeypatch.setenv("IDLER_BUSY_PROCESSES", "steam.exe,obs64.exe")
    monkeypatch.setenv("IDLER_SLEEP_COMMAND", "systemctl poweroff")
    args = parse_args([])
    assert (args.hub, args.node) == ("http://hub:8000", "pc")
    assert args.busy_process == ["steam.exe", "obs64.exe"]
    assert args.sleep_command == "systemctl poweroff"


def test_flags_and_durations():
    args = parse_args(["--hub", "http://h", "--node", "n", "--idle-after", "2m", "--busy-process", "a", "--busy-process", "b"])
    assert args.idle_after == 120
    assert args.busy_process == ["a", "b"]
    assert duration("90") == 90
