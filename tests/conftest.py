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
    # MCP 的服务定义与秘密同样住在用户级配置目录（YMC01）。不给它们临时路径，
    # 一次设置用例就会改写开发者本机的真实服务清单或凭据。
    monkeypatch.setenv(
        "STORYIDE_MCP_CONFIG_FILE", str(tmp_path / "agent" / "mcp-servers.json")
    )
    monkeypatch.setenv(
        "STORYIDE_MCP_SECRETS_FILE", str(tmp_path / "agent" / "mcp-secrets.json")
    )
    monkeypatch.delenv("STORYIDE_MCP_CONFIG_KEY", raising=False)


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
    monkeypatch.setattr(main_module.app.state, "static_root", tmp_path)
    return tmp_path

@pytest.fixture
def unvendored_export_assets(monkeypatch, tmp_path):
    """把静态根指到一个空目录：这一族的拒绝用例要的是**库真的不在**。

    以前它们靠"工作树里没跑过 `scripts/vendor_assets.py`"来成立。那是一次隐式前提 ——
    谁在本机跑过一次采集（F07 为了 U12 就跑了一次），这三条会立刻变成假失败，
    而作者本机 *应该* 是装着离线库的那一台。前提要写出来，不能靠运气。
    """

    from backend import main as main_module

    empty = tmp_path / "static-without-vendor"
    empty.mkdir()
    monkeypatch.setattr(main_module, "static_path", empty)
    monkeypatch.setattr(main_module.app.state, "static_root", empty)
    return empty
