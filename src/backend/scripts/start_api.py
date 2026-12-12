#!/usr/bin/env python3
"""Container entrypoint wrapper: honors WEB_CONCURRENCY when launching fastapi."""

import os
import sys


def main() -> None:
    args = list(sys.argv[1:])
    if not args:
        return
    workers = os.environ.get("WEB_CONCURRENCY", "").strip()
    if (
        workers.isdigit()
        and len(args) >= 4
        and args[0] == "fastapi"
        and "--workers" in args
    ):
        idx = args.index("--workers")
        if idx + 1 < len(args):
            args[idx + 1] = workers
    os.execvp(args[0], args)


if __name__ == "__main__":
    main()
