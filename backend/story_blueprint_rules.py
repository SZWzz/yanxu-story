"""Blueprint planning rules — pure functions, no store, no I/O.

A blueprint is author planning, not canon: it never carries正文, never writes a
chapter status and never becomes an "author adopted" version by existing. This
module owns the vocabulary (scope keys), the whitelist/normalization of both
blueprint kinds, the byte budgets, and the content fingerprint. Persistence and
product behavior live in ``story_blueprint_repository`` /
``story_blueprint_service``; HTTP lives in ``http/routers/blueprints.py``.

Two mappings are the whole reason the chapter half exists:

* ``chapter_blueprint_projection`` reads the **live** chapter (its ``contract.goals``
  and existing metadata) and composes the author-visible content. It never rebuilds
  a goal id, and it reports invalid legacy goals as diagnostics instead of dropping
  them, because an "unmet goal" report is only meaningful against the ids the
  author actually has.
* ``chapter_contract_patch`` is the reverse: the metadata/contract change an
  adoption would apply. It preserves every other contract key, and never touches
  ``status``, ``note_path``, ``content_hash`` or the content revision.

Hashing goes through ``story_canonical`` — one implementation for every fingerprint
in the product, so a blueprint hash computed here and re-checked by the workflow
source owner is the same byte string.
"""

from __future__ import annotations

import json
import math
from typing import Any, Iterable, Mapping

from .story_canonical import canonical_bytes as canonical_json_bytes, canonical_hash, canonical_size

# --- budgets (target contract §1.1) -------------------------------------------------

SCOPE_ID_MAX = 200
GOAL_ID_MAX = 160
TITLE_MAX = 300
TEXT_MAX = 20_000
GOALS_MAX = 32
OUTLINE_MAX = 64
REFERENCE_COUNT_MAX = 128
STYLE_CUSTOM_PHRASES_MAX = 64
STYLE_EXEMPLARS_MAX = 2
STYLE_EXEMPLAR_CHARS_MAX = 800
STYLE_CONTRAST_PAIRS_MAX = 12
CHARACTER_VOICE_CARDS_MAX = 12
PLUGIN_BLUEPRINT_FIELDS_MAX = 8
PLUGIN_BLUEPRINT_FIELD_VALUE_MAX = 400
PLUGIN_BLUEPRINT_FIELD_LIST_MAX = 16
PLUGIN_BLUEPRINT_LIST_ITEM_MAX = 200
CHARACTER_VOICE_TRAITS_MAX = 200
CHARACTER_VOICE_PHRASES_MAX = 6
STYLE_POV_DISTANCES = ("unspecified", "close_third", "first_person", "omniscient")
STYLE_SENTENCE_RHYTHMS = ("unspecified", "action_short", "balanced", "atmospheric_long", "dialogue_driven")
STYLE_SCENE_TYPES = ("auto", "confrontation", "action", "daily", "investigation", "general")
STYLE_ANTI_AI_STRICTNESS = ("strict", "standard", "off")
FORBIDDEN_PROPER_NOUNS_MAX = 128
REPLACEMENT_HINTS_MAX = 128
SCENE_BEATS_MAX = 16
SCENE_BEAT_KINDS = ("opening", "conflict", "reveal", "hook", "scene")
SCENE_BEAT_KIND_LABELS = {
    "scene": "场景",
    "opening": "开篇切入",
    "conflict": "冲突交锋",
    "reveal": "信息投喂",
    "hook": "章末钩子",
}
CONTINUITY_TRANSITION_MODES = ("direct", "time_skip", "pov_shift", "flashback", "parallel")
CONTINUITY_TRANSITION_MODE_LABELS = {
    "direct": "直接承接",
    "time_skip": "时间跳跃",
    "pov_shift": "视角切换",
    "flashback": "插叙回溯",
    "parallel": "支线并行",
}
CONTINUITY_LIST_MAX = 16
CONTINUITY_ITEM_MAX = 400
CONTINUITY_FIELD_MAX = 500
CONTINUITY_NOTE_MAX = 600
CONTENT_BYTES_MAX = 256 * 1024
PROPOSAL_BYTES_MAX = 30_000
BLUEPRINT_SCHEMA_VERSION = 1

BOOK_SCOPE = "book"
CHAPTER_SCOPE_PREFIX = "chapter:"
REFERENCE_KINDS = ("entity", "thread")

BOOK_FIELDS = (
    "premise",
    "themes",
    "synopsis",
    "structure",
    "style_requirements",
    "author_notes",
)

CHAPTER_TEXT_FIELDS = (
    "purpose",
    "direction",
    "conflict_and_emotion",
    "author_notes",
)


