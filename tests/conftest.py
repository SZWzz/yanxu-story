import pytest


@pytest.fixture(autouse=True)
def isolate_provider_credentials(monkeypatch, tmp_path):
    """Keep provider credential tests out of the developer's real config."""

    monkeypatch.setenv(
        "STORYIDE_PROVIDER_CONFIG_FILE",
        str(tmp_path / "agent" / "providers.json"),
    )
    monkeypatch.setenv("OPENCODE_AUTH_FILE", str(tmp_path / "opencode-auth.json"))
    monkeypatch.delenv("STORYIDE_API_KEY", raising=False)
    monkeypatch.delenv("STORYIDE_PROVIDER_CONFIG_KEY", raising=False)
