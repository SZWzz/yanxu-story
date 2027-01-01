from __future__ import annotations

import os

from backend.local_secret import default_secret_path, local_session_secret
from private_file import assert_private_file


def test_default_session_secret_is_isolated(tmp_path):
    assert default_secret_path().is_relative_to(tmp_path)


def test_an_explicit_configured_secret_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("STORYIDE_SESSION_SECRET_FILE", str(tmp_path / "secret"))

    assert local_session_secret({"authentication": {"secret_key": "configured-value"}}) == "configured-value"
    assert not (tmp_path / "secret").exists()


def test_a_local_secret_is_created_once_and_survives_process_restarts(tmp_path, monkeypatch):
    path = tmp_path / "secret"
    monkeypatch.setenv("STORYIDE_SESSION_SECRET_FILE", str(path))

    first = local_session_secret({})
    second = local_session_secret({})

    assert first == second
    assert len(first) >= 32
    assert path.read_text(encoding="utf-8").strip() == first
    assert_private_file(path)


def test_a_corrupt_or_short_secret_file_is_regenerated(tmp_path, monkeypatch):
    path = tmp_path / "secret"
    path.write_text("short\n", encoding="utf-8")
    monkeypatch.setenv("STORYIDE_SESSION_SECRET_FILE", str(path))

    secret = local_session_secret({})

    assert len(secret) >= 32
    assert path.read_text(encoding="utf-8").strip() == secret


def test_saving_a_session_secret_leaves_the_existing_parent_and_unrelated_tmp_file_alone(tmp_path, monkeypatch):
    path = tmp_path / "session"
    other = tmp_path / "session.tmp"
    other.write_text("existing file", encoding="utf-8")
    monkeypatch.setenv("STORYIDE_SESSION_SECRET_FILE", str(path))
    changes = []
    chmod = os.chmod

    def record(target, mode):
        changes.append(target)
        return chmod(target, mode)

    monkeypatch.setattr(os, "chmod", record)
    assert local_session_secret({}) == path.read_text(encoding="utf-8").strip()
    assert tmp_path not in changes
    assert other.read_text(encoding="utf-8") == "existing file"
    assert_private_file(path)


def test_a_read_only_location_falls_back_instead_of_refusing_to_boot(tmp_path, monkeypatch):
    path = tmp_path / "missing" / "secret"
    monkeypatch.setenv("STORYIDE_SESSION_SECRET_FILE", str(path))
    monkeypatch.setattr(os, "replace", lambda *args: (_ for _ in ()).throw(OSError("read-only")))

    secret = local_session_secret({})

    assert len(secret) >= 32