class BlueprintValidationError(ValueError):
    """A blueprint payload the author cannot have produced is refused, never trimmed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class BlueprintCursorStale(Exception):
    """The list moved under a cursor; the caller has to reload instead of paging on."""

    code = "blueprint_cursor_stale"

    def __init__(self, message: str = "蓝图列表已变化，请重新加载后再翻页。") -> None:
        super().__init__(message)
        self.message = message


# --- scope keys ---------------------------------------------------------------------


def book_scope_key() -> str:
    return BOOK_SCOPE


def chapter_scope_key(chapter_id: str) -> str:
    return f"{CHAPTER_SCOPE_PREFIX}{chapter_id}"


def parse_scope_key(scope_key: Any) -> dict[str, Any]:
    """`book` or `chapter:<id>`; anything else is refused with a readable code."""

    if scope_key is None:
        raise BlueprintValidationError("scope_required", "缺少蓝图作用域。")
    value = str(scope_key).strip()
    if not value:
        raise BlueprintValidationError("scope_required", "缺少蓝图作用域。")
    if value == BOOK_SCOPE:
        return {"kind": "book"}
    if value.startswith(CHAPTER_SCOPE_PREFIX):
        chapter_id = value[len(CHAPTER_SCOPE_PREFIX) :].strip()
        if not chapter_id:
            raise BlueprintValidationError("scope_invalid", "章节蓝图必须带章节 ID。")
        if len(chapter_id) > SCOPE_ID_MAX:
            raise BlueprintValidationError("scope_invalid", "章节 ID 超出长度预算。")
        return {"kind": "chapter", "chapter_id": chapter_id}
    raise BlueprintValidationError("scope_invalid", "未知的蓝图作用域；只支持全书或某一章。")


def scope_key_of(scope: Mapping[str, Any]) -> str:
    kind = str(scope.get("kind") or "")
    if kind == "book":
        return BOOK_SCOPE
    if kind == "chapter":
        return chapter_scope_key(str(scope.get("chapter_id") or ""))
    raise BlueprintValidationError("scope_invalid", "未知的蓝图作用域。")


def chapter_id_of(scope_key: str) -> str | None:
    scope = parse_scope_key(scope_key)
    return scope.get("chapter_id")


# --- normalization ------------------------------------------------------------------


def _text(raw: Any, field: str, *, limit: int = TEXT_MAX, required: bool = False) -> str:
    if raw is None:
        value = ""
    elif isinstance(raw, str):
        value = raw
    else:
        raise BlueprintValidationError("field_invalid", f"{field} 必须是文本。")
    if "\x00" in value:
        raise BlueprintValidationError("field_invalid", f"{field} 含非法字符。")
    if len(value) > limit:
        raise BlueprintValidationError("field_too_long", f"{field} 超出长度预算（≤{limit}）。")
    if required and not value.strip():
        raise BlueprintValidationError("field_required", f"{field} 不能为空。")
    return value


def _identifier(raw: Any, field: str, *, limit: int = SCOPE_ID_MAX) -> str:
    value = _text(raw, field, limit=limit, required=True).strip()
    return value


def _records(raw: Any, field: str, *, count_max: int = REFERENCE_COUNT_MAX) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes, Mapping)):
        raise BlueprintValidationError("field_invalid", f"{field} 必须是列表。")
    items = list(raw)
    if len(items) > count_max:
        raise BlueprintValidationError("field_too_long", f"{field} 最多 {count_max} 项。")
    return items


def _references(raw: Any) -> list[dict[str, str]]:
    references: list[dict[str, str]] = []
    for index, item in enumerate(_records(raw, "references")):
        if not isinstance(item, Mapping):
            raise BlueprintValidationError("reference_invalid", f"第 {index + 1} 条引用形状不对。")
        kind = str(item.get("kind") or "").strip()
        if kind not in REFERENCE_KINDS:
            raise BlueprintValidationError("reference_invalid", f"第 {index + 1} 条引用类型不支持。")
        references.append(
            {"kind": kind, "id": _identifier(item.get("id"), f"references[{index}].id")}
        )
    return references


def _thread_plans(raw: Any) -> list[dict[str, str]]:
    plans: list[dict[str, str]] = []
    for index, item in enumerate(_records(raw, "thread_plans")):
        if not isinstance(item, Mapping):
            raise BlueprintValidationError("thread_plan_invalid", f"第 {index + 1} 条故事线规划形状不对。")
        plans.append(
            {
                "thread_id": _identifier(item.get("thread_id"), f"thread_plans[{index}].thread_id"),
                "note": _text(item.get("note") or "", f"thread_plans[{index}].note"),
            }
        )
    return plans


def _id_texts(raw: Any, field: str, *, count_max: int, id_limit: int = GOAL_ID_MAX) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for index, item in enumerate(_records(raw, field, count_max=count_max)):
        if not isinstance(item, Mapping):
            raise BlueprintValidationError("field_invalid", f"{field} 第 {index + 1} 项形状不对。")
        items.append(
            {
                "id": _identifier(item.get("id"), f"{field}[{index}].id", limit=id_limit),
                "text": _text(item.get("text") or "", f"{field}[{index}].text"),
            }
        )
    return items


def empty_book_content() -> dict[str, Any]:
    """The virtual book blueprint of a project that never wrote one. Read-only."""

    return {
        "kind": "book",
        **{field: "" for field in BOOK_FIELDS},
        "references": [],
        "thread_plans": [],
        "chapter_notes": [],
    }


def normalize_style_profile(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("style_profile_invalid", "文风参数必须是对象。")
    pov = str(raw.get("pov_distance") or "unspecified").strip().lower()
    if pov not in STYLE_POV_DISTANCES:
        raise BlueprintValidationError("style_profile_invalid", "不支持的叙事视角距离选项。")
    rhythm = str(raw.get("sentence_rhythm") or "unspecified").strip().lower()
    if rhythm not in STYLE_SENTENCE_RHYTHMS:
        raise BlueprintValidationError("style_profile_invalid", "不支持的句式节奏选项。")
    scene_type = str(raw.get("default_scene_type") or "auto").strip().lower()
    if scene_type not in STYLE_SCENE_TYPES:
        raise BlueprintValidationError("style_profile_invalid", "不支持的场景子集选项。")
    strictness = str(raw.get("anti_ai_strictness") or "standard").strip().lower()
    if strictness not in STYLE_ANTI_AI_STRICTNESS:
        raise BlueprintValidationError("style_profile_invalid", "不支持的 AI 腔抑制强度选项。")
    ratio_hint = str(raw.get("dialogue_ratio_hint") or "").strip()
    if len(ratio_hint) > 120:
        raise BlueprintValidationError("field_too_long", "dialogue_ratio_hint 最多 120 字。")
    raw_phrases = raw.get("custom_banned_phrases")
    phrases: list[str] = []
    if raw_phrases is not None:
        if not isinstance(raw_phrases, list):
            raise BlueprintValidationError("style_profile_invalid", "custom_banned_phrases 必须是数组。")
        if len(raw_phrases) > STYLE_CUSTOM_PHRASES_MAX:
            raise BlueprintValidationError("field_too_long", f"custom_banned_phrases 最多 {STYLE_CUSTOM_PHRASES_MAX} 项。")
        seen: set[str] = set()
        for item in raw_phrases:
            if not isinstance(item, str):
                raise BlueprintValidationError("style_profile_invalid", "自定义禁用词必须是字符串。")
            clean = item.strip()
            if not clean:
                continue
            if len(clean) > 80:
                raise BlueprintValidationError("field_too_long", "单条自定义禁用词最多 80 字。")
            if clean not in seen:
                seen.add(clean)
                phrases.append(clean)
    result: dict[str, Any] = {
        "pov_distance": pov,
        "sentence_rhythm": rhythm,
        "default_scene_type": scene_type,
        "anti_ai_strictness": strictness,
        "dialogue_ratio_hint": ratio_hint,
        "custom_banned_phrases": phrases,
    }
    raw_exemplars = raw.get("voice_exemplars")
    if raw_exemplars is not None:
        if not isinstance(raw_exemplars, list):
            raise BlueprintValidationError("style_profile_invalid", "voice_exemplars 必须是数组。")
        if len(raw_exemplars) > STYLE_EXEMPLARS_MAX:
            raise BlueprintValidationError("field_too_long", f"voice_exemplars 最多 {STYLE_EXEMPLARS_MAX} 段。")
        exemplars: list[str] = []
        for item in raw_exemplars:
            if not isinstance(item, str):
                raise BlueprintValidationError("style_profile_invalid", "语感样本必须是字符串。")
            clean_ex = item.strip()
            if not clean_ex:
                continue
            if len(clean_ex) > STYLE_EXEMPLAR_CHARS_MAX:
                raise BlueprintValidationError("field_too_long", f"单段语感样本最多 {STYLE_EXEMPLAR_CHARS_MAX} 字。")
            exemplars.append(clean_ex)
        if exemplars:
            result["voice_exemplars"] = exemplars
    raw_pairs = raw.get("contrast_pairs")
    if raw_pairs is not None:
        if not isinstance(raw_pairs, list):
            raise BlueprintValidationError("style_profile_invalid", "contrast_pairs 必须是数组。")
        if len(raw_pairs) > STYLE_CONTRAST_PAIRS_MAX:
            raise BlueprintValidationError("field_too_long", f"contrast_pairs 最多 {STYLE_CONTRAST_PAIRS_MAX} 条。")
        pairs: list[dict[str, Any]] = []
        for index, item in enumerate(raw_pairs):
            if not isinstance(item, Mapping):
                raise BlueprintValidationError("style_profile_invalid", f"contrast_pairs[{index}] 必须是对象。")
            ai_pattern = str(item.get("ai_pattern") or "").strip()
            preferred = str(item.get("preferred") or "").strip()
            note = str(item.get("note") or "").strip()
            if not ai_pattern or not preferred:
                raise BlueprintValidationError("style_profile_invalid", "contrast_pairs 每条都需要 ai_pattern 与 preferred。")
            if len(ai_pattern) > 260 or len(preferred) > 260 or len(note) > 120:
                raise BlueprintValidationError("field_too_long", "contrast_pairs 字段超出长度限制。")
            pairs.append({
                "ai_pattern": ai_pattern,
                "preferred": preferred,
                **({"note": note} if note else {}),
            })
        if pairs:
            result["contrast_pairs"] = pairs
    return result


def normalize_chapter_style_override(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("style_profile_invalid", "章节文风覆写必须是对象。")
    override: dict[str, Any] = {}
    if raw.get("pov_distance") is not None:
        pov = str(raw.get("pov_distance") or "").strip().lower()
        if pov not in STYLE_POV_DISTANCES:
            raise BlueprintValidationError("style_profile_invalid", "不支持的叙事视角距离选项。")
        if pov != "unspecified":
            override["pov_distance"] = pov
    if raw.get("sentence_rhythm") is not None:
        rhythm = str(raw.get("sentence_rhythm") or "").strip().lower()
        if rhythm not in STYLE_SENTENCE_RHYTHMS:
            raise BlueprintValidationError("style_profile_invalid", "不支持的句式节奏选项。")
        if rhythm != "unspecified":
            override["sentence_rhythm"] = rhythm
    if raw.get("default_scene_type") is not None:
        scene_type = str(raw.get("default_scene_type") or "").strip().lower()
        if scene_type not in STYLE_SCENE_TYPES:
            raise BlueprintValidationError("style_profile_invalid", "不支持的场景子集选项。")
        if scene_type != "auto":
            override["default_scene_type"] = scene_type
    if raw.get("dialogue_ratio_hint") is not None:
        ratio = str(raw.get("dialogue_ratio_hint") or "").strip()
        if len(ratio) > 120:
            raise BlueprintValidationError("field_too_long", "dialogue_ratio_hint 最多 120 字。")
        if ratio:
            override["dialogue_ratio_hint"] = ratio
    if raw.get("override_note") is not None:
        note = str(raw.get("override_note") or "").strip()
        if len(note) > 400:
            raise BlueprintValidationError("field_too_long", "override_note 最多 400 字。")
        if note:
            override["override_note"] = note
    return override


def normalize_reference_isolation(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("reference_isolation_invalid", "参考隔离配置必须是对象。")
    source_path = _text(raw.get("source_analysis_path") or "", "reference_isolation.source_analysis_path", limit=500)
    template_name = _text(raw.get("template_name") or "", "reference_isolation.template_name", limit=160)
    raw_nouns = raw.get("forbidden_proper_nouns")
    nouns: list[str] = []
    if raw_nouns is not None:
        if not isinstance(raw_nouns, list):
            raise BlueprintValidationError("reference_isolation_invalid", "forbidden_proper_nouns 必须是数组。")
        if len(raw_nouns) > FORBIDDEN_PROPER_NOUNS_MAX:
            raise BlueprintValidationError("field_too_long", f"forbidden_proper_nouns 最多 {FORBIDDEN_PROPER_NOUNS_MAX} 项。")
        seen: set[str] = set()
        for item in raw_nouns:
            if not isinstance(item, str):
                raise BlueprintValidationError("reference_isolation_invalid", "参考隔离专名必须是字符串。")
            clean = item.strip()
            if not clean:
                continue
            if len(clean) > 80:
                raise BlueprintValidationError("field_too_long", "单条隔离专名最多 80 字。")
            if clean not in seen:
                seen.add(clean)
                nouns.append(clean)
    raw_hints = raw.get("local_replacement_hints")
    hints: dict[str, str] = {}
    if raw_hints is not None:
        if not isinstance(raw_hints, Mapping):
            raise BlueprintValidationError("reference_isolation_invalid", "local_replacement_hints 必须是对象。")
        if len(raw_hints) > REPLACEMENT_HINTS_MAX:
            raise BlueprintValidationError("field_too_long", f"local_replacement_hints 最多 {REPLACEMENT_HINTS_MAX} 项。")
        for key, value in raw_hints.items():
            clean_key = str(key or "").strip()
            clean_val = str(value or "").strip()
            if not clean_key or not clean_val:
                continue
            if len(clean_key) > 80 or len(clean_val) > 80:
                raise BlueprintValidationError("field_too_long", "参考替换映射键/值最多 80 字。")
            hints[clean_key] = clean_val
    return {
        "source_analysis_path": source_path,
        "template_name": template_name,
        "forbidden_proper_nouns": nouns,
        "local_replacement_hints": hints,
    }


def normalize_book_content(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    if raw is None:
        return empty_book_content()
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("content_invalid", "全书蓝图内容必须是对象。")
    content: dict[str, Any] = {"kind": "book"}
    for field in BOOK_FIELDS:
        content[field] = _text(raw.get(field), field)
    content["references"] = _references(raw.get("references"))
    content["thread_plans"] = _thread_plans(raw.get("thread_plans"))
    chapter_notes: list[dict[str, str]] = []
    for index, item in enumerate(_records(raw.get("chapter_notes"), "chapter_notes")):
        if not isinstance(item, Mapping):
            raise BlueprintValidationError("chapter_note_invalid", f"第 {index + 1} 条章节备注形状不对。")
        chapter_notes.append(
            {
                "chapter_id": _identifier(item.get("chapter_id"), f"chapter_notes[{index}].chapter_id"),
                "note": _text(item.get("note") or "", f"chapter_notes[{index}].note"),
            }
        )
    content["chapter_notes"] = chapter_notes
    if raw.get("style_profile") is not None:
        content["style_profile"] = normalize_style_profile(raw.get("style_profile"))
    if raw.get("reference_isolation") is not None:
        content["reference_isolation"] = normalize_reference_isolation(raw.get("reference_isolation"))
    voice_cards = normalize_character_voice_cards(raw.get("character_voice_cards"))
    if voice_cards:
        content["character_voice_cards"] = voice_cards
    return _within_budget(content)


def normalize_character_voice_cards(raw: Any) -> list[dict[str, Any]]:
    """WP-09: optional list of per-character voice cards; empty list is omitted from hash."""

    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BlueprintValidationError("voice_cards_invalid", "character_voice_cards 必须是数组。")
    if len(raw) > CHARACTER_VOICE_CARDS_MAX:
        raise BlueprintValidationError(
            "field_too_long", f"character_voice_cards 最多 {CHARACTER_VOICE_CARDS_MAX} 条。"
        )
    cards: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise BlueprintValidationError("voice_cards_invalid", f"character_voice_cards[{index}] 必须是对象。")
        entity_id = _identifier(item.get("entity_id"), f"character_voice_cards[{index}].entity_id")
        if entity_id in seen_ids:
            raise BlueprintValidationError("voice_cards_invalid", f"character_voice_cards[{index}] 重复的 entity_id。")
        seen_ids.add(entity_id)
        speech_traits = _text(
            item.get("speech_traits") or "",
            f"character_voice_cards[{index}].speech_traits",
            limit=CHARACTER_VOICE_TRAITS_MAX,
        ).strip()
        card: dict[str, Any] = {"entity_id": entity_id, "speech_traits": speech_traits}
        for field in ("catchphrases", "taboo_phrases"):
            raw_values = item.get(field)
            if raw_values is None:
                continue
            if not isinstance(raw_values, list):
                raise BlueprintValidationError("voice_cards_invalid", f"character_voice_cards[{index}].{field} 必须是数组。")
            if len(raw_values) > CHARACTER_VOICE_PHRASES_MAX:
                raise BlueprintValidationError(
                    "field_too_long",
                    f"character_voice_cards[{index}].{field} 最多 {CHARACTER_VOICE_PHRASES_MAX} 项。",
                )
            cleaned: list[str] = []
            for phrase_index, phrase in enumerate(raw_values):
                if not isinstance(phrase, str):
                    raise BlueprintValidationError(
                        "voice_cards_invalid",
                        f"character_voice_cards[{index}].{field}[{phrase_index}] 必须是字符串。",
                    )
                clean_phrase = phrase.strip()
                if len(clean_phrase) > 80:
                    raise BlueprintValidationError(
                        "field_too_long",
                        f"character_voice_cards[{index}].{field}[{phrase_index}] 最多 80 字。",
                    )
                if clean_phrase:
                    cleaned.append(clean_phrase)
            if cleaned:
                card[field] = cleaned
        cards.append(card)
    return cards


def normalize_scene_beats(raw: Any) -> list[dict[str, Any]]:
    beats: list[dict[str, Any]] = []
    for index, item in enumerate(_records(raw, "scene_beats", count_max=SCENE_BEATS_MAX)):
        if not isinstance(item, Mapping):
            raise BlueprintValidationError("field_invalid", f"scene_beats 第 {index + 1} 项形状不对。")
        # Plot scenes allow the author to name a mood or leave the type open.
        beat_kind = _text(item.get("beat_kind"), f"scene_beats[{index}].beat_kind", limit=4096).strip() or "scene"
        if beat_kind.lower() in SCENE_BEAT_KINDS:
            beat_kind = beat_kind.lower()
        active = item.get("active_entity_id")
        node_ref = item.get("thread_node_id")
        hook = str(item.get("hook_label") or "").strip()
        if len(hook) > 120:
            raise BlueprintValidationError("field_too_long", f"scene_beats[{index}].hook_label 最多 120 字。")
        beats.append({
            "id": _identifier(item.get("id"), f"scene_beats[{index}].id", limit=GOAL_ID_MAX),
            "title": _text(item.get("title") or "", f"scene_beats[{index}].title", limit=4096),
            "beat_kind": beat_kind,
            "active_entity_id": None if active in (None, "") else _identifier(active, f"scene_beats[{index}].active_entity_id"),
            "subtext": _text(item.get("subtext") or "", f"scene_beats[{index}].subtext", limit=4096),
            "thread_node_id": None if node_ref in (None, "") else _identifier(node_ref, f"scene_beats[{index}].thread_node_id"),
            "hook_label": hook,
        })
        # Empty additions must not change the fingerprint of an existing version.
        for field in ("action", "outcome", "emotion"):
            value = _text(item.get(field), f"scene_beats[{index}].{field}", limit=4096)
            if value:
                beats[-1][field] = value
    return beats


def _continuity_text(raw: Any, field: str, *, limit: int = CONTINUITY_FIELD_MAX) -> str:
    return _text(raw, field, limit=limit).strip()


def _continuity_list(raw: Any, field: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BlueprintValidationError("continuity_invalid", f"{field} 必须是数组。")
    if len(raw) > CONTINUITY_LIST_MAX:
        raise BlueprintValidationError("field_too_long", f"{field} 最多 {CONTINUITY_LIST_MAX} 项。")
    items: list[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str):
            raise BlueprintValidationError("continuity_invalid", f"{field}[{index}] 必须是字符串。")
        clean = item.strip()
        if not clean:
            continue
        if len(clean) > CONTINUITY_ITEM_MAX:
            raise BlueprintValidationError(
                "field_too_long", f"{field}[{index}] 超出长度预算（≤{CONTINUITY_ITEM_MAX}）。"
            )
        items.append(clean)
    return items


def _continuity_optional_id(raw: Any, field: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise BlueprintValidationError("continuity_invalid", f"{field} 必须是字符串。")
    clean = raw.strip()
    if not clean:
        return None
    if "\x00" in clean:
        raise BlueprintValidationError("continuity_invalid", f"{field} 含非法字符。")
    if len(clean) > SCOPE_ID_MAX:
        raise BlueprintValidationError("field_too_long", f"{field} 超出长度预算（≤{SCOPE_ID_MAX}）。")
    return clean


def _normalize_continuity_state(
    raw: Any, field: str, *, include_hook: bool = False
) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("continuity_invalid", f"{field} 必须是对象。")
    state: dict[str, Any] = {
        "time_anchor": _continuity_text(raw.get("time_anchor"), f"{field}.time_anchor"),
        "location": _continuity_text(raw.get("location"), f"{field}.location"),
        "pov_knowledge": _continuity_list(raw.get("pov_knowledge"), f"{field}.pov_knowledge"),
        "open_threads": _continuity_list(raw.get("open_threads"), f"{field}.open_threads"),
        "emotional_state": _continuity_text(raw.get("emotional_state"), f"{field}.emotional_state"),
    }
    if include_hook:
        state["hook"] = _continuity_text(raw.get("hook"), f"{field}.hook")
    has_content = any(bool(value) for value in state.values())
    return state if has_content else {}


def normalize_chapter_continuity(raw: Any) -> dict[str, Any]:
    """Validate and normalize optional chapter continuity shape.

    Returns ``{}`` when all fields are empty/blank, ``transition_mode`` is
    ``"direct"``, and no ``inherits_from`` pointers are set so legacy blueprints
    keep their exact canonical hash.
    """

    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("continuity_invalid", "跨章承接字段必须是对象。")

    raw_mode = raw.get("transition_mode")
    if raw_mode is None or (isinstance(raw_mode, str) and not raw_mode.strip()):
        transition_mode = "direct"
    elif isinstance(raw_mode, str):
        transition_mode = raw_mode.strip().lower()
    else:
        raise BlueprintValidationError("continuity_invalid", "transition_mode 必须是字符串。")
    if transition_mode not in CONTINUITY_TRANSITION_MODES:
        raise BlueprintValidationError("continuity_invalid", "不支持的过渡方式选项。")

    transition_note = _continuity_text(
        raw.get("transition_note"), "continuity.transition_note", limit=CONTINUITY_NOTE_MAX
    )
    entry_state = _normalize_continuity_state(raw.get("entry_state"), "continuity.entry_state")
    exit_state = _normalize_continuity_state(
        raw.get("exit_state"), "continuity.exit_state", include_hook=True
    )

    raw_inherits = raw.get("inherits_from")
    inherits_from: dict[str, str | None] = {}
    if raw_inherits is not None:
        if not isinstance(raw_inherits, Mapping):
            raise BlueprintValidationError("continuity_invalid", "continuity.inherits_from 必须是对象。")
        parsed_inherits = {
            "chapter_id": _continuity_optional_id(
                raw_inherits.get("chapter_id"), "continuity.inherits_from.chapter_id"
            ),
            "blueprint_revision_id": _continuity_optional_id(
                raw_inherits.get("blueprint_revision_id"),
                "continuity.inherits_from.blueprint_revision_id",
            ),
            "settlement_id": _continuity_optional_id(
                raw_inherits.get("settlement_id"), "continuity.inherits_from.settlement_id"
            ),
        }
        if any(value is not None for value in parsed_inherits.values()):
            inherits_from = parsed_inherits

    if (
        not entry_state
        and not exit_state
        and not inherits_from
        and transition_mode == "direct"
        and not transition_note
    ):
        return {}

    result: dict[str, Any] = {
        "transition_mode": transition_mode,
        "transition_note": transition_note,
    }
    if entry_state:
        result["entry_state"] = entry_state
    if exit_state:
        result["exit_state"] = exit_state
    if inherits_from:
        result["inherits_from"] = inherits_from
    return result


def _plugin_blueprint_fields(raw: Any) -> dict[str, dict[str, Any]]:
    """Validate optional ``plugin_fields`` slots (WP-13).

    Shape: ``{plugin_id: {field_key: scalar | list[short_str]}}``. Empty strings
    and empty lists are omitted so a legacy blueprint hash stays byte-identical
    when plugins contribute nothing.
    """
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("plugin_fields_invalid", "plugin_fields 必须是对象。")
    if len(raw) > PLUGIN_BLUEPRINT_FIELDS_MAX:
        raise BlueprintValidationError(
            "plugin_fields_too_large",
            f"plugin_fields 最多 {PLUGIN_BLUEPRINT_FIELDS_MAX} 个插件。",
        )
    cleaned: dict[str, dict[str, Any]] = {}
    for plugin_id, raw_fields in raw.items():
        if not isinstance(plugin_id, str) or not plugin_id.strip() or len(plugin_id) > 64:
            raise BlueprintValidationError("plugin_fields_invalid", "plugin_fields 的插件键不合法。")
        if not isinstance(raw_fields, Mapping):
            raise BlueprintValidationError(
                "plugin_fields_invalid", f"plugin_fields.{plugin_id} 必须是对象。"
            )
        if len(raw_fields) > PLUGIN_BLUEPRINT_FIELDS_MAX:
            raise BlueprintValidationError(
                "plugin_fields_too_large",
                f"plugin_fields.{plugin_id} 最多 {PLUGIN_BLUEPRINT_FIELDS_MAX} 个字段。",
            )
        fields: dict[str, Any] = {}
        for field_key, value in raw_fields.items():
            if not isinstance(field_key, str) or not field_key.strip() or len(field_key) > 64:
                raise BlueprintValidationError(
                    "plugin_fields_invalid", f"plugin_fields.{plugin_id} 的字段键不合法。"
                )
            if value is None:
                continue
            if isinstance(value, str):
                text = value.strip()
                if not text:
                    continue
                if "\x00" in text or len(text) > PLUGIN_BLUEPRINT_FIELD_VALUE_MAX:
                    raise BlueprintValidationError(
                        "plugin_fields_invalid",
                        f"plugin_fields.{plugin_id}.{field_key} 超出长度预算（≤{PLUGIN_BLUEPRINT_FIELD_VALUE_MAX}）。",
                    )
                fields[field_key] = text
            elif isinstance(value, bool):
                fields[field_key] = value
            elif isinstance(value, (int, float)):
                if isinstance(value, float) and not math.isfinite(value):
                    raise BlueprintValidationError(
                        "plugin_fields_invalid",
                        f"plugin_fields.{plugin_id}.{field_key} 必须是有限数值。",
                    )
                fields[field_key] = value
            elif isinstance(value, (list, tuple)):
                if len(value) > PLUGIN_BLUEPRINT_FIELD_LIST_MAX:
                    raise BlueprintValidationError(
                        "plugin_fields_invalid",
                        f"plugin_fields.{plugin_id}.{field_key} 最多 {PLUGIN_BLUEPRINT_FIELD_LIST_MAX} 项。",
                    )
                items: list[str] = []
                for index, item in enumerate(value):
                    if not isinstance(item, str):
                        raise BlueprintValidationError(
                            "plugin_fields_invalid",
                            f"plugin_fields.{plugin_id}.{field_key}[{index}] 必须是字符串。",
                        )
                    text = item.strip()
                    if not text:
                        continue
                    if len(text) > PLUGIN_BLUEPRINT_LIST_ITEM_MAX:
                        raise BlueprintValidationError(
                            "plugin_fields_invalid",
                            f"plugin_fields.{plugin_id}.{field_key}[{index}] 过长（≤{PLUGIN_BLUEPRINT_LIST_ITEM_MAX}）。",
                        )
                    items.append(text)
                if items:
                    fields[field_key] = items
            else:
                raise BlueprintValidationError(
                    "plugin_fields_invalid",
                    f"plugin_fields.{plugin_id}.{field_key} 只能是标量或短字符串列表。",
                )
        if fields:
            cleaned[plugin_id] = fields
    return cleaned


def normalize_chapter_content(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    if raw is None:
        raise BlueprintValidationError("content_required", "章节蓝图内容不能为空。")
    if not isinstance(raw, Mapping):
        raise BlueprintValidationError("content_invalid", "章节蓝图内容必须是对象。")
    content: dict[str, Any] = {
        "kind": "chapter",
        "title": _text(raw.get("title"), "title", limit=TITLE_MAX),
        "purpose": _text(raw.get("purpose"), "purpose"),
        "goals": _id_texts(raw.get("goals"), "goals", count_max=GOALS_MAX),
        "direction": _text(raw.get("direction"), "direction"),
        "outline": _id_texts(raw.get("outline"), "outline", count_max=OUTLINE_MAX),
        "conflict_and_emotion": _text(raw.get("conflict_and_emotion"), "conflict_and_emotion"),
        "author_notes": _text(raw.get("author_notes"), "author_notes"),
    }
    pov = raw.get("pov_entity_id")
    content["pov_entity_id"] = None if pov in (None, "") else _identifier(pov, "pov_entity_id")
    content["participant_entity_ids"] = [
        _identifier(item, f"participant_entity_ids[{index}]")
        for index, item in enumerate(_records(raw.get("participant_entity_ids"), "participant_entity_ids"))
    ]
    # WP-02：明确区分「物理出场」与「提及/回忆/闪回」。为空时不写入，保持旧蓝图哈希不变。
    mentioned_entity_ids = [
        _identifier(item, f"mentioned_entity_ids[{index}]")
        for index, item in enumerate(_records(raw.get("mentioned_entity_ids"), "mentioned_entity_ids"))
    ]
    if mentioned_entity_ids:
        content["mentioned_entity_ids"] = mentioned_entity_ids
    content["references"] = _references(raw.get("references"))
    content["thread_plans"] = _thread_plans(raw.get("thread_plans"))
    if "summary" in raw and raw.get("summary") is not None:
        raw_summary = raw.get("summary")
        if not isinstance(raw_summary, str):
            raise BlueprintValidationError("summary_invalid", "章节摘要必须是字符串。")
        summary = raw_summary.strip()
        if len(summary) > 500:
            raise BlueprintValidationError(
                "summary_too_long",
                f"章节摘要不能超过 500 字（当前 {len(summary)} 字）。",
            )
        content["summary"] = summary
    if raw.get("scene_beats") is not None:
        content["scene_beats"] = normalize_scene_beats(raw.get("scene_beats"))
    if raw.get("continuity") is not None:
        continuity = normalize_chapter_continuity(raw.get("continuity"))
        if continuity:
            content["continuity"] = continuity
    if raw.get("style_override") is not None:
        override = normalize_chapter_style_override(raw.get("style_override"))
        if override:
            content["style_override"] = override
    plugin_fields = _plugin_blueprint_fields(raw.get("plugin_fields"))
    if plugin_fields:
        content["plugin_fields"] = plugin_fields
    return _within_budget(content)


def normalize_content(raw: Mapping[str, Any] | None, scope: Mapping[str, Any]) -> dict[str, Any]:
    if str(scope.get("kind")) == "book":
        if isinstance(raw, Mapping) and "character_voice_cards" in raw:
            raise BlueprintValidationError("voice_cards_moved", "请在人物资料中修改角色声音卡。")
        return normalize_book_content(raw)
    return normalize_chapter_content(raw)


def _within_budget(content: dict[str, Any]) -> dict[str, Any]:
    size = canonical_size(content)
    if size > CONTENT_BYTES_MAX:
        raise BlueprintValidationError(
            "content_too_large",
            f"蓝图内容 {size} 字节超出 {CONTENT_BYTES_MAX} 字节预算；请拆分或精简后重试，内容未被截断。",
        )
    return content


def assert_proposal_budget(content: Mapping[str, Any]) -> None:
    """AI 提案走既有工具参数预算，比人工内容更紧。"""

    size = canonical_size(content)
    if size > PROPOSAL_BYTES_MAX:
        raise BlueprintValidationError(
            "proposal_too_large",
            f"提案 {size} 字节超出 {PROPOSAL_BYTES_MAX} 字节预算；请缩小提案范围。",
        )


# --- fingerprints -------------------------------------------------------------------


def blueprint_content_payload(content: Mapping[str, Any]) -> dict[str, Any]:
    """The projection the content hash covers.

    Only author planning fields, and reference order is significant. Deliberately
    excluded: timestamps, alignment, the adopted pointer and the正文 revision — a
    chapter-body change is not a planning change, and putting either in the hash
    would make every candidate adoption look like an edit to the blueprint.
    """

    return {key: value for key, value in content.items()}


def blueprint_content_hash(content: Mapping[str, Any]) -> str:
    return canonical_hash(blueprint_content_payload(content))


# --- live chapter <-> blueprint ------------------------------------------------------


def chapter_blueprint_projection(
    chapter: Mapping[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compose the author-visible chapter blueprint from the **live** chapter.

    Returns ``(content, diagnostics)``. Goal ids are taken verbatim: an id that is
    already in use elsewhere cannot be reissued, and an invalid legacy entry becomes
    a diagnostic the author can see instead of quietly disappearing from the list an
   审稿 report will be checked against.
    """

    contract = chapter.get("contract")
    contract = contract if isinstance(contract, Mapping) else {}
    diagnostics: list[dict[str, Any]] = []

    raw_goals = contract.get("goals")
    goals: list[dict[str, str]] = []
    if raw_goals is None:
        pass
    elif not isinstance(raw_goals, list):
        diagnostics.append({"code": "invalid_goals", "detail": "contract.goals 不是列表。"})
    else:
        for index, item in enumerate(raw_goals):
            if isinstance(item, Mapping) and isinstance(item.get("text"), str) and item["text"].strip():
                goal_id = item.get("id")
                if isinstance(goal_id, str) and goal_id.strip():
                    goals.append({"id": goal_id, "text": item["text"]})
                else:
                    # 没有稳定 ID 的旧目标：保留文本，但明确标出这条不能当作有效来源。
                    goals.append({"id": f"legacy-goal-{index + 1}", "text": item["text"]})
                    diagnostics.append({
                        "code": "goal_without_id",
                        "index": index,
                        "detail": "旧目标缺少稳定 ID；已按位置生成只读标识，不能作为审稿来源。",
                    })
            else:
                diagnostics.append({
                    "code": "invalid_goal",
                    "index": index,
                    "detail": "旧目标形状无法识别；原数据保留在 contract.goals，未丢弃。",
                })

    blueprint = contract.get("blueprint")
    blueprint = blueprint if isinstance(blueprint, Mapping) else {}
    outline: list[dict[str, str]] = []
    raw_outline = blueprint.get("outline")
    if isinstance(raw_outline, list):
        for index, item in enumerate(raw_outline):
            if isinstance(item, Mapping) and isinstance(item.get("text"), str):
                outline.append({"id": str(item.get("id") or f"beat-{index + 1}"), "text": item["text"]})

    participants = chapter.get("participant_entity_ids")
    participants = participants if isinstance(participants, list) else []
    pov = chapter.get("pov_entity_id")

    # 读取是诊断，不是校验：旧数据里的坏引用/坏规划不能让整章蓝图 500。
    def _tolerant(loader, field: str) -> list[dict[str, str]]:
        try:
            return loader(blueprint.get(field))
        except BlueprintValidationError as exc:
            diagnostics.append({"code": f"invalid_{field}", "detail": exc.message})
            return []

    content: dict[str, Any] = {
        "kind": "chapter",
        "title": str(chapter.get("title") or ""),
        "purpose": str(blueprint.get("purpose") or ""),
        "goals": goals,
        "direction": str(blueprint.get("direction") or ""),
        "outline": outline,
        "conflict_and_emotion": str(blueprint.get("conflict_and_emotion") or ""),
        "author_notes": str(blueprint.get("author_notes") or ""),
        "pov_entity_id": str(pov) if pov else None,
        "participant_entity_ids": [str(item) for item in participants],
        "references": _tolerant(_references, "references"),
        "thread_plans": _tolerant(_thread_plans, "thread_plans"),
    }
    if isinstance(blueprint.get("summary"), str):
        content["summary"] = blueprint["summary"]
    if isinstance(blueprint.get("mentioned_entity_ids"), list):
        try:
            mentioned = [
                _identifier(item, f"mentioned_entity_ids[{index}]")
                for index, item in enumerate(
                    _records(blueprint.get("mentioned_entity_ids"), "mentioned_entity_ids")
                )
            ]
            if mentioned:
                content["mentioned_entity_ids"] = mentioned
        except BlueprintValidationError as exc:
            diagnostics.append({"code": "invalid_mentioned_entity_ids", "detail": exc.message})
    if blueprint.get("scene_beats") is not None:
        try:
            content["scene_beats"] = normalize_scene_beats(blueprint.get("scene_beats"))
        except BlueprintValidationError as exc:
            diagnostics.append({"code": "invalid_scene_beats", "detail": exc.message})
    if blueprint.get("continuity") is not None:
        try:
            continuity = normalize_chapter_continuity(blueprint.get("continuity"))
            if continuity:
                content["continuity"] = continuity
        except BlueprintValidationError as exc:
            diagnostics.append({"code": "invalid_continuity", "detail": exc.message})
    if blueprint.get("plugin_fields") is not None:
        try:
            plugin_fields = _plugin_blueprint_fields(blueprint.get("plugin_fields"))
            if plugin_fields:
                content["plugin_fields"] = plugin_fields
        except BlueprintValidationError as exc:
            diagnostics.append({"code": "invalid_plugin_fields", "detail": exc.message})
    return content, diagnostics


