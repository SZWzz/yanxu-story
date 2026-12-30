"""Read-only What-If branch sandbox & pre-write Context Manifest aggregator.

Evaluates 2-3 comparative story directions for a chapter against active payoff
windows, previous-chapter character resource ledgers, onstage cognition gaps,
and compiled scene style rules. Never mutates canon or prose directly; adopting
a branch creates a reviewable Blueprint Working Draft only.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .story_blueprint_rules import chapter_adopted_revision_id
from .story_blueprint_service import BlueprintNotFound
from .story_cognition_hints import compute_onstage_cognition_gaps
from .story_model_call import ModelCallError, call_configured_model_text
from .story_resource_repository import previous_chapter_id_for, project_entity_resources
from .story_state_base import StoryStateError, _now
from .story_style_compiler import compile_style_rules, infer_scene_type_from_text

BRANCH_SANDBOX_MODES = frozenset({"auto", "model", "template"})


def build_branch_context_manifest(
    store: Any,
    *,
    chapter_id: str,
    prompt_hint: str = "",
    notes_root: str | Path | None = None,
) -> dict[str, Any]:
    """Assemble a concise, read-only pre-write manifest from Directions 1-5."""

    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        raise StoryStateError("chapter not found")

    payoff = store.evaluate_thread_payoff_windows(chapter_id=chapter_id)
    unsettled_threads = [
        item for item in payoff.get("items", [])
        if item.get("urgency_status") in {"overdue", "approaching"}
    ]

    prev_chapter_id = previous_chapter_id_for(store, chapter_id)
    onstage_ids: list[str] = []
    if chapter.get("pov_entity_id"):
        onstage_ids.append(str(chapter["pov_entity_id"]))
    for participant in chapter.get("participant_entity_ids") or ():
        pid = str(participant or "").strip()
        if pid and pid not in onstage_ids:
            onstage_ids.append(pid)

    resource_items: list[dict[str, Any]] = []
    depleted_items: list[dict[str, Any]] = []
    limited_items: list[dict[str, Any]] = []
    for entity_id in onstage_ids:
        ledger = project_entity_resources(store, entity_id=entity_id, up_to_chapter_id=prev_chapter_id)
        for item in ledger.get("items", []):
            resource_items.append({"entity_id": entity_id, **item})
            if item.get("status_badge") == "depleted" or (item.get("quantity_after") is not None and item["quantity_after"] <= 0):
                depleted_items.append({"entity_id": entity_id, **item})
            elif item.get("status_badge") == "limited":
                limited_items.append({"entity_id": entity_id, **item})

    gaps = compute_onstage_cognition_gaps(store, chapter_id=chapter_id)

    bp_service = store.blueprint_service()
    book_current = bp_service.current("book")
    book_content = book_current.get("content") if isinstance(book_current, Mapping) else {}
    chapter_current = bp_service.current(f"chapter:{chapter_id}")
    chapter_content = chapter_current.get("content") if isinstance(chapter_current, Mapping) else {}
    predecessor_chapter_id = previous_chapter_id_for(store, chapter_id)
    predecessor_settlement_id: str | None = None
    if predecessor_chapter_id:
        try:
            from .story_continuity_service import ChapterSettlementService

            settlement = ChapterSettlementService(
                store, notes_root=notes_root
            ).get_effective_settlement(predecessor_chapter_id)
            if isinstance(settlement, Mapping):
                predecessor_settlement_id = str(settlement.get("id") or "").strip() or None
        except Exception:
            predecessor_settlement_id = None
    outline_items = [
        str(item.get("text") or "").strip()
        for item in (chapter_content.get("outline") or ())
        if isinstance(item, Mapping) and str(item.get("text") or "").strip()
    ]
    scene_hint = infer_scene_type_from_text(prompt_hint or str(chapter.get("title") or ""), default_scene="confrontation")
    pov_entity = store.get_entity(str(chapter.get("pov_entity_id") or "")) if chapter.get("pov_entity_id") else None
    compiled_style = compile_style_rules(
        book_content,
        scene_type=scene_hint,
        viewer_name=str(pov_entity.get("name") or "") if pov_entity else "",
    )

    return {
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "chapter_title": str(chapter.get("title") or ""),
        "chapter_purpose": str(chapter_content.get("purpose") or "").strip(),
        "chapter_direction": str(chapter_content.get("direction") or "").strip(),
        "chapter_outline": outline_items[:12],
        "chapter_synopsis": str(book_content.get("synopsis") or "").strip(),
        "overdue_thread_count": int(payoff.get("overdue_count") or 0),
        "approaching_thread_count": int(payoff.get("approaching_count") or 0),
        "unsettled_threads": unsettled_threads[:8],
        "resource_snapshot_count": len(resource_items),
        "depleted_resource_count": len(depleted_items),
        "limited_resource_count": len(limited_items),
        "depleted_resources": depleted_items[:8],
        "limited_resources": limited_items[:8],
        "cognition_gap_count": int(gaps.get("gap_count") or 0),
        "cognition_gaps": gaps.get("items", [])[:6],
        "style_scene_type": compiled_style["scene_type"],
        "style_scene_label": compiled_style["scene_label"],
        "style_estimated_tokens": compiled_style["estimated_tokens"],
        "chapter_revision_id": str(chapter.get("current_revision_id") or ""),
        "blueprint_revision_id": chapter_adopted_revision_id(chapter),
        "predecessor_chapter_id": predecessor_chapter_id,
        "predecessor_settlement_id": predecessor_settlement_id,
    }


def _sandbox_freshness(
    store: Any,
    chapter_id: str,
    manifest: Mapping[str, Any],
    *,
    notes_root: str | Path | None = None,
) -> dict[str, str]:
    """Compare a sandbox's recorded anchors with the current canon inputs.

    Legacy records that lack anchor keys are treated conservatively as fresh.
    """

    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        return {"state": "stale", "reason": "chapter_revision_changed"}

    if "chapter_revision_id" in manifest:
        recorded_rev = str(manifest.get("chapter_revision_id") or "")
        current_rev = str(chapter.get("current_revision_id") or "")
        if recorded_rev != current_rev:
            return {"state": "stale", "reason": "chapter_revision_changed"}

    if "blueprint_revision_id" in manifest:
        recorded_bp = manifest.get("blueprint_revision_id")
        current_bp = chapter_adopted_revision_id(chapter)
        if recorded_bp != current_bp:
            return {"state": "stale", "reason": "blueprint_revision_changed"}

    if "predecessor_settlement_id" in manifest or "predecessor_chapter_id" in manifest:
        current_predecessor_id = previous_chapter_id_for(store, chapter_id)
        if "predecessor_chapter_id" in manifest:
            recorded_predecessor = str(manifest.get("predecessor_chapter_id") or "")
            if recorded_predecessor != str(current_predecessor_id or ""):
                return {"state": "stale", "reason": "predecessor_settlement_changed"}
        if "predecessor_settlement_id" in manifest:
            recorded_settlement = str(manifest.get("predecessor_settlement_id") or "")
            current_settlement = ""
            if current_predecessor_id:
                try:
                    from .story_continuity_service import ChapterSettlementService

                    settlement = ChapterSettlementService(
                        store, notes_root=notes_root
                    ).get_effective_settlement(current_predecessor_id)
                    if isinstance(settlement, Mapping):
                        freshness = (
                            settlement.get("freshness")
                            if isinstance(settlement.get("freshness"), Mapping)
                            else {}
                        )
                        if freshness.get("state") == "stale":
                            return {"state": "stale", "reason": "predecessor_settlement_changed"}
                        current_settlement = str(settlement.get("id") or "").strip()
                except Exception:
                    current_settlement = ""
            if recorded_settlement != current_settlement:
                return {"state": "stale", "reason": "predecessor_settlement_changed"}

    return {"state": "fresh", "reason": ""}


def _evaluate_scenario_consistency(
    scenario_text: str,
    manifest: Mapping[str, Any],
) -> tuple[str, list[str]]:
    risks: list[str] = []
    avoid_markers = ("避开", "绕开", "不消耗", "不用", "放弃使用", "避免硬拼")
    text = str(scenario_text or "")

    for dep in manifest.get("depleted_resources") or ():
        name = str(dep.get("name") or "")
        if name and name in text and not any(marker in text for marker in avoid_markers):
            risks.append(f"依赖已耗尽资源「{name}」（{dep.get('value_after') or '剩余 0'}），易发生吃书冲突")

    force_markers = ("强行", "硬拼", "翻脸", "激战", "硬闯", "正面交锋")
    for lim in manifest.get("limited_resources") or ():
        name = str(lim.get("name") or "")
        for marker in force_markers:
            idx = text.find(marker)
            if idx == -1:
                continue
            window_before = text[max(0, idx - 12):idx]
            if any(avoid in window_before for avoid in avoid_markers):
                continue
            risks.append(f"角色存在受限状态「{name}」（{lim.get('value_after') or '受限'}），高强度冲突需解释战力来源")
            break
        if risks:
            break

    if risks:
        return "high_conflict", risks
    return "recommended", [
        "符合当前人物资源快照与受限状态边界",
        f"兼顾在场认知差约束（{manifest.get('cognition_gap_count', 0)} 组）",
    ]


def _strip_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return cleaned


def _parse_model_branches(
    raw_text: str,
    *,
    manifest: Mapping[str, Any],
    chapter: Mapping[str, Any],
) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(_strip_code_fence(raw_text))
    except json.JSONDecodeError as exc:
        raise ModelCallError("provider_invalid_output", f"模型返回的分支推演不是合法 JSON：{exc.msg}", 502) from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("branches"), list):
        raise ModelCallError("provider_invalid_output", "模型返回缺少 branches 数组。", 502)
    raw_branches = [item for item in parsed["branches"] if isinstance(item, Mapping)][:3]
    if len(raw_branches) < 2:
        raise ModelCallError("provider_invalid_output", "模型返回的有效分支少于 2 条。", 502)

    valid_beat_kinds = {"opening", "conflict", "reveal", "hook"}
    beat_kind_aliases = {
        "escalation": "conflict",
        "turn": "conflict",
        "aftermath": "hook",
    }
    branches: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_branches, start=1):
        title = str(item.get("title") or "").strip()[:120]
        summary = str(item.get("summary") or "").strip()[:600]
        if not title or not summary:
            raise ModelCallError("provider_invalid_output", f"第 {idx} 条分支缺少 title 或 summary。", 502)
        impacts_raw = item.get("downstream_impact")
        impacts = (
            [str(x).strip()[:200] for x in impacts_raw if str(x).strip()][:5]
            if isinstance(impacts_raw, list)
            else []
        )
        direction = str(item.get("suggested_direction") or "").strip()[:600] or f"{title}\n{summary}"
        status_tag, consistency_notes = _evaluate_scenario_consistency(f"{title} {summary}", manifest)
        beats_out: list[dict[str, Any]] = []
        raw_beats = item.get("suggested_beats")
        if isinstance(raw_beats, list):
            for b_idx, beat in enumerate(raw_beats[:6], start=1):
                if not isinstance(beat, Mapping):
                    continue
                b_title = str(beat.get("title") or "").strip()[:120]
                if not b_title:
                    continue
                raw_kind = str(beat.get("beat_kind") or "opening").strip().lower()
                b_kind = beat_kind_aliases.get(raw_kind, raw_kind)
                if b_kind not in valid_beat_kinds:
                    b_kind = "opening"
                beats_out.append({
                    "id": f"sb_sandbox_{idx}_{b_idx}",
                    "title": b_title,
                    "beat_kind": b_kind,
                    "active_entity_id": chapter.get("pov_entity_id"),
                    "subtext": str(beat.get("subtext") or "").strip()[:240],
                    "thread_node_id": None,
                    "hook_label": str(beat.get("hook_label") or "").strip()[:80],
                })
        if not beats_out:
            beats_out = [
                {
                    "id": f"sb_sandbox_{idx}_1",
                    "title": f"{title} · 切入与试探",
                    "beat_kind": "opening",
                    "active_entity_id": chapter.get("pov_entity_id"),
                    "subtext": impacts[0] if impacts else summary[:160],
                    "thread_node_id": None,
                    "hook_label": "",
                },
                {
                    "id": f"sb_sandbox_{idx}_2",
                    "title": f"{title} · 关键余波与收尾",
                    "beat_kind": "hook",
                    "active_entity_id": chapter.get("pov_entity_id"),
                    "subtext": consistency_notes[0] if consistency_notes else "",
                    "thread_node_id": None,
                    "hook_label": "待定局势",
                },
            ]
        branches.append({
            "id": f"branch_{idx}",
            "title": title,
            "summary": summary,
            "status_tag": status_tag,
            "downstream_impact": impacts or ["保持当前叙事节奏与人物动机连贯"],
            "consistency_risks": consistency_notes,
            "suggested_direction": direction,
            "suggested_beats": beats_out,
        })
    return branches


def _build_template_branches(
    *,
    chapter: Mapping[str, Any],
    manifest: Mapping[str, Any],
    custom_scenarios: Sequence[str] | None,
) -> list[dict[str, Any]]:
    unsettled = manifest.get("unsettled_threads") or []
    lead_thread = unsettled[0]["title"] if unsettled else "当前悬念主线"
    depleted_names = [item["name"] for item in (manifest.get("depleted_resources") or [])]
    limited_names = [item["name"] for item in (manifest.get("limited_resources") or [])]

    scenarios: list[tuple[str, str, list[str]]] = []
    if custom_scenarios:
        for raw in list(custom_scenarios)[:3]:
            clean = str(raw or "").strip()
            if not clean:
                continue
            scenarios.append((
                clean[:80],
                clean,
                [
                    f"推进未兑现线索【{lead_thread}】",
                    f"沿用{manifest['style_scene_label']}文风子集（约 {manifest['style_estimated_tokens']} tokens）",
                ],
            ))

    if not scenarios:
        depleted_note = f"绕开已耗尽的{'/'.join(depleted_names[:2])}" if depleted_names else "节省关键凭据存量"
        injury_note = f"受制于{'/'.join(limited_names[:2])}而采用智取试探" if limited_names else "通过试探换取信息优势"
        forced_resource = f"强行借{depleted_names[0]}或旧关系背书" if depleted_names else "不计代价强行亮牌"
        scenarios = [
            (
                f"分支 A：借【{lead_thread}】隐蔽博弈换取筹码",
                f"{injury_note}，围绕【{lead_thread}】与在场人物心理落差制造暗线换手，{depleted_note}。",
                [
                    f"立即承接并推进线索【{lead_thread}】而不提前引爆全部底牌",
                    "守住不知情角色的对话认知边界，保留后续反转空间",
                ],
            ),
            (
                "分支 B：当场摊牌翻脸以求硬破局",
                f"正面摊牌强行逼压对手，{forced_resource}以换取短期主动权。",
                [
                    f"提前引爆【{lead_thread}】冲突，节奏急剧拉升但后续容错降低",
                    "可能造成后续章需补充外援或救场伏笔",
                ],
            ),
        ]

    branches: list[dict[str, Any]] = []
    for idx, (title, summary, impacts) in enumerate(scenarios, start=1):
        status_tag, consistency_notes = _evaluate_scenario_consistency(f"{title} {summary}", manifest)
        branches.append({
            "id": f"branch_{idx}",
            "title": title,
            "summary": summary,
            "status_tag": status_tag,
            "downstream_impact": impacts,
            "consistency_risks": consistency_notes,
            "suggested_direction": f"{title}\n{summary}",
            "suggested_beats": [
                {
                    "id": f"sb_sandbox_{idx}_1",
                    "title": f"{title} · 切入与试探",
                    "beat_kind": "opening",
                    "active_entity_id": chapter.get("pov_entity_id"),
                    "subtext": impacts[0] if impacts else summary,
                    "thread_node_id": None,
                    "hook_label": "",
                },
                {
                    "id": f"sb_sandbox_{idx}_2",
                    "title": f"{title} · 关键余波与收尾",
                    "beat_kind": "hook",
                    "active_entity_id": chapter.get("pov_entity_id"),
                    "subtext": consistency_notes[0] if consistency_notes else "",
                    "thread_node_id": None,
                    "hook_label": "待定局势",
                },
            ],
        })
    return branches


def _build_branch_prompt(
    manifest: Mapping[str, Any],
    *,
    prompt_hint: str,
    custom_scenarios: Sequence[str] | None,
) -> tuple[str, str]:
    system_prompt = (
        "你是小说剧情推演助手。请基于提供的章节约束，输出 2 到 3 条差异明显的平行剧情分支。"
        "必须严格输出单个 JSON 对象，格式为："
        '{"branches":[{"title":"分支标题","summary":"80-200字剧情梗概",'
        '"downstream_impact":["连锁影响1","连锁影响2"],'
        '"suggested_direction":"写作走向说明",'
        '"suggested_beats":[{"title":"节拍名","beat_kind":"opening|conflict|reveal|hook","subtext":"潜台词"}]}]}。'
        "不要输出 Markdown 代码块或任何额外解释。"
    )
    thread_lines = [str(t.get("title") or "") for t in (manifest.get("unsettled_threads") or []) if t.get("title")]
    depleted_lines = [
        f"{r.get('name')}（{r.get('value_after') or '已耗尽'}）"
        for r in (manifest.get("depleted_resources") or [])
        if r.get("name")
    ]
    limited_lines = [
        f"{r.get('name')}（{r.get('value_after') or '受限'}）"
        for r in (manifest.get("limited_resources") or [])
        if r.get("name")
    ]
    gap_lines: list[str] = []
    for item in (manifest.get("cognition_gaps") or ()):
        if not isinstance(item, Mapping):
            continue
        record_label = str(item.get("record_label") or item.get("record_id") or "").strip()
        hints = item.get("hints") or ()
        hint_parts = []
        for h in hints:
            if not isinstance(h, Mapping) or not h.get("entity_name"):
                continue
            detail = str(h.get("content") or "").strip()
            suffix = f"（{detail}）" if detail else ""
            hint_parts.append(f"{h.get('entity_name')}{h.get('stance_label')}{suffix}")
        if record_label and hint_parts:
            gap_lines.append(f"关于「{record_label}」：{'；'.join(hint_parts)}")
    outline_lines = [str(x).strip() for x in (manifest.get("chapter_outline") or ()) if str(x).strip()]
    custom_clean = [str(s).strip() for s in (custom_scenarios or ()) if str(s).strip()][:3]
    purpose = str(manifest.get("chapter_purpose") or "").strip()
    direction = str(manifest.get("chapter_direction") or "").strip()
    synopsis = str(manifest.get("chapter_synopsis") or "").strip()
    user_prompt = (
        f"当前章节：{manifest.get('chapter_title') or manifest.get('chapter_id')}\n"
        + (f"全书梗概：{synopsis[:400]}\n" if synopsis else "")
        + (f"本章目的：{purpose[:300]}\n" if purpose else "")
        + (f"现有走向：{direction[:300]}\n" if direction else "")
        + (f"本章提纲：{'；'.join(outline_lines[:8])}\n" if outline_lines else "")
        + f"文风场景：{manifest.get('style_scene_label')}（约 {manifest.get('style_estimated_tokens')} tokens）\n"
        + f"未兑现伏笔：{'、'.join(thread_lines) or '无'}\n"
        + f"已耗尽资源：{'、'.join(depleted_lines) or '无'}\n"
        + f"受限状态：{'、'.join(limited_lines) or '无'}\n"
        + (
            "在场认知差明细：\n" + "\n".join(f"- {line}" for line in gap_lines) + "\n"
            if gap_lines
            else f"在场认知差数量：{manifest.get('cognition_gap_count', 0)}\n"
        )
        + (f"作者焦点提示：{prompt_hint.strip()[:500]}\n" if prompt_hint.strip() else "")
        + (f"作者指定候选方向：{' / '.join(custom_clean)}\n" if custom_clean else "")
        + "请给出一条稳妥推进方向与至少一条高风险/强冲突方向供作者对比。"
    )
    return system_prompt, user_prompt


def generate_read_only_branches(
    store: Any,
    *,
    chapter_id: str,
    prompt_hint: str = "",
    custom_scenarios: Sequence[str] | None = None,
    mode: str = "auto",
    provider_caller: Callable[..., dict[str, str]] | None = None,
    notes_root: str | Path | None = None,
) -> dict[str, Any]:
    """Generate 2-3 comparative What-If branches strictly in the read-only sandbox table."""

    normalized_mode = str(mode or "auto").strip().lower()
    if normalized_mode not in BRANCH_SANDBOX_MODES:
        raise StoryStateError(f"unsupported sandbox mode: {mode!r}")

    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        raise StoryStateError("chapter not found")

    manifest = build_branch_context_manifest(
        store, chapter_id=chapter_id, prompt_hint=prompt_hint, notes_root=notes_root
    )
    generation_source = "template"
    model_name = ""
    provider_name = ""
    fallback_reason = ""
    branches: list[dict[str, Any]] = []

    if normalized_mode == "template":
        branches = _build_template_branches(
            chapter=chapter,
            manifest=manifest,
            custom_scenarios=custom_scenarios,
        )
        fallback_reason = "author_selected_template"
    else:
        caller = provider_caller or call_configured_model_text
        system_prompt, user_prompt = _build_branch_prompt(
            manifest,
            prompt_hint=prompt_hint,
            custom_scenarios=custom_scenarios,
        )
        try:
            response = caller(
                store,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.5,
                max_tokens=1600,
                json_mode=True,
            )
            branches = _parse_model_branches(
                str(response.get("text") or ""),
                manifest=manifest,
                chapter=chapter,
            )
            generation_source = "model"
            model_name = str(response.get("model") or "")
            provider_name = str(response.get("provider") or "")
            fallback_reason = ""
        except ModelCallError as exc:
            if normalized_mode == "model":
                raise
            generation_source = "template_fallback"
            fallback_reason = exc.code if exc.code == "provider_unavailable" else f"{exc.code}: {exc.message[:160]}"
            branches = _build_template_branches(
                chapter=chapter,
                manifest=manifest,
                custom_scenarios=custom_scenarios,
            )

    persisted_manifest = {
        **manifest,
        "generation_source": generation_source,
        "model": model_name,
        "provider": provider_name,
        "fallback_reason": fallback_reason,
    }

    sandbox_id = f"sbx_{uuid.uuid4().hex[:16]}"
    created_at = _now()
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_branch_sandboxes
            (id, project_id, chapter_id, read_only, prompt_hint, context_manifest_json,
             branches_json, adopted_branch_id, created_at)
            VALUES (?, ?, ?, 1, ?, ?, ?, NULL, ?)
            """,
            (
                sandbox_id,
                store.project_id,
                chapter_id,
                str(prompt_hint or "").strip()[:500],
                json.dumps(persisted_manifest, ensure_ascii=False),
                json.dumps(branches, ensure_ascii=False),
                created_at,
            ),
        )

    return {
        "sandbox_id": sandbox_id,
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "read_only": True,
        "generation_source": generation_source,
        "model": model_name,
        "provider": provider_name,
        "fallback_reason": fallback_reason,
        "context_manifest": manifest,
        "branches": branches,
        "adopted_branch_id": None,
        "created_at": created_at,
        "freshness": _sandbox_freshness(store, chapter_id, manifest, notes_root=notes_root),
    }


