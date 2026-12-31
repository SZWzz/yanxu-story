"""Opt-in real vault guard: PYTHONPATH=tests .venv/bin/python -m pytest -p vaultguard.

Attribute I/O to the test process, not to the timestamp of a database also used
by a live server. This covers Python audit events and Python children inheriting
PYTHONPATH. It is not an OS sandbox for native executables or isolated children.
"""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from vaultguard_bootstrap.vault_io import VaultGuard

_TESTS = Path(__file__).resolve().parent
_LOG = pytest.StashKey[Path]()


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    roots = [str(_TESTS.parent / "data" / ".storyide")]
    # A throwaway checkout should also protect the original working directory.
    if extra := os.environ.get("STORYIDE_VAULTGUARD_EXTRA_ROOT"):
        roots.append(str(Path(extra).resolve()))
    temp = TemporaryDirectory(prefix="yanxu-guard-")
    config.add_cleanup(temp.cleanup)
    log = config.stash[_LOG] = Path(temp.name) / "blocked.jsonl"
    guard = VaultGuard(roots, log)
    guard.install()
    config.add_cleanup(guard.disable)
    env = pytest.MonkeyPatch()
    config.add_cleanup(env.undo)
    env.setenv("_YANXU_PYTEST_GUARD", json.dumps([roots, str(log)]))
    env.setenv("PYTHONPATH", str(_TESTS / "vaultguard_bootstrap"), prepend=os.pathsep)


def pytest_sessionstart(session):
    # Run after test cleanups and pytest_unconfigure, before deleting our log.
    log = session.config.stash[_LOG]
    session.config.add_cleanup(lambda: _check_accesses(session, log))


def _check_accesses(session, log):
    if not log.exists():
        print("\n[vaultguard] clean: no guarded vault access detected")
        return
    entries = log.read_text(encoding="utf-8").splitlines()
    print(f"\n[vaultguard] {len(entries)} blocked vault accesses:")
    for line in entries:
        case, event, name = json.loads(line)
        print(f"  {case}  ->  {event} {name}")
    if session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
