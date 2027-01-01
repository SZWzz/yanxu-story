import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

# 套件必须在**确定性的"没有账号服务"**环境下跑：`config.yaml` 是作者的工作区配置，
# 2026-12-03 起 `identity.url` 指向公网账号服务（登录页）。若不在这里掐掉，所有走
# `main.app` 的 HTTP 判据都会变成 401，CI 也会因为"这台机器开了登录"而红。
# 必须在 `backend.main` 被导入之前设置：config 在导入期就从这里读一次。
# 需要登录态的判据自己构造 snapshot / 显式传配置，不依赖这个进程级开关。
os.environ["STORYIDE_IDENTITY_URL"] = ""
# Plugin Agent tools are opt-in for the suite: the repository's installed plugins must
# not change the built-in tool catalogue of unrelated tests. Tool tests set this to "1"
# (or call the bridge directly).
os.environ.setdefault("STORYIDE_PLUGIN_TOOLS", "0")


def pytest_configure(config):
    """Isolate default app imports, including collection and inherited child environments."""
    storage = TemporaryDirectory(prefix="yanxu-pytest-")
    config.add_cleanup(storage.cleanup)
    env = pytest.MonkeyPatch()
    config.add_cleanup(env.undo)
    env.setenv("STORYIDE_SESSION_SECRET_FILE", str(Path(storage.name) / "session-secret"))
    for variable, folder in (("NOTES_DIR", "vault"), ("PLUGINS_DIR", "plugins")):
        directory = Path(storage.name) / folder
        directory.mkdir()
        env.setenv(variable, str(directory))


#: 已知红名单（见 `tests/known_failures.txt` 的规则）。
#: 名单内失败报 xfailed（套件仍绿），名单内**变绿**报 XPASS(strict) 硬红 ——
#: 修好一条就必须删一行，所以这份名单只会变短。`STORYIDE_IGNORE_KNOWN_RED=1`
#: 关掉这层标记，用来确认"名单没有把执行吞掉"。
_KNOWN_FAILURES_FILE = Path(__file__).with_name("known_failures.txt")
_IGNORE_KNOWN_RED_ENV = "STORYIDE_IGNORE_KNOWN_RED"


def _known_failures() -> frozenset[str]:
    if os.environ.get(_IGNORE_KNOWN_RED_ENV, "").strip() not in {"", "0"}:
        return frozenset()
    try:
        text = _KNOWN_FAILURES_FILE.read_text(encoding="utf-8")
    except OSError:
        return frozenset()
    return frozenset(
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )


def pytest_collection_modifyitems(config, items):
    known = _known_failures()
    if not known:
        return
    for item in items:
        if item.nodeid in known:
            item.add_marker(
                pytest.mark.xfail(
                    strict=True,
                    reason=(
                        "known baseline failure (tests/known_failures.txt); "
                        "fix it and delete its line"
                    ),
                )
            )


def submitted_turn(response, *, what: str = "提交响应"):
    """从提交响应里取 `turn`；`null` 时把**准备状态**写进错误信息。

    `POST /api/agent/sessions/{id}/messages` 的 `turn` 可以是 `null`：
    提交还在 `waiting_predecessor` / `preparing` / `compacting`（异步准备）。
    直接 `response.json()["turn"]["id"]` 会得到
    `TypeError: 'NoneType' object is not subscriptable` —— 错误信息指不到
    「还在准备中」这个事实，读的人会以为是产品坏了。

    用法：`turn = submitted_turn(response)`。
    需要等它准备完的用例用 `wait_for_submitted_turn(client, ...)`。
    """

    body = response.json()
    turn = body.get("turn")
    if turn is not None:
        return turn
    preparation = body.get("submission") or {}
    status = preparation.get("status") or "unknown"
    raise AssertionError(
        f"{what}没有回合：提交还在 {status}（`turn` 为 null）。"
        f"用 `wait_for_submitted_turn(client, session_id, request_id)` 等它准备完，"
        f"或显式断言这个状态。"
    )


def wait_for_submission(client, session_id: str, request_id: str, *, project_id: str,
                        timeout: float = 30.0, what: str = "提交"):
    """轮询一次提交，直到它有回合或准备失败；返回那一份提交体。

    提交是异步准备的：202 里只有 `status: preparing`。**准备失败时不会有回合**
    （例如预览过期 → `context_preview_stale`），所以只等 `turn` 会等满超时，
    错误信息也指不到真正的原因。这里把"失败"也当成终态返回，让用例自己断言。
    """

    import time

    deadline = time.monotonic() + timeout
    last = "unknown"
    while time.monotonic() < deadline:
        response = client.get(
            f"/api/agent/sessions/{session_id}/submissions/{request_id}",
            params={"project_id": project_id},
        )
        if response.status_code == 200:
            body = response.json()
            if body.get("turn") is not None or str(body.get("status") or "") == "failed":
                return body
            last = str(body.get("status") or last)
        time.sleep(0.05)
    raise AssertionError(f"{what}在 {timeout}s 内没有落定（最后状态：{last}）")


def wait_for_submitted_turn(client, session_id: str, request_id: str, *, project_id: str,
                             timeout: float = 30.0, what: str = "提交"):
    """轮询 `/submissions/{request_id}` 直到提交落地，返回它的 `turn`。

    提交是**异步准备**的（`waiting_predecessor` / `preparing` / `compacting`）。
    测试该按产品的节奏等，而不是假设它同步完成。
    """

    import time

    deadline = time.monotonic() + timeout
    last = "unknown"
    while time.monotonic() < deadline:
        response = client.get(
            f"/api/agent/sessions/{session_id}/submissions/{request_id}",
            params={"project_id": project_id},
        )
        if response.status_code == 200:
            body = response.json()
            if body.get("turn") is not None:
                return body["turn"]
            last = str(body.get("status") or last)
        time.sleep(0.05)
    raise AssertionError(f"{what}在 {timeout}s 内没有落地（最后状态：{last}）")


@pytest.fixture(autouse=True)
def isolate_provider_credentials(monkeypatch, tmp_path):
    """Keep provider credential tests out of the developer's real config."""

    monkeypatch.setenv(
        "STORYIDE_PROVIDER_CONFIG_FILE",
        str(tmp_path / "agent" / "providers.json"),
    )
    monkeypatch.setenv("OPENCODE_AUTH_FILE", str(tmp_path / "opencode-auth.json"))
    monkeypatch.setenv("STORYIDE_MODELS_DEV_CACHE_FILE", str(tmp_path / "models-dev.json"))
    monkeypatch.setenv("STORYIDE_PLUGIN_TRUST_FILE", str(tmp_path / "plugin-trust.json"))
    monkeypatch.setenv("STORYIDE_SESSION_SECRET_FILE", str(tmp_path / "session-secret"))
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
def api_client(monkeypatch, tmp_path):
    """Run the app against a fresh vault, plugin directory and project registry per test."""

    from fastapi.testclient import TestClient

    from backend import main
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    registry = ProjectContextRegistry(default_project_id=main._story_project_id)
    monkeypatch.setattr(main.app.state.runtime, "project_contexts", registry)
    monkeypatch.setattr(main, "_project_contexts", registry)
    with TestClient(main.app) as test_client:
        yield test_client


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
    monkeypatch.setitem(main_module.app.state._state, "static_root", tmp_path)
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
    monkeypatch.setitem(main_module.app.state._state, "static_root", empty)
    return empty
