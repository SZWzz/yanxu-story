"""Shared scope-aware projections and result filtering for Agent tool adapters."""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping

from .agent_tool_contracts import AgentToolContext
from .agent_tool_files import note_chapter_index as _note_chapter_index
from .agent_tool_scope import (
    _canonical_record_text,
    _embedded_json,
    _judgeable,
    _record_verdict,
    _records_inside,
    _scope_window,
    _unique_withheld,
    _withheld_record,
    tool_scope as _tool_scope,
)
from .scope_projection import (
    HIDDEN_BUDGET_SCALAR_KEYS,
    SCOPE_ROW_IDENTITY_KEYS,
    project_cognitive_record,
    trim_scope_rows,
)
from .story_review import ReviewService
from .story_state import COGNITION_BEARING_RECORD_TYPES


def _scope_partition(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    rows: list[tuple[str, str, Any]],
) -> tuple[list[Any], list[dict[str, Any]]]:
    """一次批量判定把候选切成两堆：`[(类型, id, 负载)]` → (可给, 挡下)。

    两档都要问：`filtered` 说的是"这一趟按视角裁"，不是"可以完全不问判定" ——
    `private` 那一类记录连作者档也不进模型（DEC-007），而作者档那一支的判定只会挡这一道门。
    """

    # 空串、别的项目的 id、已被删掉的引用都不是"本项目的可判记录"：直接送进判定会换来
    # 一句 `record_id is required`，一次清单调用整个炸掉（2026-09-27 实测到不绑章的 setting run 就是这样）
    universe = _judgeable(
        ctx.store, [(record_type, record_id) for record_type, record_id, _payload in rows]
    )
    if not universe:
        return [payload for _type, _id, payload in rows], []
    verdicts = ctx.store.filter_records_for_scope(
        universe,
        viewer_entity_id=active["viewer_entity_id"] or None,
        at_position_id=active["story_position_id"] or None,
        reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
    )
    blocked = {
        (str(item["record_type"]), str(item["record_id"])): item
        for item in verdicts["excluded"]
    }
    allowed_verdicts = {
        (str(item["record_type"]), str(item["record_id"])): item
        for item in verdicts["allowed"]
    }
    allowed: list[Any] = []
    withheld: list[dict[str, Any]] = []
    for record_type, record_id, payload in rows:
        verdict = blocked.get((record_type, record_id))
        if verdict is None:
            allow_verdict = allowed_verdicts.get((record_type, record_id))
            if active["filtered"] and record_type in {
                "fact", "relationship", "relationship_episode", "event", "thread", "thread_node"
            } and isinstance(payload, Mapping) and allow_verdict is not None:
                projected = project_cognitive_record(
                    payload,
                    allow_verdict,
                    record_type=record_type,
                    record_id=record_id,
                    canonical_text=_canonical_record_text(record_type, payload),
                )
                if projected is None:
                    withheld.append(
                        {
                            **_withheld_record(active, allow_verdict),
                            "reason": "该视角没有可发送的人物信念投影",
                        }
                    )
                else:
                    # Retain unjudged prose until the gateway boundary so it can
                    # remove it from model history and preserve the author-only audit.
                    if "notes" in payload:
                        projected["notes"] = payload["notes"]
                    allowed.append(projected)
            else:
                allowed.append(payload)
        else:
            withheld.append(_withheld_record(active, verdict))
    if active["filtered"] and allowed:
        # DEC-003（2026-09-27）：**允许给出的那一行不因为自己可见就豁免它的引用。**
        # 名单面过去只裁"哪一行可给"，行里的 `participant_entity_ids` / `entity_ids` 这类
        # 指向别处的 id 原样跟着走 —— 清单表那把尺子（列表元素 + 字典的键）量到过。
        # 现在可给的那些行再过一遍同一份树过滤器，被挡的引用整格抹掉并留痕。
        trimmed, inner = _scope_filter_tree(ctx, active, allowed, judge_rows=False)
        return trimmed, _unique_withheld([*withheld, *inner])
    return allowed, withheld

# 单条直查不得充当“记录是否存在”的探针。POV 下若记录被范围挡住或确实不存在，模型侧使用同一回包；
# 精确 withheld 身份仍走上面的作者审计出口。
_DIRECT_SCOPE_LOOKUP_NOT_FOUND = {
    "read_chapter": "chapter not found",
    "read_blueprint": "chapter not found",
    "analyze_chapter_semantics": "chapter not found",
    "compile_scene_style": "chapter not found",
    "check_prose_style": "chapter not found",
    "analyze_style_sample": "chapter not found",
    "get_story_entity": "entity not found",
    "get_entity_resources": "entity not found",
    "get_material_schema": "entity not found",
    "get_material_detail": "entity not found",
    "get_story_fact": "fact not found",
    "get_story_relationship": "relationship not found",
    "get_story_thread": "thread not found",
    "find_story_semantic_references": "entity not found",
    "get_story_narrative_run": "invalid_payload: narrative run not found",
}
_DIRECT_SCOPE_LOOKUP_UNAVAILABLE = {
    "available": False,
    "message": "requested material unavailable",
}
# 打包层 `#_omitted` 写上去的身份五格：稳定 id、名字/标题、文件路径、段内位置、内容指纹。
# 身份五格的定义已经下沉到 `#backend/scope_projection.py#SCOPE_ROW_IDENTITY_KEYS`（打包层算投影指纹时用同一份）；
# 这个名字留在原地是因为档案记录按 `backend/agent_tools.py#_SCOPE_ROW_IDENTITY_KEYS` 引用过它。
_SCOPE_ROW_IDENTITY_KEYS = SCOPE_ROW_IDENTITY_KEYS


