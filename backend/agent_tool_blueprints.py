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

import json
import re
from typing import Any, Mapping

from .agent_links import blueprint_link, blueprint_proposal_link
from .agent_tool_contracts import AgentToolContext, _agent_idempotency_key
from .agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from .agent_blueprint_intent import direct_blueprint_request
from .agent_tool_routing import bound_author_intent_text
from .agent_tool_scope import _chapter_verdict, tool_scope
from .story_canonical import canonical_hash
from .story_blueprint_rules import BlueprintValidationError, blueprint_content_hash, parse_scope_key
from .story_blueprint_settings import (
    REFERENCE_FIELDS, SECTION_FIELDS, STYLE_FIELDS, check_book_binding, preview_book_settings,
)
from .story_blueprint_service import BlueprintConflict, BlueprintNotFound

_CHAPTER_OUTLINE_MARKER = re.compile(r"(?:细纲|章纲)\s*[：:]")
_OUTLINE_ONLY = re.compile(
    r"(?:^|[，,。；;！!？?\n])\s*(?:请\s*)?(?:只|仅)(?:拟定|生成|更新|修改)\s*"
    r"(全书大纲|整体结构|本章大纲|章节大纲)(?=\s*(?:$|[，,。；;！!？?\n]))"
)


_UNVERIFIED = "blueprint_request_unverified: 无法核对这次请求，暂未保存提案。请重新确认蓝图范围。"


def verify_book_turn(context: AgentToolContext) -> Mapping[str, Any] | None:
    """Reject a missing or swapped selection before the gateway can replay an operation."""
    get_turn = getattr(context.agent_store, "get_turn", None)
    snapshot = context.context_snapshot
    try:
        turn = get_turn(context.turn_id) if get_turn else None
    except Exception as exc:
        raise ToolRejected(_UNVERIFIED) from exc
    saved = (turn or {}).get("context") or {}
    if (saved.get("_book_settings") != snapshot.get("_book_settings")
            or saved.get("book_selection") != snapshot.get("book_selection")
            or (turn and (turn.get("project_id") != context.project_id
                          or turn.get("session_id") != context.session_id or turn.get("id") != context.turn_id))):
        raise ToolRejected(_UNVERIFIED)
    if settings := snapshot.get("_book_settings") or snapshot.get("book_selection"):
        if settings.get("character_ids") or "voices" in settings.get("sections", ()):
            raise ToolRejected("角色声音卡已迁至人物资料，请从人物详情重新拟定。")
    return turn


def _outline_only(context: AgentToolContext, scope_key: str) -> bool:
    """Only the persisted author's request may narrow a proposal to its outline."""

    turn = verify_book_turn(context)
    if not turn or not isinstance(turn.get("prompt"), str) or not turn["prompt"].strip():
        raise ToolRejected(_UNVERIFIED)
    from .agent_author_constraints import unquoted_author_text

    snapshot = context.context_snapshot
    binding = snapshot.get("_blueprint_request")
    settings = snapshot.get("_book_settings")
    if ((settings and (scope_key != "book" or binding != {"scope_key": "book", "outline_only": False}))
            or (snapshot.get("book_selection") and not settings)):
        raise ToolRejected(_UNVERIFIED)
    if "_intent_policy_version" in snapshot:
        if binding is not None:
            if not isinstance(binding, Mapping) or binding.get("scope_key") != scope_key:
                raise ToolRejected("blueprint_scope_mismatch: 请核对已选的蓝图范围，再暂存提案。")
            if (type(binding.get("outline_only")) is not bool
                    or (turn.get("context") or {}).get("_blueprint_request") != binding):
                raise ToolRejected(_UNVERIFIED)
        elif snapshot.get("creative_team") and snapshot.get("_plot_phase") != "plan":
            raise ToolRejected("本轮协作未指定待审蓝图，请先与作者确认范围。")
        instruction = unquoted_author_text(turn["prompt"])
    else:
        instruction = bound_author_intent_text(turn["prompt"])
    matches = _OUTLINE_ONLY.findall(instruction)
    chapter = str(turn.get("chapter_id") or "").strip()
    expected = {"book" if match in ("全书大纲", "整体结构") else f"chapter:{chapter}" for match in matches}
    direct = direct_blueprint_request(instruction)
    if direct:
        target, _ = direct
        if target == "current":
            target = "chapter" if chapter else "book"
        expected.add("book" if target == "book" else f"chapter:{chapter}")
    if expected and expected != {scope_key}:
        raise ToolRejected("blueprint_scope_mismatch: 请核对作者指定的全书或本章范围，再暂存提案。")
    return bool(matches) or bool(direct and direct[1]) or bool(isinstance(binding, Mapping) and binding.get("outline_only"))


def _service(context: AgentToolContext):
    return context.store.blueprint_service()


def _bound_chapter(context: AgentToolContext) -> str | None:
    """会话/回合绑定的章；没有绑定就是项目级会话（可读写全书）。"""

    bound = str((context.context_snapshot or {}).get("chapter_id") or "").strip()
    return bound or None