def chapter_adopted_revision_id(chapter: Mapping[str, Any]) -> str | None:
    contract = chapter.get("contract")
    contract = contract if isinstance(contract, Mapping) else {}
    blueprint = contract.get("blueprint")
    blueprint = blueprint if isinstance(blueprint, Mapping) else {}
    value = blueprint.get("adopted_revision_id")
    return value if isinstance(value, str) and value else None


def chapter_contract_patch(content: Mapping[str, Any]) -> dict[str, Any]:
    """The contract half of an adoption: goals + the planning block, nothing else."""

    blueprint_block: dict[str, Any] = {
        "schema_version": BLUEPRINT_SCHEMA_VERSION,
        "purpose": content.get("purpose", ""),
        "direction": content.get("direction", ""),
        "outline": [dict(beat) for beat in content.get("outline", [])],
        "conflict_and_emotion": content.get("conflict_and_emotion", ""),
        "author_notes": content.get("author_notes", ""),
        "references": [dict(reference) for reference in content.get("references", [])],
        "thread_plans": [dict(plan) for plan in content.get("thread_plans", [])],
    }
    if "scene_beats" in content:
        blueprint_block["scene_beats"] = [dict(beat) for beat in content.get("scene_beats", [])]
    if "continuity" in content and content.get("continuity"):
        continuity = normalize_chapter_continuity(content.get("continuity"))
        if continuity:
            blueprint_block["continuity"] = continuity
    mentioned = content.get("mentioned_entity_ids")
    if isinstance(mentioned, list) and mentioned:
        blueprint_block["mentioned_entity_ids"] = [str(item) for item in mentioned]
    plugin_fields = content.get("plugin_fields")
    if isinstance(plugin_fields, Mapping):
        cleaned_plugin_fields = _plugin_blueprint_fields(plugin_fields)
        if cleaned_plugin_fields:
            blueprint_block["plugin_fields"] = cleaned_plugin_fields
    patch: dict[str, Any] = {
        "goals": [dict(goal) for goal in content.get("goals", [])],
        "blueprint": blueprint_block,
    }
    if "summary" in content and content.get("summary") is not None:
        summary = str(content.get("summary") or "").strip()
        if len(summary) > 500:
            raise BlueprintValidationError(
                "summary_too_long",
                f"章节摘要不能超过 500 字（当前 {len(summary)} 字）。",
            )
        patch["summary"] = summary
        # Keep the planning summary in the planning block. The prose summary
        # (contract.summary) has its own author approval and revision checks.
        blueprint_block["summary"] = summary
    return patch