def _row_is_blocked(row: Mapping[str, Any], blocked_ids: set[str]) -> bool:
    """这一行**自己**就是那条被挡记录吗 —— 只看行自己的身份键。"""

    return bool({str(row.get("id") or ""), str(row.get("record_id") or "")} & blocked_ids)


def _drop_blocked_rows(node: Any, blocked_ids: set[str]) -> Any:
    """把被挡记录**自己那份负载**从模型那一份里摘掉：单格换成 null，列表里整条删掉。

    DEC-003② 那句列的是"名字、标题、路径、稳定 id"，而 `#_read_chapter` 挡下时端出的整行元数据
    （含章标题）与单条 getter 那份 `#_scrub` 行（含稳定 id）都住在 `withheld` **之外**，
    换成聚合碰不到它们。

    这里只认行自己的 `id` / `record_id`：`pov_entity_id` 那一类**引用**是①在处理器里裁的
    （`#_filter_record_id_refs` 抹引用不抹行），在这一层再核一遍会把"允许给出的那一行"整个误删。
    两片各管一形，不互相代劳。
    """

    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if isinstance(value, Mapping):
                out[key] = None if _row_is_blocked(value, blocked_ids) else _drop_blocked_rows(value, blocked_ids)
            elif isinstance(value, list):
                out[key] = _drop_blocked_rows(value, blocked_ids)
            else:
                out[key] = value
        return out
    if isinstance(node, list):
        return [
            _drop_blocked_rows(item, blocked_ids)
            for item in node
            if not (isinstance(item, Mapping) and _row_is_blocked(item, blocked_ids))
        ]
    return node


def scope_lookup_unavailable_for_model(
    ctx: AgentToolContext,
    tool_name: str,
    *,
    result: Any = None,
    error: BaseException | None = None,
) -> dict[str, Any] | None:
    """把 POV 单条直查的“被挡”与“不存在”投影成同一外部状态。

    只处理确实带范围判定的单条 getter。混合结果（例如语义引用中仍有可见引用）继续保留可见部分；
    被挡身份由 `withheld_for_model` 先交给作者侧审计，再用这个投影抹去模型侧的存在性差别。
    """

    # A visible blueprint may have a withheld predecessor. Keep the current
    # blueprint in that case and leave the withheld identity to the audit.
    if tool_name == "read_blueprint" and isinstance(result, Mapping) and "target" in result:
        return None
    missing_message = _DIRECT_SCOPE_LOOKUP_NOT_FOUND.get(tool_name)
    if missing_message is None or not _tool_scope(ctx).get("filtered"):
        return None
    if error is not None:
        return dict(_DIRECT_SCOPE_LOOKUP_UNAVAILABLE) if str(error) == missing_message else None
    if not isinstance(result, Mapping):
        return None
    withheld = result.get("withheld")
    if not isinstance(withheld, list) or not withheld:
        return None
    if tool_name == "find_story_semantic_references" and result.get("references"):
        return None
    if tool_name == "get_entity_resources" and "entity_id" in result:
        return None
    if tool_name in {"compile_scene_style", "check_prose_style", "analyze_style_sample"} and (
        "compiled_text" in result or "metrics" in result
    ):
        return None
    return dict(_DIRECT_SCOPE_LOOKUP_UNAVAILABLE)


