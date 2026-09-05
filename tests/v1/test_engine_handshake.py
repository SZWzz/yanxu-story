from __future__ import annotations

import io
import json
import sys

import pytest

from storyos_v1.__main__ import _handshake_startup


def test_desktop_handshake_reads_project_and_token(monkeypatch, tmp_path):
    token = "t" * 64
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"project": str(tmp_path), "token": token}) + "\n"))

    project, actual = _handshake_startup()

    assert project == tmp_path
    assert actual == token


@pytest.mark.parametrize(
    "envelope",
    [
        {"project": "", "token": "t" * 64},
        {"project": "book", "token": "short"},
        ["book", "t" * 64],
    ],
)
def test_desktop_handshake_rejects_invalid_envelope(monkeypatch, envelope):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(envelope) + "\n"))

    with pytest.raises(SystemExit):
        _handshake_startup()