def chapter_metadata_fields(content: Mapping[str, Any]) -> dict[str, Any]:
    """The chapter columns a chapter-blueprint adoption updates (`title`/POV/participants)."""

    title = str(content.get("title") or "").strip()
    pov = content.get("pov_entity_id")
    participants = content.get("participant_entity_ids")
    return {
        "pov_entity_id": str(pov) if pov else None,
        "participant_entity_ids": [str(item) for item in participants] if isinstance(participants, list) else [],
        **({"title": title} if title else {}),
    }


def with_adopted_revision_id(content: Mapping[str, Any], revision_id: str) -> dict[str, Any]:
    """Fold the adopted pointer into the contract block (chapter blueprints only)."""

    patch = chapter_contract_patch(content)
    patch["blueprint"]["adopted_revision_id"] = revision_id
    return patch


# --- versioned cursors -----------------------------------------------------------------
#
# A cursor is an opaque, versioned, project-scoped anchor. It carries a fingerprint of the
# whole list as it was when the cursor was minted: if anything in the list moved (a chapter
# renamed, a draft saved, a revision adopted), paging on would silently skip or repeat rows,
# so the service answers 409 instead. `v` makes the format self-describing; a cursor from an
# older format is refused as invalid rather than misread.

CURSOR_VERSION = 1