def _exclude_unjudged_notes(node: Any) -> tuple[Any, list[dict[str, Any]]]:
    """Remove free-text `notes` from a POV model projection while retaining an author audit index.

    DEC-005 makes free-text fields independent of their parent record's verdict: a visible
    relationship does not prove that its notes are visible. Preserve the structured row and
    replace only unjudged note text with an empty value. The exact path, record identity and
    length stay on the author-only audit side.
    """

    audit_rows: list[dict[str, Any]] = []
    collection_types = {
        "relationships": "relationship",
        "facts": "fact",
        "entities": "entity",
        "threads": "thread",
        "events": "event",
        "thread_nodes": "thread_node",
        "chapters": "chapter",
    }

    def visit(value: Any, path: str, parent_type: str = "") -> Any:
        if isinstance(value, Mapping):
            own_type = str(value.get("record_type") or value.get("type") or parent_type or "")
            own_id = str(value.get("id") or value.get("record_id") or "")
            projected: dict[str, Any] = {}
            for key, child in value.items():
                child_path = f"{path}.{key}"
                if key == "notes" and child:
                    encoded = child if isinstance(child, str) else json.dumps(child, ensure_ascii=False, default=str)
                    audit_rows.append(
                        {
                            "path": child_path,
                            "record_id": own_id,
                            "record_type": own_type,
                            "characters": len(encoded),
                        }
                    )
                    projected[key] = "" if isinstance(child, str) else [] if isinstance(child, list) else {}
                    continue
                child_type = collection_types.get(str(key), own_type)
                projected[key] = visit(child, child_path, child_type)
            return projected
        if isinstance(value, list):
            return [visit(child, f"{path}[{index}]", parent_type) for index, child in enumerate(value)]
        if isinstance(value, tuple):
            return tuple(visit(child, f"{path}[{index}]", parent_type) for index, child in enumerate(value))
        return value

    return visit(node, "$"), audit_rows


def withheld_for_model(
    result: Any,
) -> tuple[Any, dict[str, list[dict[str, Any]]] | None]:
    """DEC-003（2026-09-27）：把 `withheld` 的逐条身份从"模型那一份"里摘出来，身份另交一份给作者侧。

    为什么要有一个边界函数：处理器返回的 dict 会被网关整份 `json.dumps` 成一段文本喂给模型
    （`backend/agent_runtime/tools.py#_model_text`）。"模型侧不逐条点名"若写在 50 个处理器里，
    就是第二份实现，而且下一个新增的工具一定会漏 —— 所以只在出口改一次。

    摘的是身份，不是"被挡过"这件事：§4.3 那句"未知不等于已知不存在"要求模型仍然读得到挡了
    几条、哪一类、为什么挡，否则一个空 `withheld` 会被读成"书里没有这一条"（`_unique_withheld`
    那条数过 10 条虚报 4 条的真数，也是同一句要求）。

    带身份的那一份只往返回值外面交，交在网关结果的**顶层键**上（`SCOPE_AUDIT_KEY`）：
    core 的 `#_result_message` 与续跑侧的 `#runner` 都只把 content/details/usage 抄进消息，
    消息才会进历史、才会被下一轮重放给模型，所以这三键之外的那一份进不了模型，
    只进 `tool_execution_end` 事件 —— 那正是"作者侧独立审计"读的地方。

    今天交出去的有两族：`withheld` 那些行（③），以及打包清单里 `omitted_code == "scope"` 的那些行
    （② 的打包面那一半 —— 模型面只保留去重后的类型/理由摘要；完整来源身份和精确数量只留作者审计）。
    """

    if not isinstance(result, Mapping):
        return result, None
    safe = dict(result)
    audit: dict[str, list[dict[str, Any]]] = {}

    rows = result.get("withheld")
    if isinstance(rows, list) and rows:
        safe["withheld"] = _withheld_aggregate(rows)
        audit["withheld"] = rows
        blocked_ids = {str(row.get("record_id") or "") for row in rows} - {""}
        if blocked_ids:
            # ②：被挡记录**自己那份负载**（章标题、scrub 行的稳定 id）住在 withheld 之外，聚合盖不到它。
            safe = _drop_blocked_rows(safe, blocked_ids)

    scope = result.get("scope")
    prose_rows: list[dict[str, Any]] = []
    if isinstance(scope, Mapping) and bool(scope.get("filtered")):
        safe, prose_rows = _exclude_unjudged_notes(safe)
        if prose_rows:
            audit["unjudged_prose"] = prose_rows
            safe["excluded"] = {"trimmed_by_scope": True}

    manifest = result.get("manifest")
    if isinstance(manifest, list):
        trimmed, scope_rows = _trim_scope_manifest_rows(manifest)
        if scope_rows:
            safe["manifest"] = trimmed
            audit["omitted_scope"] = scope_rows
            # 同一个被挡的 `source_id` 往往还被这份回包用别的方式端了一遍（实测：`sources` 里那一行
            # 只把 `excerpt` 留空，名字与稳定 id 原样带着）。认"哪些算被挡"仍然只问打包层自己的标记，
            # 不在边界重跑判定。
            blocked_refs = {str(row.get("source_id") or "") for row in scope_rows} - {""}
            if blocked_refs:
                safe = _strip_source_identities(safe, blocked_refs)

    # DEC-004（`#DEV-20260927-033` 的澄清）：处理器们报的那些**真实条数**
    # （`project_skill_entries` / `project_text_files` / `project_text_chunks` / `project_text_blocks` /
    # `rule_documents` / `working_memory` …）不能进模型那一份 —— 数目本身就是隐藏材料的量，
    # 多裁一份就多一个数。模型只知"这一趟按视角裁过"，作者审计保留真数。
    excluded = result.get("excluded")
    if isinstance(excluded, Mapping) and excluded:
        audit["excluded"] = dict(excluded)
        if any(int(value or 0) for value in excluded.values() if isinstance(value, int)):
            safe["excluded"] = {"trimmed_by_scope": True}
        elif not prose_rows:
            safe.pop("excluded", None)

    # DEC-004 同一句的另一半：打包层那两个标量也等于把隐藏数量说给模型听。
    # 模型侧换成的不是"少了几条"而是一个**不随隐藏材料增减变化**的布尔；作者侧那份 payload 一字不动。
    budget = result.get("budget")
    if isinstance(budget, Mapping) and any(key in budget for key in HIDDEN_BUDGET_SCALAR_KEYS):
        audit["budget_hidden"] = {key: budget[key] for key in HIDDEN_BUDGET_SCALAR_KEYS if key in budget}
        visible_budget = {key: value for key, value in budget.items() if key not in HIDDEN_BUDGET_SCALAR_KEYS}
        scope = result.get("scope")
        visible_budget["scope_limited"] = (
            bool(scope.get("filtered")) if isinstance(scope, Mapping) else True
        )
        safe["budget"] = visible_budget

    if not audit:
        return result, None
    return safe, audit


