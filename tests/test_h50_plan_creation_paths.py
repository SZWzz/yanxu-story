"""H50-10（AC40 的一半）：只有作者控制面能创建计划候选。

"普通对话不强制 Plan"不能只靠"没有自动创建路径"这句口头保证——这里用静态扫描把它钉住：
`create_candidate(` 只允许出现在服务定义与计划路由里；对话/消息/工具等路径一旦偷偷建计划，本用例就红。
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ALLOWED = {
    Path("backend/agent_plan_service.py"),  # 服务定义
    Path("backend/http/routers/agent_plans.py"),  # 作者控制面
}


def test_only_the_author_control_surface_creates_plan_candidates() -> None:
    offenders: list[str] = []
    for path in sorted((REPO / "backend").rglob("*.py")):
        relative = path.relative_to(REPO)
        if relative in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8")
        if "create_candidate(" in text:
            offenders.append(relative.as_posix())
    assert offenders == [], f"这些模块在作者控制面之外创建计划候选：{offenders}"