def _resolve_scope(
    context: AgentToolContext, requested: str | None
) -> tuple[str, Mapping[str, Any], dict[str, Any] | None]:
    """把请求的作用域解析成服务端认可的那一个，跨章/跨作用域一律拒绝。"""

    bound = _bound_chapter(context)
    if context.context_snapshot.get("_book_settings") or context.context_snapshot.get("book_selection"):
        if requested not in {None, "book"}:
            raise ToolRejected("blueprint_scope_mismatch: 本轮只处理选定的全书设定。")
        return "book", {}, None
    scope = parse_scope_key(requested or (f"chapter:{bound}" if bound else "book"))
    if scope["kind"] == "book":
        return "book", {}, None
    chapter_id = str(scope["chapter_id"])
    if bound and chapter_id != bound:
        raise ToolRejected(
            "blueprint_scope_mismatch: 这个任务绑定的是另一章，不能读写别的章节蓝图。"
        )
    if context.store.get_chapter(chapter_id) is None:
        raise ToolRejected("chapter not found")
    # Older blueprint contexts omitted the scope; they may still open their
    # planning metadata but must never receive the author's cognition report.
    active = tool_scope(
        context, chapter_id=chapter_id, allow_missing_pov="scope" not in context.context_snapshot
    )
    return f"chapter:{chapter_id}", active, _chapter_verdict(context, active, chapter_id)


def project_book_content(content: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, Any]:
    fields = [field for section in settings["sections"] for field in SECTION_FIELDS[section]]
    result = {key: content[key] for key in fields if key in content}
    for key, allowed in (("style_profile", STYLE_FIELDS), ("reference_isolation", REFERENCE_FIELDS)):
        if key in result:
            result[key] = {k: v for k, v in result[key].items() if k in allowed}
    return result


def preview_selected_book(context: AgentToolContext, args: Any) -> Mapping[str, Any]:
    from .agent_limits import bounded_value
    settings = context.context_snapshot["_book_settings"]
    if _outline_only(context, args.scope_key or "book"):
        raise ToolRejected("请确认本轮全书设定的范围。")
    try:
        with context.store.transaction():
            current = _service(context).current("book")
            target = current["target_ref"]
            if (args.expected_current_hash != target["current_content_hash"]
                    or args.expected_adopted_revision_id != target["adopted_revision_id"]
                    or args.expected_book_revision_id != target["book_revision_id"]):
                raise ToolRejected("blueprint_stale: 请核对全书版本后再拟定。")
            merged = preview_book_settings(context.store, current, args.content, settings)
    except BlueprintValidationError as exc:
        error = ToolRejected if exc.code == "blueprint_stale" else ToolArgsInvalid
        raise error(f"{exc.code}: {exc.message}") from exc
    before = project_book_content(current["content"], settings)
    after = project_book_content(merged, settings)
    changed = [k for k in after if before.get(k) != after[k]]
    return {
        "operation": "stage_blueprint_proposal", "project_id": context.project_id,
        "target": "book", "summary": "暂存一份全书设定提案，待作者在蓝图中审阅。", "risk": "low",
        "reversible": True, "staged_only": True, "changed_fields": changed,
        "before": bounded_value({k: before.get(k) for k in changed}, 8000),
        "after": bounded_value({k: after[k] for k in changed}, 8000),
        "approval_baseline": {
            "before_hash": current["content_hash"], "adopted_revision_id": target["adopted_revision_id"],
            "book_revision_id": target["book_revision_id"], "merged_content_hash": blueprint_content_hash(merged),
            "scope_hash": canonical_hash(settings),
        },
    }


