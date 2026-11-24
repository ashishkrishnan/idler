from idler import presence
from idler.presence import Detector, Settings


class FakeProbes:
    def __init__(self, idle=None, session=False, fullscreen=False, processes=(), gpu=None):
        self.idle = idle
        self.session = session
        self.full = fullscreen
        self.processes = set(processes)
        self.gpu = gpu

    def input_idle_seconds(self):
        return self.idle

    def session_active(self):
        return self.session

    def fullscreen(self):
        return self.full

    def process_names(self):
        return self.processes

    def gpu_utilization(self):
        return self.gpu


def check(settings=None, now=0.0, **probes):
    return Detector(settings or Settings(), FakeProbes(**probes)).check(now)


def test_idle_machine_is_free():
    assert check(idle=900, gpu=3) == (False, [])


def test_recent_input_means_in_use():
    assert check(idle=20) == (True, ["input"])


def test_input_signal_can_be_disabled():
    assert check(Settings(idle_after=0), idle=1) == (False, [])


def test_linux_session_used_when_no_idle_time():
    assert check(session=True) == (True, ["session"])


def test_fullscreen_and_processes():
    busy, reasons = check(Settings(processes=("Steam.exe",)), idle=900, fullscreen=True, processes={"steam.exe"})
    assert busy
    assert reasons == ["process:Steam.exe", "fullscreen"]


def test_gpu_load_reported():
    assert check(idle=900, gpu=80) == (True, ["gpu:80%"])
    assert check(Settings(gpu_busy=0), idle=900, gpu=80) == (False, [])


def test_hold_keeps_machine_in_use_briefly():
    probes = FakeProbes(idle=900, fullscreen=True)
    detector = Detector(Settings(hold=60), probes)
    assert detector.check(0)[0]
    probes.full = False
    assert detector.check(30) == (True, ["recently-active"])
    assert detector.check(61) == (False, [])


def test_parsers():
    assert presence.parse_ioreg_idle('    |   "HIDIdleTime" = 2500000000\n') == 2.5
    assert presence.parse_ioreg_idle("nothing") is None
    assert presence.parse_gpu_utilization("12\n87\n") == 87
    assert presence.parse_gpu_utilization("") is None
    assert presence.parse_tasklist('"steam.exe","1234","Console","1","10 K"\n') == {"steam.exe"}


def test_session_in_use_rules():
    active = presence.parse_session("Type=wayland\nActive=yes\nIdleHint=no\nLockedHint=no\n")
    assert presence.session_in_use(active)
    assert not presence.session_in_use({**active, "IdleHint": "yes"})
    assert not presence.session_in_use({**active, "LockedHint": "yes"})
    assert not presence.session_in_use({**active, "Type": "tty"})
