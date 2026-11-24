from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import subprocess
import time
import urllib.error
import urllib.request

from .presence import SYSTEM, Detector, Settings

log = logging.getLogger("idler.agent")
_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600}


def duration(text: str) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([smh]?)", text.strip())
    if not match:
        raise argparse.ArgumentTypeError(f"invalid duration: {text!r}")
    return float(match[1]) * _UNITS[match[2]]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="idler agent", description="Report whether this machine is in use.")
    parser.add_argument("--hub", default=os.environ.get("IDLER_HUB"), help="hub URL, e.g. http://192.168.1.10:8000")
    parser.add_argument("--node", default=os.environ.get("IDLER_NODE"), help="node name from the hub config")
    parser.add_argument("--api-key", default=os.environ.get("IDLER_API_KEY"))
    parser.add_argument("--interval", type=duration, default=10)
    parser.add_argument("--idle-after", type=duration, default=300, help="keyboard/mouse quiet time before idle; 0 disables")
    parser.add_argument(
        "--busy-process",
        action="append",
        default=[name for name in os.environ.get("IDLER_BUSY_PROCESSES", "").split(",") if name.strip()],
        help="process name that means in use; repeatable",
    )
    parser.add_argument("--gpu-busy", type=int, default=30, help="GPU utilisation percent that means in use; 0 disables")
    parser.add_argument("--no-fullscreen", action="store_true", help="ignore full-screen apps (Windows)")
    parser.add_argument("--hold", type=duration, default=60, help="stay in use this long after the last signal")
    parser.add_argument(
        "--sleep-command",
        default=os.environ.get("IDLER_SLEEP_COMMAND"),
        help="command to run when the hub asks this machine to sleep",
    )
    parser.add_argument("--once", action="store_true", help="print the current signals and exit")
    args = parser.parse_args(argv)
    if not args.once and not (args.hub and args.node):
        parser.error("--hub and --node are required")
    return args


def post(hub: str, api_key: str | None, payload: dict) -> dict:
    request = urllib.request.Request(
        f"{hub.rstrip('/')}/agent/heartbeat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {})},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def run_sleep(command: str | None) -> None:
    if not command:
        log.warning("hub asked for sleep but no --sleep-command is set")
        return
    log.info("sleeping: %s", command)
    subprocess.Popen(shlex.split(command, posix=SYSTEM != "windows"))


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    detector = Detector(
        Settings(
            idle_after=args.idle_after,
            processes=tuple(args.busy_process),
            gpu_busy=args.gpu_busy,
            fullscreen=not args.no_fullscreen,
            hold=args.hold,
        )
    )
    if args.once:
        busy, reasons = detector.check(time.time())
        print(json.dumps({"os": SYSTEM, "busy": busy, "reasons": reasons}))
        return
    last = None
    while True:
        busy, reasons = detector.check(time.time())
        if busy != last:
            log.info("in use (%s)" % ", ".join(reasons) if busy else "idle")
            last = busy
        try:
            reply = post(args.hub, args.api_key, {"node": args.node, "busy": busy, "reasons": reasons, "os": SYSTEM})
            if reply.get("action") == "sleep" and not busy:
                run_sleep(args.sleep_command)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log.warning("heartbeat failed: %s", exc)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
