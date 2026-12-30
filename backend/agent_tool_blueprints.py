"""蓝图 Agent 工具适配器（B09）。

两个工具，职责分得很清楚：

* ``read_blueprint`` —— 只读当前作用域的规划，并把**服务端算出的目标指纹**交给模型
  （`content_hash` / 采用指针 / 全书依赖）。模型下一轮要暂存提案时必须把这些指纹原样传回，
  服务端据此判断「提案是不是基于作者现在看得见的规划」。
* ``stage_blueprint_proposal`` —— 把模型写出的规划**暂存**成一份 `proposed` 草稿。

这里刻意没有第三个工具：**不注册 adopt**。采用是作者在蓝图页面上的明确动作；会话的
auto/full 授权不能替作者选择蓝图。这一条由工具目录保证（`test_agent_blueprint_tools` 里对
模型可见工具名做了断言），而不是靠描述文字提醒模型别这么做。

作用域也由服务端判定：会话若绑定了某一章，就只能读写那一章（或全书）；请求别的章一律拒绝。
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from .agent_links import blueprint_link, blueprint_proposal_link
from .agent_tool_contracts import AgentToolContext, _agent_idempotency_key
from .agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from .story_canonical import canonical_hash
from .story_blueprint_rules import BlueprintValidationError, parse_scope_key
from .story_blueprint_service import BlueprintConflict, BlueprintNotFound

_CHAPTER_OUTLINE_MARKER = re.compile(r"(?:细纲|章纲)\s*[：:]")


def _service(context: AgentToolContext):
    return context.store.blueprint_service()


def _bound_chapter(context: AgentToolContext) -> str | None:
    """会话/回合绑定的章；没有绑定就是项目级会话（可读写全书）。"""

    bound = str((context.context_snapshot or {}).get("chapter_id") or "").strip()
    return bound or None


def _resolve_scope(context: AgentToolContext, requested: str | None) -> str:
    """把请求的作用域解析成服务端认可的那一个，跨章/跨作用域一律拒绝。"""

    bound = _bound_chapter(context)
    if requested:
        scope = parse_scope_key(requested)
        if scope["kind"] == "chapter":
            chapter_id = str(scope["chapter_id"])
            if bound and chapter_id != bound:
                raise ToolRejected(
                    "blueprint_scope_mismatch: 这个任务绑定的是另一章，不能读写别的章节蓝图。"
                )
            return f"chapter:{chapter_id}"
        return "book"
    return f"chapter:{bound}" if bound else "book"


def read_blueprint(context: AgentToolContext, args: Any) -> Mapping[str, Any]:
    """只读当前作用域；返回的指纹就是模型暂存提案时必须回传的目标。"""

    scope_key = _resolve_scope(context, getattr(args, "scope_key", None))
    try:
        current = _service(context).current(scope_key)
    except BlueprintNotFound as exc:
        raise ToolRejected(f"blueprint_not_found: {exc.message}") from exc
    except BlueprintValidationError as exc:
        raise ToolArgsInvalid(f"blueprint_scope_invalid: {exc.message}") from exc
    target = current["target_ref"]
    result = {
        "scope_key": scope_key,
        "content": current["content"],
        "adopted_revision_id": current["adopted_revision_id"],
        "content_hash": current["content_hash"],
        "alignment": current["alignment"],
        "diagnostics": current["diagnostics"],
        # 暂存提案时要原样回传的冻结指纹（服务端算的，不是模型猜的）。
        "target": {
            "scope_key": target["scope_key"],
            "current_content_hash": target["current_content_hash"],
            "adopted_revision_id": target["adopted_revision_id"],
            "book_revision_id": target["book_revision_id"],
        },
    }
    if scope_key.startswith("chapter:"):
        result["predecessor_handoff"] = current.get("predecessor_handoff")
        result["continuity_status"] = current.get("continuity_status")
    link = blueprint_link(scope_key)
    if link is not None:
        result["link"] = link
    return result


def stage_blueprint_proposal(context: AgentToolContext, args: Any) -> Mapping[str, Any]:
    """暂存一份 AI 提案。不会采用，也不会改动 current 或正文。"""

    scope_key = _resolve_scope(context, getattr(args, "scope_key", None))
    target_snapshot = {
        "scope_key": scope_key,
        "current_content_hash": str(getattr(args, "expected_current_hash", "") or ""),
        "adopted_revision_id": getattr(args, "expected_adopted_revision_id", None),
        "book_revision_id": getattr(args, "expected_book_revision_id", None),
    }
    content = getattr(args, "content", None)
    if not isinstance(content, Mapping):
        raise ToolArgsInvalid("blueprint_content_invalid: content 必须是对象。")
    if scope_key == "book":
        structure = content.get("structure")
        if isinstance(structure, str) and _CHAPTER_OUTLINE_MARKER.search(structure):
            raise ToolArgsInvalid(
                "blueprint_scope_mismatch: 全书蓝图只写全书层面规划；逐章细纲/章纲必须写到对应章节的蓝图"
                "（scope_key: chapter:<id>）。请先用 list_story_chapters 确认章节；章节不存在时请作者先创建，"
                "不要把章节蓝图塞进全书蓝图的 structure。"
            )
    # 来源由**服务端**产生：模型不能自带 source，也不能自带 operation id。
    source = {
        "kind": "agent_tool_call",
        "id": str(context.tool_call_id or _agent_idempotency_key(context, "blueprint_proposal")),
        "hash": canonical_hash({"args": dict(getattr(args, "__dict__", {}) or {})}),
        "session_id": context.session_id,
    }
    operation_id = _agent_idempotency_key(context, "blueprint_proposal")
    try:
        result = _service(context).stage_proposal(
            target_snapshot=target_snapshot,
            content=content,
            source=source,
            operation_id=operation_id,
        )
    except BlueprintValidationError as exc:
        # 参数类问题（预算/字段）→ args_invalid：模型改小改对再来。
        raise ToolArgsInvalid(f"{exc.code}: {exc.message}") from exc
    except BlueprintConflict as exc:
        # 目标变了 → 明确拒绝，并要求重新读取，而不是照旧暂存。
        raise ToolRejected(f"{exc.code}: {exc.message}") from exc
    except BlueprintNotFound as exc:
        raise ToolRejected(f"blueprint_not_found: {exc.message}") from exc
    response = {"scope_key": scope_key, "proposal": result["proposal"]}
    link = blueprint_proposal_link(str(result["proposal"]["id"]))
    if link is not None:
        response["link"] = link
    return response


__all__ = ["read_blueprint", "stage_blueprint_proposal"]
