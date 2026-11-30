"""Inspect and maintain agent memory.

    uv run python -m services.agent.memory list                   approved memories
    uv run python -m services.agent.memory pending                open proposals
    uv run python -m services.agent.memory audit [--session ID]   audit trail
    uv run python -m services.agent.memory consolidate            run the cleanup cycle now
"""
from __future__ import annotations

import argparse
import json

from services.agent.memory import runtime
from services.agent.memory.consolidate import consolidate


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m services.agent.memory")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("pending")
    a = sub.add_parser("audit")
    a.add_argument("--session")
    sub.add_parser("consolidate")
    args = parser.parse_args(argv)

    store, audit = runtime.store(), runtime.audit()
    if args.cmd == "list":
        out = [e.model_dump() for e in store.list()]
    elif args.cmd == "pending":
        out = [p.model_dump() for p in store.list_pending()]
    elif args.cmd == "audit":
        out = audit.read(session_id=args.session)
    else:
        out = consolidate(store, audit)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