def get_latest_branch_sandbox(
    store: Any,
    *,
    chapter_id: str,
    notes_root: str | Path | None = None,
) -> dict[str, Any] | None:
    """Return the latest persisted read-only branch sandbox for a chapter, if any."""

    with store._connect() as connection:
        row = connection.execute(
            """
            SELECT * FROM story_branch_sandboxes
            WHERE project_id = ? AND chapter_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1
            """,
            (store.project_id, chapter_id),
        ).fetchone()
    if row is None:
        return None
    persisted_manifest = json.loads(row["context_manifest_json"] or "{}")
    branches = json.loads(row["branches_json"] or "[]")
    return {
        "sandbox_id": row["id"],
        "project_id": row["project_id"],
        "chapter_id": row["chapter_id"],
        "read_only": bool(row["read_only"]),
        "generation_source": str(persisted_manifest.get("generation_source") or "template"),
        "model": str(persisted_manifest.get("model") or ""),
        "provider": str(persisted_manifest.get("provider") or ""),
        "fallback_reason": str(persisted_manifest.get("fallback_reason") or ""),
        "context_manifest": persisted_manifest,
        "branches": branches,
        "adopted_branch_id": row["adopted_branch_id"],
        "created_at": row["created_at"],
        "freshness": _sandbox_freshness(store, chapter_id, persisted_manifest, notes_root=notes_root),
    }


