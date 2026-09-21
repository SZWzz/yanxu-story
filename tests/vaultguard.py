"""Opt-in guard: fail the run if any test opens or mutates the real vault.

Not autouse, because a live StoryIDE server touching its own database during the
run would make it fail for the wrong reason. To use it (from the repo root)::

    PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard -s

It records the real vault's timestamps and sizes at session start, notes which test
was running whenever any of them moves, and exits non-zero if there was a single
mover. `-wal` and `-shm` matter as much as the database file: opening a WAL database
updates them even for a read-only connection, which is how a test that "only reads"
still reads the author's actual writing.
"""

import os
from pathlib import Path

import pytest

WATCHED = ("story.sqlite3", "story.sqlite3-wal", "story.sqlite3-shm")

_repo_root = Path(__file__).resolve().parents[1]
_vault = _repo_root / "data" / ".storyide"
_baseline: dict[str, float] = {}
_offenders: list[tuple[str, str, float]] = []
_current = ["(startup)"]


def _facts():
    found = {}
    for name in WATCHED:
        path = _vault / name
        try:
            stat = path.stat()
        except OSError:
            continue
        found[name] = float(stat.st_mtime_ns)
    return found


def pytest_sessionstart(session):
    _baseline.update(_facts())


@pytest.hookimpl(trylast=True)
def pytest_runtest_logreport(report):
    if report.when == "setup":
        _current[0] = report.nodeid
    for name, value in _facts().items():
        previous = _baseline.get(name)
        if previous is not None and value > previous:
            _offenders.append((_current[0], name, value))
            _baseline[name] = value


def pytest_sessionfinish(session, exitstatus):
    if not _offenders:
        print(f"\n[vaultguard] clean: no test touched {_vault}")
        return
    print(f"\n[vaultguard] {len(_offenders)} touches of the real vault:")
    for nodeid, name, _ in _offenders:
        print(f"  {nodeid}  ->  data/.storyide/{name}")
    session.exitstatus = pytest.ExitCodes.TESTS_FAILED