def list_fingerprint(payload: Any) -> str:
    """Stable fingerprint of the list a cursor was minted against."""

    return canonical_hash({"v": CURSOR_VERSION, "list": payload})


def encode_cursor(payload: Mapping[str, Any]) -> str:
    import base64

    raw = canonical_json_bytes({"v": CURSOR_VERSION, **payload})
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: Any) -> dict[str, Any]:
    import base64

    if not cursor:
        raise BlueprintValidationError("cursor_invalid", "游标为空。")
    try:
        padded = str(cursor) + "=" * (-len(str(cursor)) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - any malformed cursor is the same refusal
        raise BlueprintValidationError("cursor_invalid", "游标无法解析。") from exc
    if not isinstance(payload, Mapping) or payload.get("v") != CURSOR_VERSION:
        raise BlueprintValidationError("cursor_invalid", "游标版本不受支持。")
    return dict(payload)


def assert_cursor_list(cursor_payload: Mapping[str, Any], *, project_id: str, scope_key: str,
                       fingerprint: str) -> None:
    """Refuse a cursor whose project/scope/list moved under it."""

    if str(cursor_payload.get("p")) != project_id or str(cursor_payload.get("s")) != scope_key:
        raise BlueprintValidationError("cursor_invalid", "游标不属于当前项目或作用域。")
    if str(cursor_payload.get("fp")) != fingerprint:
        raise BlueprintCursorStale()
