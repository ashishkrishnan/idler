from __future__ import annotations

import os
import platform
import re
import subprocess
from dataclasses import dataclass, field

SYSTEM = platform.system().lower()
_GRAPHICAL = {"x11", "wayland", "mir"}
_FULLSCREEN_STATES = {2, 3, 4}


def _output(*command: str) -> str | None:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def parse_ioreg_idle(text: str) -> float | None:
    match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', text)
    return int(match[1]) / 1e9 if match else None


def parse_gpu_utilization(text: str) -> int | None:
    values = [int(line) for line in text.split() if line.isdigit()]
    return max(values) if values else None


def parse_session(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def session_in_use(session: dict[str, str]) -> bool:
    return (
        session.get("Type") in _GRAPHICAL
        and session.get("Active") == "yes"
        and session.get("IdleHint") == "no"
        and session.get("LockedHint") != "yes"
    )


def parse_tasklist(text: str) -> set[str]:
    return {line.split('","')[0].strip('"').lower() for line in text.splitlines() if line.startswith('"')}


def matches(wanted: str, running: set[str]) -> bool:
    name = wanted.lower()
    return name in running or (SYSTEM == "linux" and name[:15] in running)


class Probes:
    def input_idle_seconds(self) -> float | None:
        if SYSTEM == "windows":
            import ctypes

            class LastInput(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

            info = LastInput()
            info.cbSize = ctypes.sizeof(info)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
                return None
            return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000
        if SYSTEM == "darwin":
            text = _output("ioreg", "-c", "IOHIDSystem")
            return parse_ioreg_idle(text) if text else None
        return None

    def session_active(self) -> bool:
        if SYSTEM != "linux":
            return False
        listing = _output("loginctl", "list-sessions", "--no-legend")
        if not listing:
            return False
        for line in listing.splitlines():
            parts = line.split()
            if not parts:
                continue
            text = _output(
                "loginctl", "show-session", parts[0], "-p", "Type", "-p", "Active", "-p", "IdleHint", "-p", "LockedHint"
            )
            if text and session_in_use(parse_session(text)):
                return True
        return False

    def fullscreen(self) -> bool:
        if SYSTEM != "windows":
            return False
        import ctypes

        state = ctypes.c_int()
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return False
        return state.value in _FULLSCREEN_STATES

    def process_names(self) -> set[str]:
        if SYSTEM == "windows":
            text = _output("tasklist", "/fo", "csv", "/nh")
            return parse_tasklist(text) if text else set()
        if SYSTEM == "linux":
            names = set()
            for entry in os.listdir("/proc"):
                if entry.isdigit():
                    try:
                        with open(f"/proc/{entry}/comm") as handle:
                            names.add(handle.read().strip().lower())
                    except OSError:
                        pass
            return names
        text = _output("ps", "-axo", "comm=")
        return {os.path.basename(line.strip()).lower() for line in text.splitlines()} if text else set()

    def gpu_utilization(self) -> int | None:
        text = _output("nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits")
        return parse_gpu_utilization(text) if text else None


@dataclass
class Settings:
    idle_after: float = 300
    processes: tuple[str, ...] = ()
    gpu_busy: int = 30
    fullscreen: bool = True
    hold: float = 60


@dataclass
class Detector:
    settings: Settings
    probes: Probes = field(default_factory=Probes)
    _held_until: float = 0.0

    def check(self, now: float) -> tuple[bool, list[str]]:
        settings = self.settings
        reasons: list[str] = []
        if settings.processes:
            running = self.probes.process_names()
            reasons += [f"process:{name}" for name in settings.processes if matches(name, running)]
        if settings.fullscreen and self.probes.fullscreen():
            reasons.append("fullscreen")
        if settings.idle_after > 0:
            idle = self.probes.input_idle_seconds()
            if idle is not None:
                if idle < settings.idle_after:
                    reasons.append("input")
            elif self.probes.session_active():
                reasons.append("session")
        if reasons:
            self._held_until = now + settings.hold
        elif now < self._held_until:
            reasons.append("recently-active")
        if settings.gpu_busy > 0:
            utilization = self.probes.gpu_utilization()
            if utilization is not None and utilization >= settings.gpu_busy:
                reasons.append(f"gpu:{utilization}%")
        return bool(reasons), reasons
