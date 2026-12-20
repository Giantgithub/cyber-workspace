"""Explicit administration of the local, standalone SQLite database."""

import argparse
import os

from cw.engine import Local
from cw.store import ID_PATTERN


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("task")
    for field in ("project_key", "task_id", "owner_stream"):
        p.add_argument(field)
    p = sub.add_parser("project")
    p.add_argument("project_key")
    p.add_argument("name")
    args = parser.parse_args()
    app = Local()
    if not ID_PATTERN.fullmatch(args.project_key):
        parser.error("invalid project_key")
    if args.command == "task":
        if not all(ID_PATTERN.fullmatch(v) for v in (args.task_id, args.owner_stream)):
            parser.error("invalid id")
        app.store.register_task(
            project_key=args.project_key, task_id=args.task_id, owner_stream=args.owner_stream
        )
    else:
        app.store.register_project(args.project_key, args.name[:40])
    app.daily()
    print("OK")


if __name__ == "__main__":
    main()
