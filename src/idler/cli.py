from __future__ import annotations

import argparse
import logging
import os
import sys


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="idler", description="Idle-aware job queue for home GPU machines.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    hub = commands.add_parser("hub", help="run the hub")
    hub.add_argument("-c", "--config", default="idler.yaml")

    check = commands.add_parser("check", help="validate a config file and probe its nodes")
    check.add_argument("-c", "--config", default="idler.yaml")
    check.add_argument("--offline", action="store_true", help="validate only, do not contact the nodes")

    init = commands.add_parser("init", help="write a starter config for one model server")
    init.add_argument("-c", "--config", default="idler.yaml")
    init.add_argument("--endpoint", default="http://localhost:11434/v1", help="OpenAI-compatible base URL")

    commands.add_parser("agent", help="report whether this machine is in use (see: idler agent --help)")

    remote = argparse.ArgumentParser(add_help=False)
    remote.add_argument("--hub", default=os.environ.get("IDLER_HUB", "http://localhost:8000"))
    remote.add_argument("--api-key", default=os.environ.get("IDLER_API_KEY"))
    remote.add_argument("--json", action="store_true", help="print the raw response")

    submit = commands.add_parser("submit", parents=[remote], help="submit a job")
    submit.add_argument("prompt", nargs="?", help="prompt text, or - to read it from standard input")
    submit.add_argument("-r", "--route")
    submit.add_argument("-n", "--node")
    submit.add_argument("-m", "--model")
    submit.add_argument("-t", "--template")
    submit.add_argument("--system")
    submit.add_argument("--image", help="image file or URL to send with the prompt")
    submit.add_argument("--embed", action="store_true", help="embed the text instead of answering it")
    submit.add_argument("--transcribe", metavar="AUDIO", help="audio file or URL to transcribe")
    submit.add_argument("--priority", type=int)
    submit.add_argument("--client", default=os.environ.get("IDLER_CLIENT"), help="name of the service sending the job")
    submit.add_argument("--ttl", help="give up if not started within this time, e.g. 2h")
    submit.add_argument("-w", "--wait", type=float, default=0, help="seconds to wait for the result (max 300)")

    jobs = commands.add_parser("jobs", parents=[remote], help="list jobs")
    jobs.add_argument("--state", choices=["queued", "running", "done", "failed", "cancelled"])
    jobs.add_argument("--client", help="only jobs sent by this client")
    jobs.add_argument("--limit", type=int, default=20)

    job = commands.add_parser("job", parents=[remote], help="show one job's result")
    job.add_argument("id")

    cancel = commands.add_parser("cancel", parents=[remote], help="cancel a job")
    cancel.add_argument("id")

    commands.add_parser("nodes", parents=[remote], help="show node status")

    for name in ("wake", "sleep"):
        command = commands.add_parser(name, parents=[remote], help=f"{name} a node now")
        command.add_argument("node")
    return parser


def _load(path: str):
    from pydantic import ValidationError

    from .config import load

    try:
        return load(path)
    except FileNotFoundError:
        sys.exit(f"{path}: not found (copy idler.example.yaml to start)")
    except (OSError, ValueError, ValidationError) as exc:
        sys.exit(f"{path}: {exc}")


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["agent"]:
        from .agent import main as agent_main

        agent_main(argv[1:])
        return
    args = _parser().parse_args(argv)

    if args.command == "init":
        import httpx

        from .doctor import init

        with httpx.Client() as http:
            sys.exit(init(args.config, args.endpoint, http))

    if args.command == "check":
        cfg = _load(args.config)
        print(f"{args.config}: valid ({len(cfg.nodes)} nodes, {len(cfg.routes)} routes, {len(cfg.schedules)} schedules)")
        if args.offline:
            return
        import httpx

        from .doctor import probe

        with httpx.Client() as http:
            problems = probe(cfg, http)
        sys.exit(1 if problems else 0)

    if args.command == "hub":
        import uvicorn

        from .api import create_app

        cfg = _load(args.config)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        print(f"Idler hub listening on http://{cfg.hub.host}:{cfg.hub.port}")
        uvicorn.run(create_app(cfg), host=cfg.hub.host, port=cfg.hub.port, log_level="warning")
        return

    from .client import COMMANDS, ClientError, connect

    try:
        with connect(args.hub, args.api_key) as http:
            sys.exit(COMMANDS[args.command](http, args))
    except ClientError as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