def adopt_sandbox_branch(
    store: Any,
    *,
    chapter_id: str,
    sandbox_id: str,
    branch_id: str,
    operation_id: str,
    beats_mode: str = "append",
    notes_root: str | Path | None = None,
) -> dict[str, Any]:
    """Turn one chosen sandbox branch into a pending Blueprint Proposal (never live canon)."""

    normalized_beats_mode = str(beats_mode or "append").strip().lower()
    if normalized_beats_mode not in {"append", "replace"}:
        raise StoryStateError(f"unsupported beats_mode: {beats_mode!r}")

    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_branch_sandboxes WHERE id = ? AND project_id = ? AND chapter_id = ?",
            (sandbox_id, store.project_id, chapter_id),
        ).fetchone()
    if row is None:
        raise BlueprintNotFound("branch_sandbox_not_found", "平行分支推演记录不存在或不属于当前项目。")

    branches = json.loads(row["branches_json"] or "[]")
    selected = next((item for item in branches if item.get("id") == branch_id), None)
    if selected is None:
        raise BlueprintNotFound("branch_not_found", "选中的推演分支不存在。")

    service = store.blueprint_service()
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    base_content = dict(current["content"])
    existing_direction = str(base_content.get("direction") or "").strip()
    branch_dir = str(selected.get("suggested_direction") or "").strip()
    next_direction = f"{branch_dir}\n\n{existing_direction}".strip() if existing_direction else branch_dir
    base_content["direction"] = next_direction

    suggested_beats = [dict(b) for b in (selected.get("suggested_beats") or ()) if isinstance(b, Mapping)]
    if normalized_beats_mode == "replace":
        base_content["scene_beats"] = suggested_beats
    else:
        existing_beats = [dict(b) for b in (base_content.get("scene_beats") or ()) if isinstance(b, Mapping)]
        seen_ids = {str(b.get("id") or "") for b in existing_beats if b.get("id")}
        for beat in suggested_beats:
            bid = str(beat.get("id") or "").strip()
            if not bid or bid in seen_ids:
                bid = f"sb_{uuid.uuid4().hex[:12]}"
            beat["id"] = bid
            seen_ids.add(bid)
            existing_beats.append(beat)
        base_content["scene_beats"] = existing_beats

    staged = service.stage_proposal(
        target_snapshot=current["target_ref"],
        content=base_content,
        source={
            "kind": "branch_sandbox",
            "id": sandbox_id,
            "hash": branch_id,
            "beats_mode": normalized_beats_mode,
        },
        operation_id=operation_id,
    )
    proposal = staged["proposal"]
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_branch_sandboxes SET adopted_branch_id = ? WHERE id = ? AND project_id = ?",
            (branch_id, sandbox_id, store.project_id),
        )
    persisted_manifest = json.loads(row["context_manifest_json"] or "{}")
    return {
        "sandbox_id": sandbox_id,
        "branch_id": branch_id,
        "beats_mode": normalized_beats_mode,
        "proposal": proposal,
        "freshness": _sandbox_freshness(store, chapter_id, persisted_manifest, notes_root=notes_root),
        "draft": {
            "draft_id": proposal["id"],
            "id": proposal["id"],
            "scope_key": scope_key,
            "revision": proposal["revision"],
            "status": proposal["status"],
            "content_hash": proposal["content_hash"],
            "base_content_hash": proposal["base_content_hash"],
            "updated_at": proposal["updated_at"],
        },
    }
