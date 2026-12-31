"""受控内联短链的唯一构造入口。

模型只能原样引用工具返回的 ``link``；这里集中定义 scheme、路由、query 键与 ID 形状，
避免各工具手拼 URL。短链永远不带 ``project_id``：项目归属由当前 ``ProjectShell`` 持有，
后端仍按当前项目做隔离校验。
"""

from __future__ import annotations

import re
from typing import Any, Mapping

APP_LINK_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
DELIVERY_ISSUE_CODES = frozenset(
    {
        "no_chapters",
        "chapter_not_completed",
        "chapter_content_missing",
        "stale_result",
        "blocking_finding",
    }
)
BLUEPRINT_TABS = frozenset({"plan", "workflow"})


def _safe_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value if APP_LINK_ID_RE.fullmatch(value) else None


def proposals_inbox_link() -> str:
    return "yanxu://version/proposals"


def proposal_link(proposal_id: str | None) -> str | None:
    safe = _safe_id(proposal_id)
    if safe is None:
        return None
    return f"yanxu://version/proposals?proposal={safe}"


def blueprint_proposal_link(proposal_id: str | None) -> str | None:
    return proposal_link(proposal_id)


def plot_link(
    chapter_id: str, *, graph_id: str | None = None, node_id: str | None = None
) -> str | None:
    if not _safe_id(chapter_id) or (graph_id is not None and not _safe_id(graph_id)):
        return None
    if node_id is not None and (not graph_id or not _safe_id(node_id)):
        return None
    link = f"yanxu://plot/chapter/{chapter_id}"
    if graph_id:
        link += f"?graph={graph_id}"
    if node_id:
        link += f"&node={node_id}"
    return link if len(link) <= 256 else None


def blueprint_link(scope_key: str, *, tab: str = "plan") -> str | None:
    if scope_key == "book":
        return "yanxu://blueprint/book"
    if tab not in BLUEPRINT_TABS:
        return None
    if not isinstance(scope_key, str) or not scope_key.startswith("chapter:"):
        return None
    chapter_id = _safe_id(scope_key[len("chapter:") :])
    if chapter_id is None:
        return None
    base = f"yanxu://blueprint/chapter/{chapter_id}"
    return f"{base}?tab=workflow" if tab == "workflow" else base


def delivery_link(*, chapter_id: str | None = None, issue: str | None = None) -> str:
    query: list[str] = []
    safe_chapter = _safe_id(chapter_id)
    if safe_chapter is not None:
        query.append(f"chapter={safe_chapter}")
    if issue in DELIVERY_ISSUE_CODES:
        query.append(f"issue={issue}")
    base = "yanxu://delivery"
    return f"{base}?{'&'.join(query)}" if query else base


def conversation_link(session_id: str | None) -> str | None:
    safe = _safe_id(session_id)
    if safe is None:
        return None
    return f"yanxu://conversation/{safe}"


def canon_proposal_session_id(row: Mapping[str, Any]) -> str | None:
    payload = row.get("payload")
    if isinstance(payload, Mapping):
        for key in ("session_id", "source_session_id"):
            safe = _safe_id(payload.get(key))
            if safe is not None:
                return safe
        source = payload.get("source")
        if isinstance(source, Mapping):
            safe = _safe_id(source.get("session_id"))
            if safe is not None:
                return safe
        scope = payload.get("scope")
        if isinstance(scope, Mapping):
            safe = _safe_id(scope.get("session_id"))
            if safe is not None:
                return safe
    operation_id = row.get("operation_id")
    if isinstance(operation_id, str):
        safe = _safe_id(operation_id.split(":", 1)[0])
        if safe is not None:
            return safe
    return None


__all__ = [
    "APP_LINK_ID_RE",
    "BLUEPRINT_TABS",
    "DELIVERY_ISSUE_CODES",
    "blueprint_link",
    "blueprint_proposal_link",
    "canon_proposal_session_id",
    "conversation_link",
    "delivery_link",
    "plot_link",
    "proposal_link",
    "proposals_inbox_link",
]