def _withheld_aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """逐条点名 → 「有东西按你的视角被挡、挡的是哪一类、为什么」：身份与**精确条数**都不留。

    DEC-003③/§4.3 要的是"空结果不许被读成『书里没有』"—— 这句由 `scope_limited` 说；
    DEC-004 要的是"不许把随隐藏材料增减的精确条数留在模型面"—— 所以这里**不报 `count`**
    （两句原来互相矛盾，按 `DEC-011` 裁成这一读法）。精确计数与身份都只在 `scope_audit` 那一侧，
    由 `tests/test_agent_tool_scope.py` 里紧跟着的那条断言看着，不许回流到模型面。
    分组仍按 `(类型, 理由, 认知状态, 是否覆盖缺口)`：同型的多条被挡材料折叠成一项，
    模型读到的是"哪一类、为什么"，不是"几条"。
    """

    grouped: dict[tuple[str, str, str, bool], int] = {}
    for row in rows:
        key = (
            str(row.get("record_type") or ""),
            str(row.get("reason") or ""),
            str(row.get("epistemic") or ""),
            bool(row.get("coverage_gap")),
        )
        grouped[key] = grouped.get(key, 0) + 1
    return {
        "scope_limited": True,
        "kinds": [
            {"record_type": t, "reason": r, "epistemic": e, "coverage_gap": g}
            for (t, r, e, g) in sorted(grouped)
        ],
    }


