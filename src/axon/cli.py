from __future__ import annotations

import argparse
import logging
import sys


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["agent"]:
        from .agent import main as agent_main

        agent_main(argv[1:])
        return

    parser = argparse.ArgumentParser(prog="axon", description="Idle-aware job queue for home GPU machines.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("hub", "run the hub"), ("check", "validate a config file")):
        command = commands.add_parser(name, help=text)
        command.add_argument("-c", "--config", default="axon.yaml")
    commands.add_parser("agent", help="run the presence agent (see: axon agent --help)")
    args = parser.parse_args(argv)

    from pydantic import ValidationError

    from .config import load

    try:
        cfg = load(args.config)
    except (OSError, ValueError, ValidationError) as exc:
        sys.exit(f"{args.config}: {exc}")

    if args.command == "check":
        print(f"{args.config}: ok ({len(cfg.nodes)} nodes, {len(cfg.routes)} routes, {len(cfg.schedules)} schedules)")
        return

    import uvicorn

    from .api import create_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(create_app(cfg), host=cfg.hub.host, port=cfg.hub.port, log_level="warning")


if __name__ == "__main__":
    main()
