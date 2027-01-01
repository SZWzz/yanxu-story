"""浏览器门不许依赖「别的 spec 先跑过」（P1，2026-11-25）。

审计发现：`agent-tasks.spec.ts` 与 `authoring-approval.spec.ts` 单独跑会稳定失败，
错误是「首次初始化弹窗挡住了点击」：

```
<div role="dialog" aria-modal="true" aria-label="正在加载初始化设置" ...> intercepts pointer events
```

根因不是 `sidebar.ts` 的静默跳过（我一开始这么以为，错了），是**顺序依赖**：
临时 vault 里项目还没被认领，`ProjectShell` 就挂出初始化弹窗；
全量跑时字母序靠前的 `agent-workspace.spec.ts` 调了 `ensureExistingStoryWorkspace`
把它认领掉，后面的 spec 才「碰巧」能跑。

这一文件守的是「每个 spec 自己负责自己的前置」这一层。
单独跑一条 spec 必须和全量跑它得到同一个结果 —— 否则失败信息会指向错误的地方
（这次就指错了：我花了半轮去查 `sidebar.ts`）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BROWSER_TESTS = ROOT / "frontend" / "browser-tests"

#: 会打开侧栏搜索的 helper —— 它要求工作区已经初始化完（否则弹窗挡住）。
_NEEDS_WORKSPACE = "fillSidebarSearch"

#: 自己起隔离后端、自带临时 vault 的 spec：它们的 vault 是全新的，
#: 但 `startIsolatedBackend` 会自己认领项目，所以不需要这个 helper。
_SELF_CONTAINED = "startIsolatedBackend"


def _specs() -> list[Path]:
    return sorted(BROWSER_TESTS.glob("*.spec.ts"))


def test_every_spec_that_needs_an_initialized_workspace_says_so():
    """用 `fillSidebarSearch` 的 spec 必须自己认领项目，不许靠别人先跑。"""

    offenders = []
    for path in _specs():
        source = path.read_text(encoding="utf-8")
        if _NEEDS_WORKSPACE not in source:
            continue
        if "ensureExistingStoryWorkspace" in source:
            continue
        if _SELF_CONTAINED in source:
            continue
        offenders.append(path.name)

    assert not offenders, (
        "这些 spec 用 fillSidebarSearch 却没认领项目，单独跑会被初始化弹窗挡住：\n  "
        + "\n  ".join(offenders)
    )


def test_the_scan_actually_finds_specs():
    """一条空扫描会让上面那条永远绿。"""

    specs = _specs()
    assert len(specs) > 80, f"只扫到 {len(specs)} 个 spec，扫描器坏了"
    needing = [p for p in specs if _NEEDS_WORKSPACE in p.read_text(encoding="utf-8")]
    assert len(needing) > 5, f"只找到 {len(needing)} 个用 fillSidebarSearch 的 spec"


def test_the_workspace_helper_is_idempotent():
    """`ensureExistingStoryWorkspace` 必须能重复调用（每个 spec 都会调一次）。"""

    source = (BROWSER_TESTS / "existing-story-workspace.ts").read_text(encoding="utf-8")
    # 已经有项目就直接返回，不再 POST
    assert "catalog.projects.some" in source
    assert "return" in source


def _strip_comments(source: str) -> str:
    """去掉行注释 —— 注释里提到 `fillSidebarSearch` 不该被当成一次调用。

    第一版判据就栽在这里：`authoring-approval.spec.ts` 的注释写着
    「`fillSidebarSearch` 会等一个不存在的 searchbox」，`find` 匹配到注释，
    于是把一条**已经修好**的 spec 报成违规。
    """

    return "\n".join(line.split("//", 1)[0] for line in source.splitlines())


def test_every_spec_waits_for_the_shell_before_searching_the_sidebar():
    """`page.goto` / `page.reload` 之后立刻 `fillSidebarSearch` 是竞态。

    `authoring-approval.spec.ts` 就是这么失败的 —— 15s 超时，错误只说
    「等 searchbox 超时」，不说「你没等页面就绪」。
    """

    offenders = []
    for path in _specs():
        source = _strip_comments(path.read_text(encoding="utf-8"))
        if _NEEDS_WORKSPACE not in source:
            continue
        # 每一次导航（goto 或 reload）之后、第一次搜索之前，必须等过外壳就绪。
        for match in re.finditer(r"await page\.(?:goto|reload)\([^)]*\);", source):
            tail = source[match.end():]
            first_search = tail.find(_NEEDS_WORKSPACE)
            if first_search < 0:
                continue
            if "workspace-status" not in tail[:first_search]:
                line = source[:match.start()].count("\n") + 1
                offenders.append(f"{path.name}:{line} 导航之后没等 workspace-status 就搜索")

    assert not offenders, "\n  ".join(sorted(set(offenders)))


def test_specs_with_many_polls_and_drags_set_their_own_timeout():
    """多次 `expect.poll` + 鼠标拖拽的 spec 必须显式给 timeout。

    Playwright 默认 30s。`graph-face.spec.ts` 有 4 处 `expect.poll` + 3 次拖拽，
    单独跑 2.0s，全量跑（92 个 spec 串行、共享后端已跑十几分钟）会超 30s。

    **判据刻意只覆盖这一类**：起隔离后端的 spec（9 个）历史上都通过 ——
    「起后端」本身不必然超时，把它们也纳入会变成一条永远红的门。
    判据要钉的是**实测失败过的形状**，不是「看起来可能慢」的形状。
    """

    offenders = []
    for path in _specs():
        source = _strip_comments(path.read_text(encoding="utf-8"))
        if "test.setTimeout" in source:
            continue
        polls = source.count("expect.poll")
        drags = source.count("page.mouse.down()")
        if polls >= 3 and drags >= 2:
            offenders.append(f"{path.name}（{polls} 处 poll + {drags} 次拖拽）")

    assert not offenders, (
        "这些 spec 有多次轮询 + 拖拽却没设 timeout，全量跑会超默认 30s：\n  "
        + "\n  ".join(offenders)
    )


def test_the_global_timeout_leaves_room_for_the_slowest_specs():
    """全局 timeout 必须比实测最慢的 spec 宽 —— 否则机器稍慢就红。

    2026-11-26 实测：`capability-status` 25.6s、`perf-budget` 26.3s，
    而 Playwright 默认 30s 只差 4s。失败信息只会说「超时」，
    不会说「这条本来就慢」—— 那种红是噪声，不是信号。
    """

    import re

    config = (ROOT / "frontend" / "playwright.config.ts").read_text(encoding="utf-8")
    # 只认**顶层** timeout（缩进 2 空格）。`webServer` 里那个（缩进 4 空格）是
    # 「后端启动等多久」，不是「一条测试跑多久」—— 第一版判据匹配到了它，于是
    # 删掉顶层 timeout 也照样绿。
    match = re.search(r"^  timeout:\s*([\d_]+)", config, re.M)
    assert match, "playwright.config.ts 没有顶层 timeout，用的是 Playwright 默认 30s"
    value = int(match.group(1).replace("_", ""))
    assert value >= 60_000, f"全局 timeout 只有 {value}ms，比实测最慢的 26.3s 余量不足"


def test_the_browser_gate_never_inherits_the_repository_identity_config():
    """浏览器门必须显式关掉账号服务，否则仓库 `config.yaml` 一改就全红。

    2026-12-03 的 `ec3913a7` 把 `identity.url` 写进 `config.yaml`（作者本机要登录），
    而 `playwright.config.ts` 只设了 `AUTHENTICATION_ENABLED=false`。引擎在
    `identity.url` 非空时要求账号会话，于是临时 vault 里每个 `/api/*` 都回 401：
    实测 **283 failed / 5 passed**，失败信息全是
    `Cannot read properties of undefined (reading 'projectId')` —— 指不到真正的原因。

    判据钉的是「门禁的输入不来自仓库配置」：**每一个**自己起后端的入口都必须显式给出
    `STORYIDE_IDENTITY_URL`（空串也算显式）。只查 `playwright.config.ts` 和
    `isolatedBackend.ts` 不够 —— 第一版就是这么写的，全量跑仍有 `onboarding` 与
    `perf-budget` 两条红，因为它们各自 `spawn` 后端、各自继承 `process.env`。
    """

    config = (ROOT / "frontend" / "playwright.config.ts").read_text(encoding="utf-8")
    assert "STORYIDE_IDENTITY_URL" in config, (
        "playwright.config.ts 的 webServer.env 没有显式设置 STORYIDE_IDENTITY_URL；"
        "仓库 config.yaml 一旦写上 identity.url，整个浏览器门会因 401 全红"
    )

    offenders = []
    for path in sorted(BROWSER_TESTS.glob("*.ts")):
        source = path.read_text(encoding="utf-8")
        if "spawn(" not in source:
            continue
        if "STORYIDE_IDENTITY_URL" not in source:
            offenders.append(path.name)

    assert not offenders, (
        "这些文件自己起后端却继承了仓库的 identity 配置，会因 401 全红：\n  "
        + "\n  ".join(offenders)
    )


def test_browser_backends_keep_user_settings_inside_their_throwaway_environment():
    launchers = [ROOT / "frontend" / "playwright.config.ts"] + [
        path for path in sorted(BROWSER_TESTS.glob("*.ts"))
        if "spawn(" in _strip_comments(path.read_text(encoding="utf-8"))
    ]
    for launcher in launchers:
        source = _strip_comments(launcher.read_text(encoding="utf-8"))
        # Some launchers also spawn a stub provider or a history seeder.
        # Scope the ordering check to the environment of the actual app.
        backend_env = next(
            block for block in re.findall(r"\benv:\s*\{([^}]+)", source)
            if "NOTES_DIR: vault" in block
        )
        assert "isolatedWorkspace(" in source, launcher.name
        assert "...isolatedSettings(settingsDir)" in backend_env, launcher.name
        assert backend_env.rfind("...process.env") < backend_env.rfind("...isolatedSettings(settingsDir)")
    helper = (BROWSER_TESTS / "pythonCommand.ts").read_text(encoding="utf-8")
    for name in (
        "STORYIDE_PLUGIN_TRUST_FILE", "STORYIDE_SESSION_SECRET_FILE", "STORYIDE_MODELS_DEV_CACHE_FILE",
        "STORYIDE_MCP_CONFIG_FILE", "STORYIDE_MCP_SECRETS_FILE", "STORYIDE_PROVIDER_CONFIG_FILE", "OPENCODE_AUTH_FILE",
    ):
        assert f"{name}: join(settingsDir," in helper
    assert "settingsDir: join(root, 'settings')" in helper
    assert "vault: join(root," in helper


def test_the_browser_gate_does_not_rewrite_committed_evidence():
    """跑门禁不该改动版本库里的截图证据。

    2026-12-02 评分卡记过这条：`material-acceptance`、`plan-authoring`、
    `ui-review-regressions` 等把截图直接写进 `docs/implementation/**`，跑完 374 项后
    `git status` 多出 9 个已跟踪 PNG 被改。后果不是"多一步还原"，而是**证据会漂**：
    提交过的截图被下一次跑覆盖，而文档仍按旧图描述，谁也不知道哪张是真的。

    判据：spec 里的截图路径必须经过 `evidencePath()`（默认落 Playwright 输出目录，
    只有显式设 `STORYIDE_EVIDENCE_DIR` 才写回 `docs/`），不许直接 `join(... 'docs' ...)`。
    """

    offenders = []
    for path in sorted(BROWSER_TESTS.glob("*.ts")):
        source = _strip_comments(path.read_text(encoding="utf-8"))
        for number, line in enumerate(source.splitlines(), start=1):
            if "join(" not in line:
                continue
            if "'docs'" not in line and '"docs"' not in line:
                continue
            offenders.append(f"{path.name}:{number} 直接拼了 docs/ 路径")

    assert not offenders, (
        "这些 spec 直接往 docs/ 写截图，跑一次门禁就改一次已提交的证据：\n  "
        + "\n  ".join(offenders)
    )
