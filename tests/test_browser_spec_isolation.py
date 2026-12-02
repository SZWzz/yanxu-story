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