def read_blueprint(context: AgentToolContext, args: Any) -> Mapping[str, Any]:
    """只读当前作用域；返回的指纹就是模型暂存提案时必须回传的目标。"""

    scope_key, active, blocked = _resolve_scope(context, getattr(args, "scope_key", None))
    if blocked is not None:
        return {"project_id": context.project_id, "scope": active, "withheld": [blocked]}
    settings = context.context_snapshot.get("_book_settings") or context.context_snapshot.get("book_selection")
    try:
        if settings and scope_key == "book":
            with context.store.transaction():
                current = _service(context).current(scope_key)
                if "_book_settings" in context.context_snapshot:
                    check_book_binding(context.store, current, settings)
                else:
                    if current["adopted_revision_id"] != settings["base_revision_id"]:
                        raise ToolRejected("全书蓝图版本已变化，请重新核对。")
        else:
            current = _service(context).current(scope_key)
    except BlueprintNotFound as exc:
        raise ToolRejected(f"blueprint_not_found: {exc.message}") from exc
    except BlueprintValidationError as exc:
        if exc.code == "blueprint_stale":
            raise ToolRejected(f"{exc.code}: {exc.message}") from exc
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
    if scope_key == "book" and settings:
        result["content"] = project_book_content(current["content"], settings)
        result["allowed_fields"] = [k for section in settings["sections"] for k in SECTION_FIELDS[section]]
        for key, fields in (("style_profile", STYLE_FIELDS), ("reference_isolation", REFERENCE_FIELDS)):
            if key in result["allowed_fields"]:
                result.setdefault("allowed_subfields", {})[key] = sorted(fields)
    if scope_key.startswith("chapter:"):
        chapter_id = scope_key.split(":", 1)[1]
        handoff = current.get("predecessor_handoff")
        snapshot = context.context_snapshot
        previous_id = handoff.get("chapter_id") if isinstance(handoff, Mapping) else None
        blocked = _chapter_verdict(context, active, str(previous_id)) if previous_id else None
        plotting = snapshot.get("_plot_handoff_chapter_id") == chapter_id
        if plotting:
            # A queue may point to a different predecessor or to a staged
            # chapter. Do not revive the ordinary, possibly stale, settlement.
            evidence = json.loads(snapshot.get("_plot_instruction") or "{}")
            handoff = evidence.get("predecessor_handoff")
            if handoff and handoff["chapter_id"] != previous_id and not blocked:
                blocked = _chapter_verdict(context, active, handoff["chapter_id"])
        if blocked is not None or plotting:
            result["diagnostics"] = [
                row for row in current["diagnostics"] if not row["code"].startswith("continuity_")
            ]
        if blocked is not None:
            result["withheld"] = [blocked]
            continuity = current["content"].get("continuity")
            if isinstance(continuity, Mapping) and "inherits_from" in continuity:
                # Keep the original server fingerprint for the proposal CAS. Only
                # redact the predecessor references from the model's projection.
                result["content"] = {
                    **current["content"],
                    "continuity": {k: v for k, v in continuity.items() if k != "inherits_from"},
                }
        result["predecessor_handoff"] = None if blocked else handoff
        result["continuity_status"] = None if blocked or plotting else current.get("continuity_status")
        if context.context_snapshot.get("_plot_phase") == "plan":
            from .agent_tool_plot import ensure_plot_scope, plot_blueprints

            ensure_plot_scope(context, chapter_id, {"nodes": []})
            choices = plot_blueprints(context, chapter_id, adopted=current["alignment"] == "adopted")
            if blocked:
                candidate = choices.get("selected_content") or {}
                candidate.pop("continuity", None)
            result["plot_blueprints"] = choices
        chapter_content = current["content"] if isinstance(current.get("content"), Mapping) else {}
        from .story_style_compiler import chapter_voice_ids, resolve_character_voices
        onstage_ids = chapter_voice_ids(chapter_content)
        if onstage_ids:
            names, cards = resolve_character_voices(context.store, active, onstage_ids)
            if cards:
                result["onstage_voice_cards"] = [{**card, "name": names[card["entity_id"]]} for card in cards]
        if active["purpose_applied"] == "author_view":
            try:
                from .story_cognition_hints import compute_onstage_cognition_gaps

                gaps = compute_onstage_cognition_gaps(context.store, chapter_id=chapter_id)
                gap_count = int(gaps.get("gap_count") or 0)
                prompt_block = str(gaps.get("prompt_block") or "").strip()
                if gap_count > 0 and prompt_block:
                    result["onstage_cognition_gaps"] = {
                        "gap_count": gap_count,
                        "prompt_block": prompt_block,
                    }
            except Exception:
                pass
    link = blueprint_link(scope_key)
    if link is not None:
        result["link"] = link
    return result


def stage_blueprint_proposal(context: AgentToolContext, args: Any) -> Mapping[str, Any]:
    """暂存一份 AI 提案。不会采用，也不会改动 current 或正文。"""

    scope_key, _active, blocked = _resolve_scope(context, getattr(args, "scope_key", None))
    if blocked is not None:
        raise ToolRejected("chapter not found")
    planning = context.context_snapshot.get("_plot_phase") == "plan"
    if planning:
        from .agent_tool_plot import require_plot_target

        require_plot_target(context, scope_key.removeprefix("chapter:") if scope_key.startswith("chapter:") else "")
    outline_only = _outline_only(context, scope_key)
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
    if planning:
        source["turn_id"] = context.turn_id
    operation_id = _agent_idempotency_key(context, "blueprint_proposal")
    settings = context.context_snapshot.get("_book_settings")
    scoped_args = {}
    if settings:
        baseline = context.approval_baseline
        if baseline.get("scope_hash") != canonical_hash(settings) or not baseline.get("merged_content_hash"):
            raise ToolRejected("blueprint_stale: 请重新核对本轮范围与设定预览。")
        scoped_args = {"book_settings": settings, "expected_merged_hash": baseline["merged_content_hash"]}
        source["turn_id"] = context.turn_id
        operation_id = "book-settings:" + canonical_hash(
            [context.project_id, settings["instance"], context.session_id, context.turn_id]
        )
    if context.context_snapshot.get("creative_team") and not planning:
        if not context.context_snapshot.get("_creative_team_proposal"):
            raise ToolRejected("本轮没有授权暂存蓝图提案。")
        # Multiple tool calls in a single turn compete for one transactional receipt.
        source["turn_id"] = context.turn_id
        operation_id = "creative:" + canonical_hash([context.project_id, context.session_id, context.turn_id])
    try:
        result = _service(context).stage_proposal(
            target_snapshot=target_snapshot,
            content=content,
            source=source,
            operation_id=operation_id,
            outline_only=outline_only,
            **scoped_args,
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
