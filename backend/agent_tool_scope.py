"""Turn-bound scope resolution and history projection for Agent execution."""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping

from .agent_child_scope import CHILD_ARTIFACT_SCOPE_KEY
from .agent_tool_contracts import AgentToolContext
from .agent_tool_provenance import (
    policy_descriptor,
    policy_fingerprint,
    provenance_from_message,
    provenance_sources_current,
)
from .scope_projection import project_cognitive_record
from .story_character_profile_rules import VOICE_FIELDS
from .story_state import COGNITION_BEARING_RECORD_TYPES, StoryStateError, StoryStateStore


def _judgeable(store: StoryStateStore, records: Any) -> list[tuple[str, str]]:
    """Only pass records belonging to this project into scope adjudication."""

    return store.judgeable_records(records)


def _unique_withheld(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for row in rows:
        key = (str(row.get("record_type") or ""), str(row.get("record_id") or ""))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def _withheld_record(active: Mapping[str, Any], verdict: Mapping[str, Any]) -> dict[str, Any]:
    """挡下的那条只回身份与理由 —— §4.3 要的是"不揭露"，连顺带回声都不该有。"""

    return {
        "record_type": str(verdict.get("record_type") or ""),
        "record_id": str(verdict.get("record_id") or ""),
        "reason": str(verdict.get("reason") or ""),
        "epistemic": str(verdict.get("epistemic") or ""),
        "coverage_gap": bool(verdict.get("coverage_gap")),
        "viewer_entity_id": active["viewer_entity_id"],
    }


def _scope_window(
    limit: int,
    fetch_page: Callable[[int, int], list[Any]],
    judge: Callable[[list[Any]], tuple[list[Any], list[dict[str, Any]]]],
) -> tuple[list[Any], list[dict[str, Any]]]:
    """**先判后切**：一页判一次，凑满名额就停 —— 被挡的那一行不许占掉可给那一行的名额。

    原来各处写的都是 `store.list_*()[: args.limit]` 之后才判范围，两处不对：
    1. 窗口里被挡的行把名额吃掉，POV 档拿到比 `limit` 少甚至空的列表，而窗口外明明有可给的行 ——
       这些工具没有 offset，模型问不回来，只能把"没读到"当成"没有"。
    2. `withheld` 因此只说窗口内挡下的那些，读起来像"这一趟能问的都问过了"。

    也不是一次把整表判完：`filter_records_for_scope` 逐条要开好几次查询（2026-09-27 本机实测约
    1.2 ms/条），几百行的表会把一次清单调用拖到几百毫秒。判到凑满即停，代价绑在 `limit` 上；
    只有真被挡下行时才继续往下走。走满名额之后剩下的行既不给也不点名，那正是 `limit` 的含义。
    """

    kept: list[Any] = []
    withheld: list[dict[str, Any]] = []
    previous_page: list[Any] | None = None
    offset = 0
    size = max(1, int(limit))
    while len(kept) < size:
        page = fetch_page(offset, size)
        if not page or page == previous_page:
            break
        previous_page = page
        allowed, blocked = judge(page)
        kept.extend(allowed[: size - len(kept)])
        withheld.extend(blocked)
        offset += len(page)
        if len(page) < size:
            break
    return kept, _unique_withheld(withheld)


def _sliced(rows: list[Any]) -> Callable[[int, int], list[Any]]:
    """Expose an in-memory list through the same offset/limit page contract."""

    def fetch(offset: int, size: int) -> list[Any]:
        return rows[offset : offset + size]

    return fetch


def _canonical_record_text(record_type: str, payload: Mapping[str, Any]) -> str:
    fields = {
        "fact": ("predicate", "object_value", "status"),
        "relationship": ("relation_type", "status"),
        "relationship_episode": ("status", "occurrence", "note"),
        "event": ("title", "summary", "occurrence"),
        "thread": ("title", "summary", "status"),
        "thread_node": ("stage", "note", "occurrence"),
    }.get(record_type, ())
    return "\n".join(
        f"{name}: {payload[name]}" for name in fields if str(payload.get(name) or "").strip()
    )


def _record_verdict(
    ctx: AgentToolContext, active: Mapping[str, Any], record_type: str, record_id: str
) -> dict[str, Any] | None:
    """单条记录的范围判定：None = 可给；否则回挡下的说明（只带身份与理由）。

    拿着 id 再问一次，和从搜索里直接读到正文，是同一条泄漏的两半 —— 只堵前一半
    等于允许模型用历史里那条 id 把秘密换回来。

    两档都要问：作者档那一支的判定只挡 `visibility`（`#StoryStateStore.record_scope` 里
    `clean_viewer is None` 那一段），所以"作者能看到自己全部资料"这句不受影响（DEC-007）。
    """

    verdict = _record_scope_details(ctx, active, record_type, record_id)
    return None if verdict is None or verdict["allowed"] else _withheld_record(active, verdict)


def _chapter_verdict(
    ctx: AgentToolContext, active: Mapping[str, Any], chapter_id: str
) -> dict[str, Any] | None:
    """Use the shared record verdict for chapter-scoped read and workflow tools."""

    from .story_style_compiler import reader_disclosure_allows

    blocked = _record_verdict(ctx, active, "chapter", chapter_id)
    if blocked is None and not reader_disclosure_allows(ctx.store, active, "chapter", chapter_id):
        return {"record_type": "chapter", "record_id": chapter_id, "reason": "本章尚未向读者披露。"}
    return blocked


MATERIAL_VOICE_KEYS = frozenset(f"builtin:{field}" for field in VOICE_FIELDS)


def material_voice_allowed(
    store: StoryStateStore, active: Mapping[str, Any], context: Mapping[str, Any],
    entity_id: str, chapter_id: str | None,
) -> bool:
    """Apply the speaking-role boundary to explicit profile reads and replay alike."""
    from .story_style_compiler import chapter_voice_ids, reader_disclosure_allows, visible_voice_names

    if "_book_settings" in context or "book_selection" in context:
        return False
    if target := context.get("voice_target"):
        if target != entity_id:
            return False
    elif chapter_id and context.get("workflow", "") in {
        "", "continue_chapter", "rewrite_selection", "continuity_check",
    }:
        chapter = store.get_chapter(chapter_id)
        if not chapter or entity_id not in chapter_voice_ids(chapter):
            return False
        verdict = store.record_scope(
            record_type="chapter", record_id=chapter_id, viewer_entity_id=active.get("viewer_entity_id") or None,
            at_position_id=active.get("story_position_id") or None,
            reader_position_id=active.get("reader_position_id") or None,
        )
        if not verdict["allowed"] or not reader_disclosure_allows(store, active, "chapter", chapter_id):
            return False
    return entity_id in visible_voice_names(store, active, [entity_id])


def _record_scope_details(
    ctx: AgentToolContext, active: Mapping[str, Any], record_type: str, record_id: str
) -> dict[str, Any] | None:
    if not str(record_id or "").strip():
        # 没有身份就没有可判的对象：项目级运行不绑章，那一格是空串而不是某条记录，
        # 送去判定只会得到 `record_id is required` —— 让调用方按"这一层判不动"继续往下走
        return None
    return ctx.store.record_scope(
        record_type=record_type,
        record_id=record_id,
        viewer_entity_id=active["viewer_entity_id"] or None,
        at_position_id=active["story_position_id"] or None,
        reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
    )


def _project_direct_cognitive_record(
    row: Mapping[str, Any],
    *,
    active: Mapping[str, Any],
    verdict: Mapping[str, Any],
    record_type: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not active["filtered"] or record_type not in COGNITION_BEARING_RECORD_TYPES:
        return dict(row), None
    projected = project_cognitive_record(
        row,
        verdict,
        record_type=record_type,
        record_id=str(row.get("id") or ""),
        canonical_text=_canonical_record_text(record_type, row),
    )
    if projected is not None:
        return projected, None
    return None, {
        **_withheld_record(active, verdict),
        "reason": "该视角没有可发送的人物信念投影",
    }


def _scrub(row: Mapping[str, Any] | None, *, keep: tuple[str, ...]) -> dict[str, Any]:
    """挡下之后仍要能说出"是哪一条"：只留白名单里的身份字段，正文一律不带。"""

    return {key: value for key, value in (row or {}).items() if key in keep}


# 旧历史里能被重判的身份：只到"哪条记录"这一格，不猜正文里提到了谁
_HISTORY_RECORD_TYPES = {
    "entity",
    "fact",
    "relationship",
    "relationship_episode",
    "event",
    "thread",
    "thread_node",
    "chapter",
}


def _reference(kind: str, ident: str) -> tuple[str, str] | None:
    """把一格指认归一成 `(类型, 纯 id)`。

    实测里 RAG 的条目会同时给 `type="chapter"` 与 `id="chapter:chapter_xxx"`，
    而 `source_id` 还带 `#scene` 这类片段后缀：不归一就会去问一个不存在的记录，
    一次读工具因此整个报错（判据里那条 `scope reference points at a missing record`）。
    """

    clean_kind = str(kind or "").strip()
    clean_id = str(ident or "").strip()
    if not clean_kind or not clean_id or clean_kind not in _HISTORY_RECORD_TYPES:
        return None
    if clean_id.startswith(f"{clean_kind}:"):
        clean_id = clean_id[len(clean_kind) + 1 :]
    clean_id = clean_id.split("#", 1)[0].strip()
    return (clean_kind, clean_id) if clean_id else None


def _embedded_json(raw: Any) -> Any:
    """把"看着是 JSON 的字符串格"解开来：解不出对象/数组就回 None，调用方按原样留着。

    存储层有些列是**整份载荷装在一个字符串里**回来的（`preflight_json`、`payload_json`）。
    通用树过滤器只走 Mapping/list，不解开就看不见里面写着哪一章（片 9、片 22 各实测到一格）。
    """

    if not isinstance(raw, str) or raw.lstrip()[:1] not in ("{", "["):
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, (Mapping, list)) else None


def _records_inside(
    node: Any,
    note_index: Mapping[str, str] | None = None,
    bare_types: Mapping[str, str] | None = None,
) -> list[tuple[str, str]]:
    """从一份旧工具回包里抖出"它端过哪些记录"。

    不看它自己声明的档位：上一回合的回包可能早于这一层（根本没有 `scope` 信封），
    信它自报就等于让被审的那一方决定怎么审。

    `note_index`（笔记路径→章节 id）是给"按文件回来的那一类条目"补身份的：
    检索的笔记块只带 `path`，没有 `type/id`，通用过滤器原本认不出它读的是哪一章，
    于是同一份正文 `read_chapter` 挡住了、检索片段却照样端出去。

    `bare_types`（id→记录类型）是给"整行嵌在别人快照里"的那一类补身份的：
    审计报告的 `context.entities` / `.facts` 端的是存储层原始行，只有 `id` 没有 `type`。
    类型由存储层回答，不在这里按 id 前缀猜。
    """

    found: list[tuple[str, str]] = []
    if isinstance(node, Mapping):
        kind = str(node.get("type") or node.get("record_type") or "").strip()
        ident = str(node.get("id") or node.get("record_id") or "").strip()
        reference = _reference(kind, ident)
        if reference is None and not kind and bare_types:
            reference = _reference(bare_types.get(ident, ""), ident)
        if reference is not None:
            found.append(reference)
        source_id = str(node.get("source_id") or "")
        prefix, _, rest = source_id.partition(":")
        reference = _reference(prefix, rest)
        if reference is not None:
            found.append(reference)
        # 有些行不报自己的身份，只报"我这行活在哪一章里"（审计、发现、引用索引都是这形状）
        located = str(node.get("chapter_id") or "").strip()
        if located:
            found.append(("chapter", located))
        # 提案那一类把身份藏在 `payload` 里：键名自己说了它是哪一类记录（`fact_id`、`entity_id`…）
        # —— 这是键名直说，不是按 id 前缀猜
        for kind_name in _HISTORY_RECORD_TYPES - {"chapter"}:
            subject = str(node.get(f"{kind_name}_id") or "").strip()
            if subject:
                found.append((kind_name, subject))
        if note_index:
            for raw in (node.get("path"), node.get("note_path"), rest if prefix == "note" else None):
                chapter_id = note_index.get(str(raw or "").strip().replace("\\", "/"))
                if chapter_id:
                    found.append(("chapter", chapter_id))
        for key, value in node.items():
            if isinstance(value, (Mapping, list, tuple)):
                found.extend(_records_inside(value, note_index, bare_types))
            else:
                # 有些行的身份装在字符串列里（`setting_candidates.payload_json` 写着 `chapter_id`）：
                # 键名直说的这一层要能走进去，否则这一行在判定看来"没有身份"，就免检了
                embedded = _embedded_json(value)
                if embedded is not None:
                    found.extend(_records_inside(embedded, note_index, bare_types))
    elif isinstance(node, (list, tuple)):
        for item in node:
            found.extend(_records_inside(item, note_index, bare_types))
    return found


def _history_payloads_of(message: Mapping[str, Any]) -> list[Any]:
    """一条工具回包里可能带着结果的几个地方，全都当候选读一遍。

    实测形状（会话列里存的中立历史）：`content` 那段文本才是工具回包，而 `details` 是
    `{"kind": "ok"}` 这样的**状态信封**。只看 `details` 会一行都读不到，
    于是"挡下了"其实什么都没挡 —— 端到端那一趟就是这么抓到的。
    """

    payloads: list[Any] = []
    content = message.get("content")
    if isinstance(content, str):
        texts = [content]
    elif isinstance(content, list):
        texts = [str(block.get("text") or "") for block in content if isinstance(block, Mapping)]
    else:
        texts = []
    for text in texts:
        try:
            payloads.append(json.loads(text))
        except (TypeError, json.JSONDecodeError):
            continue
    details = message.get("details")
    if isinstance(details, Mapping):
        payloads.append(details)
    return payloads


def _message_records(
    message: Mapping[str, Any],
    *,
    note_index: Mapping[str, str] | None = None,
    bare_types: Mapping[str, str] | None = None,
) -> list[tuple[str, str]]:
    records: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for payload in _history_payloads_of(message):
        for record in _records_inside(payload, note_index=note_index, bare_types=bare_types):
            if record not in seen:
                seen.add(record)
                records.append(record)
    return records


def _identity_ids(node: Any) -> list[str]:
    found: list[str] = []
    if isinstance(node, Mapping):
        for key, value in node.items():
            if key in {"id", "record_id"} and isinstance(value, (str, int)):
                found.append(str(value))
            elif isinstance(value, (Mapping, list, tuple)):
                found.extend(_identity_ids(value))
            elif isinstance(value, str) and value.lstrip()[:1] in {"{", "["}:
                embedded = _embedded_json(value)
                if embedded is not None:
                    found.extend(_identity_ids(embedded))
    elif isinstance(node, (list, tuple)):
        for item in node:
            found.extend(_identity_ids(item))
    return found


def _assistant_for_policy(
    message: dict[str, Any], *, current_policy_fingerprint: str
) -> tuple[dict[str, Any], bool]:
    """Keep assistant prose only on the exact policy branch that produced it."""

    if str(message.get("storyide_policy_fingerprint") or "") == current_policy_fingerprint:
        return message, False
    content = message.get("content")
    changed = False
    if isinstance(content, str):
        if content.strip():
            message["content"] = "[历史回答因知识范围变化而省略]"
            changed = True
    elif isinstance(content, list):
        safe_blocks = [
            dict(block)
            for block in content
            if isinstance(block, Mapping) and str(block.get("type") or "") == "toolCall"
        ]
        had_prose = any(
            isinstance(block, Mapping)
            and str(block.get("type") or "") in {"text", "thinking"}
            and str(block.get("text") or block.get("thinking") or "").strip()
            for block in content
        )
        if had_prose:
            safe_blocks.insert(0, {"type": "text", "text": "[历史回答因知识范围变化而省略]"})
            changed = True
        if len(safe_blocks) != len(content) or changed:
            message["content"] = safe_blocks
            changed = True
    if changed:
        message.pop("storyide_policy_fingerprint", None)
    return message, changed


def _assistant_for_stale_sources(message: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Remove prose that was produced from a source revision that has changed."""

    content = message.get("content")
    changed = False
    if isinstance(content, str):
        if content.strip():
            message["content"] = "[历史回答依赖的资料版本已变化或无法核对，正文已省略]"
            changed = True
    elif isinstance(content, list):
        safe_blocks = [
            dict(block)
            for block in content
            if isinstance(block, Mapping) and str(block.get("type") or "") == "toolCall"
        ]
        had_prose = any(
            isinstance(block, Mapping)
            and str(block.get("type") or "") in {"text", "thinking"}
            and str(block.get("text") or block.get("thinking") or "").strip()
            for block in content
        )
        if had_prose:
            safe_blocks.insert(0, {"type": "text", "text": "[历史回答依赖的资料版本已变化或无法核对，正文已省略]"})
            changed = True
        if len(safe_blocks) != len(content) or changed:
            message["content"] = safe_blocks
            changed = True
    if changed:
        message.pop("storyide_policy_fingerprint", None)
        message.pop("storyide_source_dependency_call_ids", None)
    return message, changed


def _workflow_revision_reader(ctx: AgentToolContext | None, fingerprint: str):
    """Compare author-only results once per distinct read, fail closed on changes."""
    from .agent_tool_provenance import _source_hash
    from .story_creation_guidance import creative_workflow, guided_discussion

    cache: dict[tuple[str, str], str | None] = {}

    def current(provenance: Mapping[str, Any]) -> bool:
        tool = provenance.get("tool_name")
        if (ctx is None or tool not in ("creative_workflow", "read_chapter")
                or provenance.get("policy_fingerprint") != fingerprint
                or provenance.get("source_revision_kind") != "tool_result_sha256"
                or not guided_discussion(ctx.context_snapshot)):
            return False
        identity = provenance.get("source_identity")
        key = identity.get("workflow_read") if isinstance(identity, Mapping) else None
        if (not isinstance(key, Mapping) or key.get("session_id") != ctx.session_id
                or key.get("project_id") != ctx.project_id):
            return False
        args = (("read_chapter", str(key.get("chapter_id") or "")) if tool == "read_chapter"
                else (str(key.get("action")), str(key.get("workflow"))))
        if args not in cache:
            try:
                if tool == "read_chapter":
                    from .agent_tool_story_reads import scoped_chapter_read

                    scope = tool_scope(ctx, chapter_id=args[1])
                    live = scoped_chapter_read(ctx, args[1], scope)
                    cache[args] = None if live["withheld"] else _source_hash(live)
                else:
                    cache[args] = _source_hash(creative_workflow(ctx, *args))
            except Exception:
                cache[args] = None
        return bool(cache[args] and cache[args] == provenance.get("source_revision"))

    return current


_BOOK_HISTORY_TOOLS = frozenset({
    "read_blueprint", "stage_blueprint_proposal", "stage_style_profile", "compile_scene_style",
    "check_prose_style", "analyze_style_sample", "yx_blueprint_read", "yx_chapter_stage",
})


def _history_for_field_scope(
    history: list[dict[str, Any]], stale: set[str], store: StoryStateStore,
    policy: Mapping[str, Any], context: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Keep the provider call/result pairs but drop earlier unrestricted arguments and results."""
    restricted = "_book_settings" in context or "book_selection" in context or bool(context.get("voice_target"))

    def omit_call(block: Mapping[str, Any]) -> bool:
        name = block.get("name")
        if restricted and name in _BOOK_HISTORY_TOOLS:
            return True
        if name not in {"stage_material_change", "write_material_change", "yx_materials_stage", "yx_materials_write"}:
            return False
        # The candidate result carries only an ID. The proposed words are
        # embedded in the provider call, including on the compact wire.
        args = block.get("arguments")
        changes = args.get("changes") if isinstance(args, Mapping) else None
        profile = changes.get("profile") if isinstance(changes, Mapping) else None
        if not isinstance(profile, Mapping) or MATERIAL_VOICE_KEYS.isdisjoint(profile):
            return False
        if policy["purpose"] != "author_view":
            return True
        try:
            return not material_voice_allowed(
                store, policy, context, str(args.get("entity_id") or ""), policy.get("chapter_id"),
            )
        except StoryStateError:
            return True

    projected = []
    for item in history:
        if item.get("role") == "assistant" and isinstance(item.get("content"), list):
            content = []
            for block in item["content"]:
                if isinstance(block, Mapping) and block.get("type") == "toolCall" and omit_call(block):
                    stale.add(str(block.get("id") or ""))
                    block = {**block, "arguments": {}}
                content.append(block)
            item = {**item, "content": content}
        elif restricted and item.get("role") in ("toolResult", "tool"):
            provenance = provenance_from_message(item) or {}
            call_id = str(item.get("tool_call_id") or provenance.get("tool_call_id") or "")
            if (call_id in stale or item.get("tool_name") in _BOOK_HISTORY_TOOLS
                    or provenance.get("tool_name") in _BOOK_HISTORY_TOOLS):
                if call_id:
                    stale.add(call_id)
                item = _neutral_history_result(item, reason="请按本轮选定的范围重新读取。")
        projected.append(item)
    return projected


def _voice_history_unverifiable(
    item: Mapping[str, Any], provenance: Mapping[str, Any], fingerprint: str,
    store: StoryStateStore, policy: Mapping[str, Any], context: Mapping[str, Any],
) -> bool:
    name = provenance.get("tool_name") or item.get("tool_name")
    if name in {"get_material_detail", "yx_story_read"}:
        for payload in _history_payloads_of(item):
            profile = payload.get("profile") if isinstance(payload, Mapping) else None
            if not isinstance(profile, Mapping) or MATERIAL_VOICE_KEYS.isdisjoint(profile):
                continue
            if provenance.get("policy_fingerprint") != fingerprint:
                return True
            try:
                if not material_voice_allowed(
                    store, policy, context, str(payload.get("entity_id") or ""), policy.get("chapter_id"),
                ):
                    return True
            except StoryStateError:
                return True
        return False
    if name not in {
        "read_blueprint", "compile_scene_style", "yx_blueprint_read",
    }:
        return False
    identity = provenance.get("source_identity")
    if isinstance(identity, Mapping) and "voice_source" in identity:
        return provenance.get("policy_fingerprint") != fingerprint
    for payload in _history_payloads_of(item):
        if isinstance(payload, Mapping):
            content = payload.get("content")
            # Rendered dialogue directions carry names without attributable actor IDs.
            if payload.get("compiled_text") and (payload.get("chapter_id") or payload.get("voice_card_count")):
                return True
            if (payload.get("onstage_voice_cards") or payload.get("characters")
                    or isinstance(content, Mapping) and content.get("character_voice_cards")):
                return True
    return False


def scope_history_for_turn(
    store: StoryStateStore,
    history: list[dict[str, Any]],
    *,
    purpose_applied: str,
    viewer_entity_id: str | None,
    story_position_id: str | None,
    reader_position_id: str | None = None,
    scope: str | None = None,
    chapter_id: str | None = None,
    notes_root: str | None = None,
    workspace_root: str | None = None,
    context_version: int | None = None,
    work_scope: str | None = None,
    knowledge_mode: str | None = None,
    narration: str | None = None,
    task_policy_fingerprint: str | None = None,
    context: Mapping[str, Any] | None = None,
    workflow_context: AgentToolContext | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把上一回合读进来的资料按**本回合**的视角重判一遍（§6 K06：旧历史不许把秘密带回本轮）。

    有 POV 时只替换 `toolResult` 内容：角色序列与 `tool_call_id` 配对原样保留 —— provider 把
    "有结果没调用"或反过来的历史当坏请求拒收，一次净化不该把整回合变成发不出去。没有 POV 时，
    保留作者/Agent 对话文本并一并移除工具调用，避免丢失会话指代，也避免故事资料随工具历史流入。

    助手原文只在精确政策分支内复用；来源版本变化或无法核对时，同时移除依赖该来源的助手正文。
    这里不扫描正文关键词，也不碰作者主动输入的用户文字。
    """

    if isinstance(context, Mapping):
        if context_version is None and context.get("context_version") is not None:
            context_version = context.get("context_version")
        if work_scope is None:
            work_scope = context.get("work_scope")
        if knowledge_mode is None:
            knowledge_mode = context.get("resolved_knowledge_mode") or context.get("knowledge_mode")
        if narration is None:
            narration = context.get("narration")
        if task_policy_fingerprint is None:
            task_policy_fingerprint = context.get("policy_fingerprint")

    current_policy = policy_descriptor(
        purpose_applied=purpose_applied,
        viewer_entity_id=viewer_entity_id,
        story_position_id=story_position_id,
        reader_position_id=reader_position_id,
        scope=scope,
        chapter_id=chapter_id,
        context_version=context_version,
        work_scope=work_scope,
        knowledge_mode=knowledge_mode,
        narration=narration,
        task_policy_fingerprint=task_policy_fingerprint,
    )
    current_fingerprint = policy_fingerprint(current_policy)
    actions: list[dict[str, Any]] = []

    stale_source_call_ids: set[str] = set()
    history = _history_for_field_scope(history, stale_source_call_ids, store, current_policy, context or {})
    current_workflow = _workflow_revision_reader(
        workflow_context if purpose_applied == "author_view" and scope == "author"
        and workflow_context is not None and workflow_context.store is store else None,
        current_fingerprint,
    )
    for item in history:
        if str(item.get("role") or "") not in {"toolResult", "tool"}:
            continue
        provenance = provenance_from_message(item)
        if _voice_history_unverifiable(item, provenance or {}, current_fingerprint, store, current_policy, context or {}):
            call_id = str(item.get("tool_call_id") or (provenance or {}).get("tool_call_id") or "")
            if call_id:
                stale_source_call_ids.add(call_id)
            continue
        if not isinstance(provenance, Mapping):
            continue
        if not current_workflow(provenance) and not provenance_sources_current(
            store,
            provenance,
            notes_root=notes_root,
            workspace_root=workspace_root,
        ):
            call_id = str(item.get("tool_call_id") or provenance.get("tool_call_id") or "")
            if call_id:
                stale_source_call_ids.add(call_id)

    if purpose_applied == "pov_missing":
        # The missing-POV boundary is about project/story material, not about
        # forgetting what the author and Agent just said to each other. Keep the
        # readable dialogue text so follow-up instructions such as “按方案一来”
        # still have a referent; strip tool calls/results so a prior read cannot
        # smuggle story data into a turn whose reader is unknown.
        kept: list[dict[str, Any]] = []
        withheld = False
        for index, item in enumerate(history):
            message = dict(item)
            role = str(message.get("role") or "")
            if role == "user":
                kept.append(message)
                continue
            if role == "assistant":
                dependencies = message.get("storyide_source_dependency_call_ids")
                if isinstance(dependencies, list) and stale_source_call_ids.intersection(
                    str(item) for item in dependencies
                ):
                    message, changed = _assistant_for_stale_sources(message)
                else:
                    message, changed = _assistant_for_policy(
                        message, current_policy_fingerprint=current_fingerprint
                    )
                content = message.get("content")
                if isinstance(content, list):
                    text_blocks = [
                        dict(block)
                        for block in content
                        if isinstance(block, Mapping) and str(block.get("type") or "") == "text"
                    ]
                    if len(text_blocks) != len(content):
                        withheld = True
                    message["content"] = text_blocks
                if message.get("stop_reason") == "toolUse":
                    message["stop_reason"] = "stop"
                if message.pop("tool_calls", None) or message.pop("deferred", None):
                    withheld = True
                if changed:
                    withheld = True
                    actions.append({"kind": "history_prose_withheld", "index": index})
                if message.get("content"):
                    kept.append(message)
                continue
            if role != "assistant":
                withheld = True
                continue

        if withheld:
            actions.append({"kind": "history_withheld", "note": "POV 未设置，本轮保留同范围对话文本，移除历史工具调用与结果"})
        return kept, actions
    if purpose_applied != "pov_generation" or not viewer_entity_id:
        # Author tier still enforces DEC-007 (private/unrecognized visibility never
        # enters model input) and neutralizes stale source results and dependent prose.
        kept_author: list[dict[str, Any]] = []
        note_index: dict[str, str] | None = None
        for index, item in enumerate(history):
            message = dict(item)
            role = str(message.get("role") or "")
            if role == "assistant":
                dependencies = message.get("storyide_source_dependency_call_ids")
                if isinstance(dependencies, list) and stale_source_call_ids.intersection(
                    str(dep) for dep in dependencies
                ):
                    message, changed = _assistant_for_stale_sources(message)
                    if changed:
                        actions.append(
                            {
                                "kind": "history_prose_withheld",
                                "index": index,
                                "note": "上一回合的助手正文依赖已变化的来源版本，已替换为中立占位",
                            }
                        )
                kept_author.append(message)
                continue
            if role not in {"toolResult", "tool"}:
                kept_author.append(message)
                continue
            provenance = provenance_from_message(message)
            call_id = str(
                message.get("tool_call_id")
                or (provenance.get("tool_call_id") if isinstance(provenance, Mapping) else "")
                or ""
            )
            if call_id and call_id in stale_source_call_ids:
                kept_author.append(_neutral_history_result(message, reason="来源版本已变化"))
                actions.append({"kind": "history_withheld", "index": index, "reason": "历史来源版本已变化"})
                continue
            payloads = _history_payloads_of(message)
            identity_ids = [ident for payload in payloads for ident in _identity_ids(payload)]
            bare_types = store.record_types_for_ids(identity_ids) if identity_ids else {}
            if note_index is None:
                note_index = {
                    str(path).replace("\\", "/"): str(ch_id)
                    for path, ch_id in store.chapter_id_by_note_path().items()
                }
            records = _message_records(message, note_index=note_index, bare_types=bare_types)
            if isinstance(provenance, Mapping):
                identity = provenance.get("source_identity")
                if isinstance(identity, Mapping):
                    refs = identity.get("records")
                    if isinstance(refs, list):
                        records.extend(
                            (str(row.get("record_type") or ""), str(row.get("record_id") or ""))
                            for row in refs
                            if isinstance(row, Mapping)
                        )
            records = list(dict.fromkeys(records))
            if records:
                try:
                    verdicts = store.filter_records_for_scope(
                        _judgeable(store, records),
                        viewer_entity_id=None,
                    )
                except StoryStateError:
                    kept_author.append(_neutral_history_result(message))
                    actions.append({"kind": "history_withheld", "index": index, "reason": "历史来源无法重判"})
                    continue
                blocked = [
                    row
                    for row in verdicts["excluded"]
                    if "visibility" in str(row.get("reason") or "")
                ]
                if blocked:
                    reason = "；".join(
                        dict.fromkeys(str(row.get("reason") or "") for row in blocked if row.get("reason"))
                    ) or "visibility is private"
                    kept_author.append(_neutral_history_result(message, reason=reason))
                    actions.append(
                        {
                            "kind": "history_withheld",
                            "index": index,
                            "tool_name": str(message.get("tool_name") or ""),
                            "records": [f"{row['record_type']}:{row['record_id']}" for row in blocked],
                            "reason": reason,
                        }
                    )
                    continue
            kept_author.append(message)
        return kept_author, actions
    kept: list[dict[str, Any]] = []
    position = story_position_id or None
    reader_position = reader_position_id or position
    for index, item in enumerate(history):
        message = dict(item)
        role = str(message.get("role") or "")
        if role == "assistant":
            dependencies = message.get("storyide_source_dependency_call_ids")
            if isinstance(dependencies, list) and stale_source_call_ids.intersection(
                str(item) for item in dependencies
            ):
                message, changed = _assistant_for_stale_sources(message)
            else:
                message, changed = _assistant_for_policy(
                    message, current_policy_fingerprint=current_fingerprint
                )
            if changed:
                actions.append(
                    {
                        "kind": "history_prose_withheld",
                        "index": index,
                        "note": "上一回合的助手正文来自不同或未知知识范围，已替换为中立占位",
                    }
                )
            kept.append(message)
            continue
        if role not in {"toolResult", "tool"}:
            kept.append(message)
            continue
        payloads = _history_payloads_of(message)
        identity_ids = [ident for payload in payloads for ident in _identity_ids(payload)]
        bare_types = store.record_types_for_ids(identity_ids) if identity_ids else {}
        note_index = {
            str(path).replace("\\", "/"): str(chapter_id)
            for path, chapter_id in store.chapter_id_by_note_path().items()
        }
        records = _message_records(message, note_index=note_index, bare_types=bare_types)
        provenance = provenance_from_message(message)
        if isinstance(provenance, Mapping):
            identity = provenance.get("source_identity")
            if isinstance(identity, Mapping):
                refs = identity.get("records")
                if isinstance(refs, list):
                    records.extend(
                        (str(row.get("record_type") or ""), str(row.get("record_id") or ""))
                        for row in refs
                        if isinstance(row, Mapping)
                    )
            records = list(dict.fromkeys(records))

        source_class = str(provenance.get("classification") or "") if isinstance(provenance, Mapping) else "unclassified"
        source_policy_fingerprint = (
            str(provenance.get("policy_fingerprint") or "")
            if isinstance(provenance, Mapping)
            else ""
        )
        branch_matches = bool(source_policy_fingerprint) and source_policy_fingerprint == current_fingerprint

        if message.get("tool_call_id") in stale_source_call_ids or (
            isinstance(provenance, Mapping) and not provenance_sources_current(
                store, provenance, notes_root=notes_root, workspace_root=workspace_root,
            )
        ):
            kept.append(_neutral_history_result(message, reason="来源版本已变化"))
            actions.append({"kind": "history_withheld", "index": index, "reason": "历史来源版本已变化"})
            continue

        # Author rules, Skills and other project free-text sources are not
        # record-scoped. They remain author-only even if a stale or forged
        # result happens to carry the current branch fingerprint.
        if source_class == "project_free_text":
            kept.append(_neutral_history_result(message, reason="项目自由文本只允许在作者范围内复用"))
            actions.append({"kind": "history_withheld", "index": index, "reason": "项目自由文本不进入人物视角"})
            continue
        if not records and not branch_matches:
            # Missing/legacy provenance is not evidence that arbitrary prose
            # was safe. Unknown tool output is only reusable on its exact
            # server-created policy branch.
            placeholder = _neutral_history_result(message)
            kept.append(placeholder)
            actions.append({"kind": "history_withheld", "index": index, "reason": "来源无法按本轮知识范围重判"})
            continue
        if not records:
            kept.append(message)
            continue
        try:
            verdicts = store.filter_records_for_scope(
                _judgeable(store, records),
                viewer_entity_id=viewer_entity_id,
                at_position_id=position,
                reader_position_id=reader_position,
            )
        except StoryStateError:
            # 判不动就当没这格？不行：失败必须 fail closed，不能让旧正文继续进入模型。
            kept.append(_neutral_history_result(message))
            actions.append({"kind": "history_withheld", "index": index, "reason": "历史来源无法重判"})
            continue
        blocked = verdicts["excluded"]
        if not blocked:
            if purpose_applied == "pov_generation":
                allowed = {
                    (str(row.get("record_type") or ""), str(row.get("record_id") or "")): row
                    for row in verdicts["allowed"]
                }
                projected, changed = _project_history_message(store, message, allowed)
                if any(
                    row[0] in COGNITION_BEARING_RECORD_TYPES for row in records
                ) and not changed:
                    kept.append(_neutral_history_result(message))
                    actions.append({"kind": "history_withheld", "index": index, "reason": "人物认知没有可验证的信念投影"})
                    continue
                kept.append(projected)
                if changed:
                    actions.append(
                        {
                            "kind": "history_projected",
                            "index": index,
                            "note": "历史中的正典记录已替换为本回合视角的人物认知投影",
                        }
                    )
            else:
                kept.append(message)
            continue
        reason = "；".join(
            dict.fromkeys(str(row.get("reason") or "") for row in blocked if row.get("reason"))
        ) or "本回合的视角无权再看这一格"
        message = _neutral_history_result(message, reason=reason)
        kept.append(message)
        actions.append(
            {
                "kind": "history_withheld",
                "index": index,
                "tool_name": str(message.get("tool_name") or ""),
                "records": [f"{row['record_type']}:{row['record_id']}" for row in blocked],
                "reason": reason,
            }
        )
    return kept, actions


def _neutral_history_result(
    message: Mapping[str, Any], *, reason: str = "来源无法按本轮知识范围重判"
) -> dict[str, Any]:
    """Replace result prose while retaining the provider's tool call/result pair."""

    output = dict(message)
    placeholder = {"withheld_by_history_scope": {"reason": str(reason)}}
    serialized = json.dumps(placeholder, ensure_ascii=False)
    output["content"] = (
        serialized
        if isinstance(message.get("content"), str)
        else [{"type": "text", "text": serialized}]
    )
    output["details"] = {"kind": "withheld"}
    return output


def _project_history_tree(
    store: StoryStateStore,
    node: Any,
    allowed: Mapping[tuple[str, str], Mapping[str, Any]],
) -> tuple[Any, bool]:
    """Replace allowed cognition-bearing rows in structured tool history with belief projections."""

    changed = False
    if isinstance(node, Mapping):
        row = dict(node)
        record_type = str(row.get("type") or row.get("record_type") or "").strip()
        record_id = str(row.get("id") or row.get("record_id") or "").strip()
        if not record_type and record_id:
            record_type = str(store.record_types_for_ids([record_id]).get(record_id) or "")
        key = (record_type, record_id)
        if record_type in COGNITION_BEARING_RECORD_TYPES and key in allowed:
            projected = project_cognitive_record(
                row,
                allowed[key],
                record_type=record_type,
                record_id=record_id,
                canonical_text=_canonical_record_text(record_type, row),
            )
            if projected is not None:
                return projected, projected != row
            return {
                "id": record_id,
                "record_type": record_type,
                "epistemic": str(allowed[key].get("epistemic") or "unknown"),
                "withheld_by_history_scope": "人物认知没有可发送的信念投影",
            }, True
        for child_key, value in list(row.items()):
            projected, child_changed = _project_history_tree(store, value, allowed)
            if child_changed:
                row[child_key] = projected
                changed = True
        return row, changed
    if isinstance(node, list):
        output: list[Any] = []
        for value in node:
            projected, child_changed = _project_history_tree(store, value, allowed)
            output.append(projected)
            changed = changed or child_changed
        return output, changed
    return node, False


def _project_history_message(
    store: StoryStateStore,
    message: Mapping[str, Any],
    allowed: Mapping[tuple[str, str], Mapping[str, Any]],
) -> tuple[dict[str, Any], bool]:
    """Project JSON tool payloads while preserving provider message/content shape."""

    output = dict(message)
    changed = False
    content = output.get("content")
    blocks = content if isinstance(content, list) else None
    if blocks is None and isinstance(content, str):
        try:
            payload = json.loads(content)
        except (TypeError, json.JSONDecodeError):
            payload = None
        if payload is not None:
            projected, item_changed = _project_history_tree(store, payload, allowed)
            if item_changed:
                output["content"] = json.dumps(projected, ensure_ascii=False)
                changed = True
    elif blocks is not None:
        projected_blocks: list[Any] = []
        for block in blocks:
            if not isinstance(block, Mapping) or not isinstance(block.get("text"), str):
                projected_blocks.append(block)
                continue
            try:
                payload = json.loads(block["text"])
            except (TypeError, json.JSONDecodeError):
                projected_blocks.append(block)
                continue
            projected, item_changed = _project_history_tree(store, payload, allowed)
            if item_changed:
                projected_blocks.append({**dict(block), "text": json.dumps(projected, ensure_ascii=False)})
                changed = True
            else:
                projected_blocks.append(block)
        if changed:
            output["content"] = projected_blocks
    details = output.get("details")
    if isinstance(details, Mapping):
        projected, item_changed = _project_history_tree(store, details, allowed)
        if item_changed:
            output["details"] = projected
            changed = True
    return output, changed


def _history_text_of(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(block.get("text") or "") for block in content if isinstance(block, Mapping)
        )
    return ""


def resolve_turn_scope(store: StoryStateStore, snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Resolve the authoritative reader, story position, and reader position for a turn."""

    from .context_prep import resolve_reader

    scope = str(snapshot.get("scope") or "pov").strip().lower()
    if scope not in {"pov", "author", "project", "reader"}:
        scope = "pov"
    if scope == "reader":
        position = str(snapshot.get("story_position_id") or "").strip() or None
        reader_position = str(snapshot.get("reader_position_id") or "").strip() or position
        pos_row = store.get_position(reader_position) if reader_position else None
        valid_position = bool(pos_row is not None and pos_row.get("ordinal") is not None)
        return {
            "scope": "reader",
            "purpose_applied": "reader_blind",
            "filtered": True,
            "viewer_entity_id": "",
            "viewer_entity_source": "",
            "story_position_id": position or "",
            "reader_position_id": reader_position if valid_position else "",
            "missing_viewer": False,
            "missing_reader_position": not valid_position,
        }
    # A registered child's viewer was resolved at delegation. The chapter may
    # have changed since then, so neither refresh nor substitute its current POV.
    child = snapshot.get(CHILD_ARTIFACT_SCOPE_KEY)
    frozen_child = isinstance(child, Mapping) and bool(child.get("child_run_id"))
    bound_id = str(snapshot.get("chapter_id") or "").strip()
    chapter = store.get_chapter(bound_id) if bound_id and not frozen_child else None
    viewer_id = str(snapshot.get("viewer_entity_id") or "").strip() or None
    viewer_source = str(snapshot.get("viewer_entity_source") or "")
    if viewer_source == "chapter_pov" and not frozen_child:
        viewer_id = None
    purpose_applied, viewer, source = resolve_reader(
        store,
        chapter=chapter,
        scope=scope,
        viewer_entity_id=viewer_id,
    )
    if frozen_child and viewer and viewer_source:
        source = viewer_source
    position = str(snapshot.get("story_position_id") or "").strip() or None
    reader_position = str(snapshot.get("reader_position_id") or "").strip() or position
    return {
        "scope": scope,
        "purpose_applied": purpose_applied,
        "filtered": purpose_applied == "pov_generation",
        "viewer_entity_id": viewer or "",
        "viewer_entity_source": source,
        "story_position_id": position or "",
        "reader_position_id": reader_position or "",
        "missing_viewer": purpose_applied == "pov_missing",
    }


def tool_scope(
    ctx: AgentToolContext,
    *,
    chapter_id: str | None = None,
    allow_missing_pov: bool = False,
) -> dict[str, Any]:
    """Resolve the current tool scope and fail closed when the POV is unknown."""

    # A tool's target can supply a default POV only for an unbound turn.
    # Reading a different chapter must preserve the original viewer.
    active = resolve_turn_scope(
        ctx.store,
        {**ctx.context_snapshot, "chapter_id": ctx.context_snapshot.get("chapter_id") or chapter_id},
    )
    if active.get("missing_viewer") and not allow_missing_pov:
        raise StoryStateError(
            "pov_viewer_required: this task has no POV character; set the chapter POV or explicitly choose author scope"
        )
    return active