def _trim_scope_manifest_rows(rows: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    """打包清单里"被范围挡下"的那些行：理由与类型留着，身份那几格摘掉（DEC-003② 打包面）。

    认行**只按打包层自己那个 `omitted_code == "scope"` 标记**，不在这里重跑一遍判定 ——
    范围口径只有一处 owner（`StoryStateStore.record_scope`），在这儿再判一次就是第二份实现。
    摘的五格是 `#_omitted` 自己写上去的：`source_id`（`entity:ent_…` 这种"类型:稳定 id"）、
    `label`（人物记录就是人名、章节记录就是章标题）、`path`、`locator`、`content_fingerprint`。
    """

    return trim_scope_rows(rows)


def _strip_source_identities(node: Any, blocked_refs: set[str]) -> Any:
    """凡是**自己写着**某个已标记被挡的 `source_id` 的行，把身份那几格摘掉（其余键原样）。

    与 `#_drop_blocked_rows` 同一条口径：只认行自己的身份键（那里是 `id`/`record_id`，这里是
    `source_id`），不去猜别处的引用；引用那一半在处理器里已经裁过（`#_filter_record_id_refs`）。
    整行留着而不是删掉，是因为这一份清单说的是"这一趟有哪些格子" —— 删了就把缺口也一起抹了。

    **为什么按 `source_id` 等值匹配、不按 `path`/`label` 的值横扫**（实测出来的）：同一份被挡载体上
    还挂着作者亲手交进来的那一格（`selection:` 选段，`path` 与被挡那条 note 相同）。
    按值横扫会把那一格的身份也摘掉 —— 而它不是"别人家的身份"，是作者这一趟主动给的，
    挡它就等于悄悄改掉作者看得见的那份选段。
    """

    if isinstance(node, Mapping):
        row = {key: _strip_source_identities(value, blocked_refs) for key, value in node.items()}
        if str(row.get("source_id") or "") in blocked_refs:
            return {key: value for key, value in row.items() if key not in _SCOPE_ROW_IDENTITY_KEYS}
        return row
    if isinstance(node, list):
        return [_strip_source_identities(item, blocked_refs) for item in node]
    return node


def _bare_record_types(ctx: AgentToolContext, rows: list[Any]) -> dict[str, str] | None:
    """这一批行里那些**只有 `id`、没有 `type`** 的，去存储层问一次它是哪一类记录。

    问而不是猜：id 前缀是实现细节，写进判定就会跟着实现漂。
    只在真遇到这种形状时才查（图、章节列表那些行自己写着类型，不需要这一趟）。
    嵌套在更深层的列表由 `_scope_filter_tree` 自己 recursed 下来，各拿各的索引。
    """

    bare = {
        str(row.get("id") or row.get("record_id") or "").strip()
        for row in rows
        if isinstance(row, Mapping)
        and not str(row.get("type") or row.get("record_type") or "").strip()
    } - {""}
    return ctx.store.record_types_for_ids(sorted(bare)) if bare else None


def _scope_filter_list(
    ctx: AgentToolContext, active: Mapping[str, Any], rows: list[Any]
) -> tuple[list[Any], list[dict[str, Any]]]:
    """一份任意形状的列表，按"这一格端了哪条记录"逐格过范围判定。

    RAG 那类回包的条目形状不止一种（笔记块、结构化记录、图结果），逐格取身份比
    按 key 猜形状可靠：以后多一种条目也不需要有人记得回来改这里。

    与 `_scope_partition` 同一句口径：作者档也要问，只是那一支的判定只挡 `visibility`（DEC-007）。
    """

    note_index = (
        _note_chapter_index(ctx.store)
        # 只有真的带着"文件形状"的条目才值得去查一次章节表（图与实体列表不需要）
        if any(
            isinstance(row, Mapping)
            and ("path" in row or "note_path" in row or str(row.get("id") or "").startswith("note:"))
            for row in rows
        )
        else None
    )
    bare_types = _bare_record_types(ctx, rows)
    per_row = [_records_inside(row, note_index, bare_types) for row in rows]
    universe = _judgeable(
        ctx.store, list(dict.fromkeys(record for records in per_row for record in records))
    )
    if not universe:
        return rows, []
    verdicts = ctx.store.filter_records_for_scope(
        universe,
        viewer_entity_id=active["viewer_entity_id"] or None,
        at_position_id=active["story_position_id"] or None,
        reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
    )
    blocked = {
        (str(row["record_type"]), str(row["record_id"])): row for row in verdicts["excluded"]
    }
    allowed = {
        (str(row["record_type"]), str(row["record_id"])): row for row in verdicts["allowed"]
    }
    kept: list[Any] = []
    withheld: list[dict[str, Any]] = []
    for row, records in zip(rows, per_row):
        hits = [blocked[key] for key in records if key in blocked]
        if not hits:
            if (
                active["filtered"]
                and isinstance(row, Mapping)
                and str(row.get("type") or row.get("record_type") or "")
                in COGNITION_BEARING_RECORD_TYPES
            ):
                record_type = str(row.get("type") or row.get("record_type") or "")
                record_id = str(row.get("id") or row.get("record_id") or "")
                verdict = allowed.get((record_type, record_id))
                if verdict is not None:
                    projected = project_cognitive_record(
                        row,
                        verdict,
                        record_type=record_type,
                        record_id=record_id,
                        canonical_text=_canonical_record_text(record_type, row),
                    )
                    if projected is None:
                        withheld.append(
                            {
                                **_withheld_record(active, verdict),
                                "reason": "该视角没有可发送的人物信念投影",
                            }
                        )
                    else:
                        # Keep free-text notes only until the model boundary. The gateway
                        # removes them from the provider payload and records the author-only
                        # path/length audit; dropping them here would erase that evidence.
                        if "notes" in row:
                            projected["notes"] = row["notes"]
                        kept.append(projected)
                else:
                    kept.append(row)
            else:
                kept.append(row)
            continue
        for verdict in hits:
            withheld.append(_withheld_record(active, verdict))
    return kept, _unique_withheld(withheld)


# 写着**一串笔记路径**的格子：交付物把整份章节文件名清单留在自己行里
# （`preflight.chapter_order`、`manifest.chapter_order`，以及差分行的 `chapter_order_json` 列）。
# 路径说的是"书里有这么一章" —— 树过滤器只裁"列表里的行"，一串字符串它原样留着，
# 2026-09-27 由清单表新加的"被挡记录的路径整条回来"那把尺子量到。
_NOTE_PATH_LIST_KEYS = frozenset({"chapter_order"})


def _filter_note_path_list(
    ctx: AgentToolContext, active: Mapping[str, Any], items: list[Any]
) -> tuple[list[Any], list[dict[str, Any]]]:
    """一串笔记路径也过同一道闸：被挡那一章的那一条整条抹掉，只留 `withheld` 的身份与理由。"""

    if not items or not all(isinstance(item, str) for item in items):
        return items, []
    index = _note_chapter_index(ctx.store)
    kept: list[Any] = []
    withheld: list[dict[str, Any]] = []
    for item in items:
        chapter_id = index.get(item.strip().replace("\\", "/"))
        blocked = None if chapter_id is None else _record_verdict(ctx, active, "chapter", str(chapter_id))
        if blocked is None:
            kept.append(item)
        else:
            withheld.append(blocked)
    return kept, _unique_withheld(withheld)


# DEC-003（2026-09-27，`docs/DEVELOPMENT.md#DEV-20260927-026`）把下面这一层从"按几个键名裁"
# 改成**通用**：回包里任何一段字符串，只要它确实是本项目一条可判记录的 id —— 无论是**一格列表**
# （`participant_entity_ids`、`included_chapter_ids`、`manifest.chapters`）还是**字典的键**
# （`manifest.revisions` = `{章id: 修订号id}`）—— 被挡就整格不给，不留"键名没在表里所以不裁"的免检。
# 片 24 / 片 27 那两份键名白名单（`_RECORD_ID_LIST_KEYS` / `_RECORD_ID_MAP_KEYS`）就此作废。
# 值本身是一个 id 的那种格（`chapter_id`、`entity_id`…）不在这里处理：那由 `_records_inside`
# 那一处按整行判，同一条判据不留两处 owner。一串**笔记路径**也不同路：路径不是 id，
# 它靠 `chapter_id_by_note_path` 换身份（`_NOTE_PATH_LIST_KEYS`）。


def _looks_like_record_id(value: str) -> bool:
    """这一串**有没有必要去问存储层**——它不是判定，只是问之前的粗筛。

    类型仍然只由 `StoryStateStore.record_types_for_ids` 回答：前缀与长度都是实现细节，
    这里用它们只为省掉"把整段中文标题也塞进 SQL 的 IN 列表"。
    """

    text = value.strip()
    return len(text) >= 8 and "_" in text and " " not in text


def _record_id_types(
    ctx: AgentToolContext, candidates: Iterable[str], cache: dict[str, str]
) -> dict[str, str]:
    """这些字符串里哪些是本项目的可判记录、是哪一类（一份缓存走完整棵树，不逐格问库）。"""

    missing = [item for item in {str(value).strip() for value in candidates} if item and item not in cache]
    if missing:
        found = ctx.store.record_types_for_ids(missing)
        for item in missing:
            cache[item] = str(found.get(item) or "")
    return cache


def _filter_record_id_refs(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    key: Any,
    value: Any,
    cache: dict[str, str],
) -> tuple[bool, Any, list[dict[str, Any]]]:
    """这一格（键或列表）里躺着记录 id 吗？被挡的那些整格抹掉，并回留痕。

    返回 `(接管了吗, 新值, 留痕)`：不接管就交回原格让递归继续处理。
    """

    if isinstance(value, Mapping):
        candidates = [str(item) for item in value if _looks_like_record_id(str(item))]
        if not candidates:
            return False, value, []
        types = _record_id_types(ctx, candidates, cache)
        kept: dict[Any, Any] = {}
        withheld: list[dict[str, Any]] = []
        for item_key, item_value in value.items():
            text = str(item_key).strip()
            record_type = str(types.get(text) or "")
            blocked = None if not record_type else _record_verdict(ctx, active, record_type, text)
            if blocked is None:
                kept[item_key] = item_value  # 问不到类型（复合键、别的项目的 id）= 判不动，原样留着
            else:
                withheld.append(blocked)
        return withheld, kept, _unique_withheld(withheld)
    if isinstance(value, (list, tuple)) and value and all(isinstance(item, str) for item in value):
        candidates = [item for item in value if _looks_like_record_id(item)]
        if not candidates:
            return False, value, []
        types = _record_id_types(ctx, candidates, cache)
        kept_items: list[Any] = []
        withheld: list[dict[str, Any]] = []
        for item in value:
            text = item.strip()
            record_type = str(types.get(text) or "")
            blocked = None if not record_type else _record_verdict(ctx, active, record_type, text)
            if blocked is None:
                kept_items.append(item)  # 判不动的原样留着：复合 id 与别的项目的 id 不是"被挡"
            else:
                withheld.append(blocked)
        return withheld, kept_items, _unique_withheld(withheld)
    return False, value, []


def _scope_filter_tree(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    node: Any,
    cache: dict[str, str] | None = None,
    *,
    judge_rows: bool = True,
) -> tuple[Any, list[dict[str, Any]]]:
    """递归过滤：只裁"整格里带着被挡记录"的那几条，结构本身不动。

    `judge_rows=False` 只用于"这一批行**刚刚**按各自的身份判过一遍"的那一侧（`_scope_partition`）：
    那里再走一遍按行判会把行内引用的记录重新判一次（实测一次清单调用多判 5~10 条），
    而要裁的只是**引用形状**（列表元素与字典的键），不是整行。
    """

    ids = cache if cache is not None else {}

    if isinstance(node, list):
        rows_are_mappings = all(isinstance(item, Mapping) for item in node) if node else False
        kept_items, withheld = (
            _scope_filter_list(ctx, active, node) if rows_are_mappings and judge_rows else (list(node), [])
        )
        nested: list[Any] = []
        for item in kept_items:
            cleaned, inner = _scope_filter_tree(ctx, active, item, ids, judge_rows=judge_rows)
            nested.append(cleaned)
            withheld.extend(inner)
        return nested, _unique_withheld(withheld)
    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        inner_withheld: list[dict[str, Any]] = []
        # 先问"这一格的**键**是不是记录 id"——键不是值，逐格递归看不见它
        taken, kept_map, map_withheld = _filter_record_id_refs(ctx, active, node, node, ids)
        if taken:
            out.update(kept_map)
            inner_withheld.extend(map_withheld)
            node = {k: v for k, v in node.items() if k in kept_map}
        for key, value in node.items():
            if key in _NOTE_PATH_LIST_KEYS and isinstance(value, list):
                kept_paths, inner = _filter_note_path_list(ctx, active, value)
                out[key] = kept_paths
                inner_withheld.extend(inner)
                continue
            taken, kept_value, inner = _filter_record_id_refs(ctx, active, key, value, ids)
            if taken:
                inner_withheld.extend(inner)
                cleaned_value, nested_inner = _scope_filter_tree(
                    ctx, active, kept_value, ids, judge_rows=judge_rows
                )
                out[key] = cleaned_value
                inner_withheld.extend(nested_inner)
                continue
            cleaned, inner = _scope_filter_tree(ctx, active, value, ids, judge_rows=judge_rows)
            out[key] = cleaned
            inner_withheld.extend(inner)
        return out, _unique_withheld(inner_withheld)
    return node, []


_DIFF_RECORD_TYPES = {
    # 差分回包里的集合名 → 范围判定认识的记录类型（按"这一行就是某条记录"裁）。
    # 其余集合（audits / findings / jobs / card_sets / narrative_runs / setting_candidates …）
    # 不对应任何可判记录，但不因此免检：那一份份**行里写着**它活在哪一章（含装在字符串列里的
    # `payload_json`，2026-09-27 实测），由下面按内容判的那两遍裁。判不动的原样留着，
    # 这件事由 `tests/test_tool_scope_inventory.py` 那张表点名（OPEN-020），不装作已过。
    "entities": "entity",
    "facts": "fact",
    "relationships": "relationship",
    "relationship_episodes": "relationship_episode",
    "events": "event",
    "threads": "thread",
    "thread_nodes": "thread_node",
    "chapters": "chapter",
}

# 这两族不是"这一行就是某条记录"，而是"**关于**某条记录的注解"：行的 `id` 是注解自己的，
# 被注解的那条写在 `record_type` + `record_id` 里。2026-09-27 片 26 由清单表新加的事件量到：
# `diff.events` 那道闸把被挡事件整行裁了，`diff.cognitions.added[0].record_id` 却还指着它，
# 连注解正文（"他亲耳听过一次"）一起端出去 —— 上一本的映射按行 id 判，对这两族压根不成立。
_DIFF_ANNOTATION_COLLECTIONS = ("cognitions", "disclosures")


def _audit_chapter_map(ctx: AgentToolContext, audit_ids: list[Any]) -> dict[str, str]:
    """发现行只写着"属于哪次审计"：这一跳把它绑回那一章，才谈得上按同一道闸裁。

    审计被删掉的（引用悬空）给一个空串 —— 判不动的原样留着，不假装挡过了。
    """

    service = ReviewService(ctx.store, notes_root=ctx.notes_root)
    mapping: dict[str, str] = {}
    for audit_id in sorted({str(item or "").strip() for item in audit_ids} - {""}):
        audit = service.get_audit(audit_id)
        mapping[audit_id] = str((audit or {}).get("chapter_id") or "")
    return mapping


def _filter_embedded_json(
    ctx: AgentToolContext, active: Mapping[str, Any], node: Any
) -> tuple[Any, list[dict[str, Any]]]:
    """差分行里有些格是**别人回包的字符串**：交付物的 `preflight_json` 把整行章节记录写在里面。

    通用树过滤器只走 Mapping/list，字符串里的正文它看不见 —— 2026-09-26 实测到
    `diff_story_commit` 就是这样把未披露章的标题与 `note_path` 整行端出去的（DEV-20260926-032）。
    这一层把"看着是 JSON 的字符串"解开来按同一道闸过一遍，只有真挡下东西时才重新序列化，
    没挡下就不动那一格的字节。
    """

    if isinstance(node, str):
        if node.lstrip()[:1] not in ("{", "["):
            return node, []
        try:
            parsed = json.loads(node)
        except ValueError:
            return node, []
        if not isinstance(parsed, (Mapping, list)):
            return node, []
        inner_cleaned, _inner_withheld = _filter_embedded_json(ctx, active, parsed)
        filtered, withheld = _scope_filter_tree(ctx, active, inner_cleaned)
        all_withheld = _unique_withheld([*_inner_withheld, *withheld])
        if not all_withheld:
            return node, []
        return json.dumps(filtered, ensure_ascii=False, default=str, separators=(",", ":")), all_withheld
    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        found: list[dict[str, Any]] = []
        for key, value in node.items():
            if key.removesuffix("_json") in _NOTE_PATH_LIST_KEYS and isinstance(value, str):
                # 差分行里那一列 `chapter_order_json` 装的就是那串文件名：解开、裁、只在真挡下时重新序列化
                parsed_paths = _embedded_json(value)
                if isinstance(parsed_paths, list):
                    kept_paths, inner = _filter_note_path_list(ctx, active, parsed_paths)
                    if not inner:
                        out[key] = value  # 没挡下就不动那一格的字节
                        continue
                    out[key] = json.dumps(kept_paths, ensure_ascii=False, separators=(",", ":"))
                    found.extend(inner)
                    continue
            cleaned, inner = _filter_embedded_json(ctx, active, value)
            out[key] = cleaned
            found.extend(inner)
        return out, found
    if isinstance(node, list):
        items: list[Any] = []
        found_items: list[dict[str, Any]] = []
        for item in node:
            cleaned, inner = _filter_embedded_json(ctx, active, item)
            items.append(cleaned)
            found_items.extend(inner)
        return items, found_items
    return node, []


def _scope_filter_diff(
    ctx: AgentToolContext, active: Mapping[str, Any], diff: dict[str, Any]
) -> list[dict[str, Any]]:
    """历史差分读的就是那些记录本身：被挡的那条，改前与改后一起丢，只留身份与理由。"""

    withheld: list[dict[str, Any]] = []
    for collection, record_type in _DIFF_RECORD_TYPES.items():
        block = diff.get(collection)
        if not isinstance(block, dict):
            continue
        for key in ("added", "removed", "changed"):
            rows = block.get(key)
            if not isinstance(rows, list):
                continue
            kept, blocked = _scope_partition(
                ctx,
                active,
                [
                    (record_type, str(row.get("id") or ""), row)
                    for row in rows
                    if isinstance(row, Mapping)
                ],
            )
            block[key] = kept
            withheld.extend(blocked)
    for collection in _DIFF_ANNOTATION_COLLECTIONS:
        # 注解行跟着**被注解的那条记录**走：判定问的是 `record_type` + `record_id`，
        # 不是行自己的 id —— 那会判成"有一条认知/披露记录"，而它永远不在可判类型里。
        block = diff.get(collection)
        if not isinstance(block, dict):
            continue
        for key in ("added", "removed", "changed"):
            rows = block.get(key)
            if not isinstance(rows, list):
                continue
            kept, blocked = _scope_partition(
                ctx,
                active,
                [
                    (str(row.get("record_type") or ""), str(row.get("record_id") or ""), row)
                    for row in rows
                    if isinstance(row, Mapping)
                ],
            )
            block[key] = kept
            withheld.extend(blocked)
    findings_block = diff.get("findings")
    if isinstance(findings_block, dict):
        # 发现行既没有记录身份也没有 `chapter_id`，只写着"属于哪次审计"——
        # 2026-09-26 实测到它的 `message` 里带着未披露章的标题，而两把尺子都指不到那一格
        for key in ("added", "removed", "changed"):
            rows = findings_block.get(key)
            if not isinstance(rows, list):
                continue
            chapter_of = _audit_chapter_map(
                ctx, [row.get("audit_id") for row in rows if isinstance(row, Mapping)]
            )
            kept, blocked = _scope_partition(
                ctx,
                active,
                [
                    ("chapter", chapter_of.get(str(row.get("audit_id") or ""), ""), row)
                    for row in rows
                    if isinstance(row, Mapping)
                ],
            )
            findings_block[key] = kept
            withheld.extend(blocked)
    for block in diff.values():
        # 记录类型认不出的那些集合（`delivery_artifacts` / `audits` 等）不因此免检：
        # 它们可能把可判记录的整行塞在字符串格子里（上面那道够不到），
        # 也可能像审计那样嵌着一份**全项目**的记录快照（下面这一遍走进去裁）
        if not isinstance(block, dict):
            continue
        for key in ("added", "removed", "changed"):
            rows = block.get(key)
            if not isinstance(rows, list):
                continue
            cleaned_rows: list[Any] = []
            for row in rows:
                cleaned, inner = _filter_embedded_json(ctx, active, row)
                cleaned_rows.append(cleaned)
                withheld.extend(inner)
            block[key] = cleaned_rows
    filtered, inner = _scope_filter_tree(ctx, active, diff)
    diff.clear()
    diff.update(filtered)
    withheld.extend(inner)
    return _unique_withheld(withheld)
