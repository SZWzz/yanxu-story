"""Keep the opt-in real-vault guard compatible with supported pytest versions."""

from types import SimpleNamespace

import pytest
import vaultguard


def test_vaultguard_uses_pytest_exit_code_when_a_real_vault_touch_is_seen(monkeypatch, capsys):
    monkeypatch.setattr(vaultguard, "_facts", lambda: {})
    monkeypatch.setattr(
        vaultguard,
        "_offenders",
        [("test-vaultguard", "story.sqlite3", 1.0)],
    )
    session = SimpleNamespace(exitstatus=pytest.ExitCode.OK)

    vaultguard.pytest_sessionfinish(session, pytest.ExitCode.OK)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    assert "story.sqlite3" in capsys.readouterr().out
