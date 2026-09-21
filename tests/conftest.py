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


@pytest.fixture()
def vendored_export_assets(monkeypatch, tmp_path):
    """Pretend ``python scripts/vendor_assets.py`` ran, for tests of served pages.

    The export page renders its markdown in the browser, so a served share or print
    preview is only complete when those libraries are reachable from the static root.
    The routes now refuse the page instead of shipping a frame around nothing, so a test
    that wants the rendered page has to install the files.
    """

    from backend import main as main_module

    for relative in main_module._VENDORED_EXPORT_ASSETS:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("/* vendored for the test */\n", encoding="utf-8")
    monkeypatch.setattr(main_module, "static_path", tmp_path)
    return tmp_path
