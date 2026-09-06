"""Development entry point for the V1 engine.

The desktop host embeds this process as a sidecar.  Docker runs the same
module behind uvicorn once the HTTP application is available.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import secrets
import sys

from .storage.db import open_project


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="storyos-engine")
    parser.add_argument("--project", type=Path, required=False)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--host", default="127.0.0.1", help="bind address; desktop defaults to loopback")
    parser.add_argument("--token", default="")
    parser.add_argument("--handshake", action="store_true", help="read controlled startup data from stdin")
    return parser.parse_args()


def _handshake_startup() -> tuple[Path, str]:
    """Read the one-line desktop startup envelope from stdin.

    The desktop host deliberately does not put the project path or bearer token
    in argv.  After this line the parent keeps stdin open; runtime.serve watches
    for EOF so an abruptly closed host tears down the local engine.
    """

    line = sys.stdin.readline()
    if not line:
        raise SystemExit("desktop handshake missing")
    try:
        envelope = json.loads(line)
    except json.JSONDecodeError as exc:
        raise SystemExit("desktop handshake is not valid JSON") from exc
    if not isinstance(envelope, dict):
        raise SystemExit("desktop handshake must be an object")
    project_raw = envelope.get("project")
    token = envelope.get("token")
    if not isinstance(project_raw, str) or not project_raw.strip():
        raise SystemExit("desktop handshake project is required")
    if not isinstance(token, str) or len(token) < 32:
        raise SystemExit("desktop handshake token is too short")
    return Path(project_raw).expanduser(), token


def main() -> int:
    args = _arguments()
    if args.handshake:
        project, token = _handshake_startup()
        parent_stdin = sys.stdin
    else:
        if args.project is None:
            raise SystemExit("--project is required unless --handshake is used")
        project = args.project
        token = args.token or secrets.token_urlsafe(32)
        parent_stdin = None
    session = open_project(project)
    from .runtime import serve
    serve(session, host=args.host, port=args.port, token=token, parent_stdin=parent_stdin)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
