"""Read-only What-If branch sandbox & pre-write Context Manifest aggregator.

Evaluates 2-3 comparative story directions for a chapter against active payoff
windows, previous-chapter character resource ledgers, onstage cognition gaps,
and compiled scene style rules. Never mutates canon or prose directly; adopting
a branch creates a reviewable Blueprint Working Draft only.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Mapping, Sequence

from .story_blueprint_service import BlueprintNotFound
from .story_cognition_hints import compute_onstage_cognition_gaps
from .story_resource_repository import previous_chapter_id_for, project_entity_resources
from .story_state_base import StoryStateError, _now
from .story_style_compiler import compile_style_rules, infer_scene_type_from_text


def build_branch_context_manifest(
    store: Any,
    *,
    chapter_id: str,
    prompt_hint: str = "",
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

    book_current = store.blueprint_service().current("book")
    book_content = book_current.get("content") if isinstance(book_current, Mapping) else {}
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
    }


def _evaluate_scenario_consistency(
    scenario_text: str,
    manifest: Mapping[str, Any],
) -> tuple[str, list[str]]:
    risks: list[str] = []
    avoid_markers = ("避开", "不消耗", "不用", "放弃使用", "避免硬拼")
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


def generate_read_only_branches(
    store: Any,
    *,
    chapter_id: str,
    prompt_hint: str = "",
    custom_scenarios: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Generate 2-3 comparative What-If branches strictly in the read-only sandbox table."""

    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        raise StoryStateError("chapter not found")

    manifest = build_branch_context_manifest(store, chapter_id=chapter_id, prompt_hint=prompt_hint)
    unsettled = manifest.get("unsettled_threads") or []
    lead_thread = unsettled[0]["title"] if unsettled else "当前悬念主线"
    depleted_names = [item["name"] for item in (manifest.get("depleted_resources") or [])]
    limited_names = [item["name"] for item in (manifest.get("limited_resources") or [])]

    scenarios: list[tuple[str, str, list[str]]] = []
    if custom_scenarios:
        for idx, raw in enumerate(list(custom_scenarios)[:3], start=1):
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
                f"分支 B：当场摊牌翻脸以求硬破局",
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
                json.dumps(manifest, ensure_ascii=False),
                json.dumps(branches, ensure_ascii=False),
                created_at,
            ),
        )

    return {
        "sandbox_id": sandbox_id,
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "read_only": True,
        "context_manifest": manifest,
        "branches": branches,
        "adopted_branch_id": None,
        "created_at": created_at,
    }


def adopt_sandbox_branch(
    store: Any,
    *,
    chapter_id: str,
    sandbox_id: str,
    branch_id: str,
    operation_id: str,
) -> dict[str, Any]:
    """Turn one chosen sandbox branch into a reviewable Blueprint Working Draft (never live canon)."""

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
    base_content["scene_beats"] = list(selected.get("suggested_beats") or [])

    saved_draft = service.save_draft(
        scope_key=scope_key,
        content=base_content,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=current.get("target_ref", {}).get("book_revision_id"),
        operation_id=operation_id,
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_branch_sandboxes SET adopted_branch_id = ? WHERE id = ? AND project_id = ?",
            (branch_id, sandbox_id, store.project_id),
        )
    return {
        "sandbox_id": sandbox_id,
        "branch_id": branch_id,
        "draft": saved_draft,
    }
