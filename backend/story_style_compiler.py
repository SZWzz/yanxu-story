"""Compilable style engine, deterministic signal scanner & sample analyzer.

Turns book-level ``style_profile``, optional chapter ``style_override``, active
scene type, voice exemplars, and author contrast pairs into compact prompt
instructions while providing deterministic prose metrics and signal scans for
Agent self-checks and continuity reviews.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from statistics import median
from typing import Any, Iterable, Mapping

from .context_builder import estimate_context_tokens
from .story_character_profile_rules import VOICE_FIELDS

_SCENE_VOICE_LIMIT = 6

POV_DISTANCE_GUIDANCE: dict[str, str] = {
    "close_third": "贴身第三人称限知：仅写当前视角人物直接感知、推断或说出口的内容，禁止转写他人未出口心理。",
    "first_person": "第一人称限知：严格以“我”的感官与当场判断推进，不用上帝视角剧透他人算计。",
    "omniscient": "节制全知视角：切换焦点前须有明确段落过渡，同一段内不频繁跳视角。",
}

SENTENCE_RHYTHM_GUIDANCE: dict[str, str] = {
    "action_short": "短句动作推动：用具体动作与物理后果替代情绪形容词，少用长串修饰定语。",
    "balanced": "张弛交替：冲突节点用短句收紧，过渡与观察用长短错落句承接。",
    "atmospheric_long": "氛围细描：放慢节奏，优先环境细节、光线声音与时间流逝质感。",
    "dialogue_driven": "对白主导：高密度交锋，少插大段旁白解释，靠话锋与停顿推进。",
}

SCENE_STYLE_PRESETS: dict[str, tuple[str, str]] = {
    "confrontation": (
        "对峙戏",
        "对话不直给动机，用动作、停顿与顾左右而言他体现博弈与压迫感；守住各人信息边界。",
    ),
    "action": (
        "打斗/突围",
        "短句动词推动作，一招换一口气；删掉“突然/猛然/不知为何”等虚词，先落感官后果再写反应。",
    ),
    "daily": (
        "日常/过渡",
        "保留普通生活纹理与真实摩擦，不强行上价值或硬拐主线；对白贴近人物身份口癖。",
    ),
    "investigation": (
        "探案/查验",
        "线索先给物证或反常细节，再让在场角色按各自认知推断，不越界直接读心或全知破案。",
    ),
    "general": (
        "常规叙事",
        "保持具体动作与克制白描，禁止总结性升华尾句与情绪贴标签。",
    ),
}

ANTI_AI_PHRASE_TIERS: dict[str, tuple[str, ...]] = {
    "off": (),
    "standard": (
        "不禁",
        "仿佛",
        "空气仿佛凝固",
        "总而言之",
        "深吸一口气",
        "心中五味杂陈",
    ),
    "strict": (
        "不禁",
        "仿佛",
        "空气仿佛凝固",
        "总而言之",
        "深吸一口气",
        "心中五味杂陈",
        "嘴角勾起一抹",
        "眼中闪过一丝",
        "令人意外的是",
        "值得注意的是",
        "在这一刻",
    ),
}

TRANSITION_SIGNAL_TERMS: tuple[str, ...] = (
    "值得注意的是",
    "不可否认",
    "毋庸置疑",
    "总而言之",
    "综上所述",
    "在这个过程中",
    "从某种意义上说",
)
SOFTENER_SIGNAL_TERMS: tuple[str, ...] = ("似乎", "仿佛", "某种", "一种", "难以言喻", "莫名", "隐隐")
ACTION_ADVERB_SIGNAL_TERMS: tuple[str, ...] = ("缓缓", "微微", "轻轻", "不禁", "下意识", "忍不住", "悄然")

_SCENE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("action", ("打斗", "搏杀", "刺杀", "突围", "追逃", "交手", "厮杀", "火拼", "action")),
    ("confrontation", ("对峙", "试探", "摊牌", "逼问", "交锋", "对质", "谈判", "confrontation")),
    ("investigation", ("线索", "查验", "审讯", "账册", "验尸", "排查", "追踪", "investigation")),
    ("daily", ("日常", "休整", "闲谈", "安顿", "集市", "饭局", "daily")),
)

_SENTENCE_SPLIT_RE = re.compile(
    r'[。！？!?]+[”"’\']*|\.{3,}[”"’\']*|\.{1}[”"’\']*|…+[”"’\']*|\n'
)
_DIALOGUE_SPAN_RE = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"]*\"")
_NUMBER_TERM_RE = re.compile(r"\d+(?:[.,:/-]\d+)*(?:%|％)?")
_RATIO_RANGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:[~～\-到至]\s*(\d+(?:\.\d+)?))?\s*%?")
_CLOSE_THIRD_PSYCH_RE = re.compile(
    r"(?:他|她|对方|[一-龥]{1,4})(?:心中|心里|心底|内心|暗想|暗自思忖|暗道)(?:明白|知道|觉得|认为|盘算|决定)"
)


def _classify_scene_keywords(text: str | None) -> str | None:
    haystack = str(text or "").strip().lower()
    if not haystack:
        return None
    for scene_key, keywords in _SCENE_KEYWORDS:
        if any(keyword in haystack for keyword in keywords):
            return scene_key
    return None


def infer_scene_type_from_text(
    text: str | None,
    *,
    default_scene: str = "general",
) -> str:
    """Classify the requested scene subset deterministically from author/chapter text."""

    normalized_default = str(default_scene or "general").strip().lower()
    if normalized_default not in SCENE_STYLE_PRESETS:
        normalized_default = "general"
    return _classify_scene_keywords(text) or normalized_default


def infer_scene_type_for_chapter(
    text: str | None,
    *,
    chapter_content: Mapping[str, Any] | None = None,
    default_scene: str = "general",
) -> str:
    """Classify scene type using prompt text plus chapter override & scene_beats."""

    chapter = chapter_content if isinstance(chapter_content, Mapping) else {}
    override = chapter.get("style_override") if isinstance(chapter.get("style_override"), Mapping) else {}
    override_scene = str(override.get("default_scene_type") or "").strip().lower()
    fallback = override_scene if override_scene in SCENE_STYLE_PRESETS else default_scene

    prompt_hit = _classify_scene_keywords(text)
    if prompt_hit:
        return prompt_hit

    beat_chunks: list[str] = [
        str(chapter.get("conflict_and_emotion") or ""),
        str(chapter.get("direction") or ""),
    ]
    for beat in chapter.get("scene_beats") or ():
        if isinstance(beat, Mapping):
            beat_chunks.append(str(beat.get("title") or ""))
            beat_chunks.append(str(beat.get("subtext") or ""))
    combined = " ".join(chunk for chunk in beat_chunks if chunk).strip()
    beat_hit = _classify_scene_keywords(combined)
    if beat_hit:
        return beat_hit
    if fallback in SCENE_STYLE_PRESETS:
        return fallback
    return "general"


def _clean_terms(values: Iterable[str], *, limit: int = 64) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        item = str(raw or "").strip()
        if not item or item in seen:
            continue
        seen.add(item)
        result.append(item[:80])
        if len(result) >= limit:
            break
    return result


def _redact_reference_nouns(text: str, nouns: Iterable[str]) -> str:
    cleaned = text
    for noun in sorted({str(n or "").strip() for n in nouns if str(n or "").strip()}, key=len, reverse=True):
        if noun:
            cleaned = cleaned.replace(noun, "[参考专名]")
    return cleaned


def _contrast_pairs_from(profile: Mapping[str, Any]) -> list[dict[str, str]]:
    raw = profile.get("contrast_pairs")
    if not isinstance(raw, list):
        return []
    pairs: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        ai_pattern = str(item.get("ai_pattern") or "").strip()
        preferred = str(item.get("preferred") or "").strip()
        note = str(item.get("note") or "").strip()
        if ai_pattern and preferred:
            pairs.append({
                "ai_pattern": ai_pattern,
                "preferred": preferred,
                **({"note": note} if note else {}),
            })
        if len(pairs) >= 12:
            break
    return pairs


def chapter_voice_ids(chapter: Mapping[str, Any]) -> list[str]:
    """POV first, then actual participants. A mention alone cannot supply a speaking role."""
    ordered = [chapter.get("pov_entity_id"), *(chapter.get("participant_entity_ids") or ())]
    return list(dict.fromkeys(str(key).strip() for key in ordered if key and str(key).strip()))


def reader_disclosure_allows(store: Any, active: Mapping[str, Any], kind: str, key: str) -> bool:
    """A reader has no viewer ID, so record_scope alone cannot apply the disclosure axis."""
    if active.get("scope") != "reader":
        return True
    disclosures = store.list_disclosures(record_type=kind, record_id=key)
    if not disclosures:
        return True
    reader = active.get("reader_position_id")
    horizon = (store.get_position(reader) or {}).get("ordinal") if reader else None
    return horizon is not None and any(
        row.get("position_id") and (pos := store.get_position(row["position_id"]))
        and pos.get("ordinal") is not None and pos["ordinal"] <= horizon for row in disclosures
    )


def visible_voice_names(store: Any, active: Mapping[str, Any], ordered_ids: Iterable[str]) -> dict[str, str]:
    """Resolve an ordered allowlist, including names, under the same scope as the chapter read."""
    if active.get("missing_viewer"):
        return {}
    names = {}
    viewer = active.get("viewer_entity_id") or None
    position = active.get("story_position_id") or None
    reader = active.get("reader_position_id") or position
    for key in dict.fromkeys(ordered_ids):
        entity = store.get_entity(key) if key else None
        if not entity or entity["kind"] != "character" or entity["status"] != "active":
            continue
        verdict = store.record_scope(
            record_type="entity", record_id=key, viewer_entity_id=viewer,
            at_position_id=position, reader_position_id=reader,
        )
        if not verdict["allowed"] or not reader_disclosure_allows(store, active, "entity", key):
            continue
        names[key] = str(entity["name"]).strip()
    return names


def resolve_character_voices(
    store: Any, active: Mapping[str, Any], onstage_ids: Iterable[str], *, viewer_id: str = "",
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Read names and the voice fields of visible participants in one project snapshot.

    A viewer outside the scene can supply a POV label, never a speaking role.
    """
    ordered = list(dict.fromkeys(onstage_ids))
    cards: list[dict[str, Any]] = []
    with store.transaction():
        names = visible_voice_names(store, active, [*ordered, viewer_id])
        for key in ordered:
            if key not in names:
                continue
            profile = store.get_character_profile(key)["profile"]
            voice = {field: profile[field] for field in VOICE_FIELDS if profile.get(field)}
            if voice:
                cards.append({"entity_id": key, **voice})
                if len(cards) == _SCENE_VOICE_LIMIT:
                    break
    return names, cards


def select_voice_cards(cards: Iterable[Mapping[str, Any]], ordered_ids: Iterable[str]) -> list[dict[str, Any]]:
    """The six-card limit applies after visibility, deduplication and lookup in chapter order."""
    by_id = {str(row.get("entity_id") or "").strip(): row for row in cards if isinstance(row, Mapping)}
    selected = []
    for key in dict.fromkeys(ordered_ids):
        if key and key in by_id:
            selected.append(dict(by_id[key], entity_id=key))
            if len(selected) == _SCENE_VOICE_LIMIT:
                break
    return selected


def _voice_block(lines: list[str]) -> str:
    """Keep short cards intact, shortening longer cards until the rendered block fits."""
    def render(limit: int) -> str:
        return "[角色声音卡] " + " || ".join(
            line if len(line) <= limit else line[:limit] + "…" for line in lines
        )

    low, high = 0, max(map(len, lines))
    full = render(high)
    if estimate_context_tokens(full) <= 900:
        return full
    while low + 1 < high:
        mid = (low + high) // 2
        if estimate_context_tokens(render(mid)) <= 900:
            low = mid
        else:
            high = mid
    return render(low)


def compile_style_rules(
    book_content: Mapping[str, Any] | None,
    *,
    chapter_content: Mapping[str, Any] | None = None,
    scene_type: str = "general",
    viewer_name: str = "",
    temporary_override: str = "",
    forbidden_proper_nouns: Iterable[str] = (),
    voice_cards: Iterable[Mapping[str, Any]] = (),
    onstage_entity_ids: Iterable[str] | None = None,
    entity_names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Compile a scene-scoped style contract supporting layer overrides, exemplars & contrast pairs."""

    content = book_content if isinstance(book_content, Mapping) else {}
    chapter = chapter_content if isinstance(chapter_content, Mapping) else {}
    profile = content.get("style_profile") if isinstance(content.get("style_profile"), Mapping) else {}
    ch_override = chapter.get("style_override") if isinstance(chapter.get("style_override"), Mapping) else {}

    pov_distance = str(
        ch_override.get("pov_distance") or profile.get("pov_distance") or "unspecified"
    ).strip().lower()
    sentence_rhythm = str(
        ch_override.get("sentence_rhythm") or profile.get("sentence_rhythm") or "unspecified"
    ).strip().lower()
    strictness = str(profile.get("anti_ai_strictness") or "standard").strip().lower()
    if strictness not in ANTI_AI_PHRASE_TIERS:
        strictness = "standard"

    configured_scene = str(
        ch_override.get("default_scene_type") or profile.get("default_scene_type") or "auto"
    ).strip().lower()
    resolved_scene = str(scene_type or "").strip().lower()
    if resolved_scene in {"", "auto"}:
        if chapter:
            resolved_scene = infer_scene_type_for_chapter(
                "",
                chapter_content=chapter,
                default_scene=configured_scene if configured_scene in SCENE_STYLE_PRESETS else "general",
            )
        else:
            resolved_scene = configured_scene if configured_scene in SCENE_STYLE_PRESETS else "general"
    if resolved_scene not in SCENE_STYLE_PRESETS:
        resolved_scene = "general"

    scene_label, scene_guidance = SCENE_STYLE_PRESETS[resolved_scene]
    subset_labels = [scene_label]
    lines: list[str] = []

    if pov_distance in POV_DISTANCE_GUIDANCE:
        viewer_prefix = f"POV:{viewer_name.strip()} · " if viewer_name.strip() else ""
        lines.append(f"[{viewer_prefix}{POV_DISTANCE_GUIDANCE[pov_distance]}]")
        subset_labels.append(pov_distance)
    elif viewer_name.strip():
        lines.append(f"[POV:{viewer_name.strip()} · 严守在场感知与认知边界]")

    rhythm_parts: list[str] = []
    if sentence_rhythm in SENTENCE_RHYTHM_GUIDANCE:
        rhythm_parts.append(SENTENCE_RHYTHM_GUIDANCE[sentence_rhythm])
        subset_labels.append(sentence_rhythm)
    ratio_hint = str(
        ch_override.get("dialogue_ratio_hint") or profile.get("dialogue_ratio_hint") or ""
    ).strip()[:40]
    if ratio_hint:
        rhythm_parts.append(f"对话占比参考 {ratio_hint}")
    lines.append(f"[节奏:{scene_label}] {scene_guidance}" + (f" {'; '.join(rhythm_parts)}" if rhythm_parts else ""))

    custom_phrases = _clean_terms(
        profile.get("custom_banned_phrases")
        if isinstance(profile.get("custom_banned_phrases"), (list, tuple))
        else (),
        limit=64,
    )
    active_banned = _clean_terms([*ANTI_AI_PHRASE_TIERS[strictness], *custom_phrases], limit=80)

    iso_profile = content.get("reference_isolation") if isinstance(content.get("reference_isolation"), Mapping) else {}
    combined_forbidden = _clean_terms(
        [
            *list(forbidden_proper_nouns),
            *(iso_profile.get("forbidden_proper_nouns") or ()),
        ]
        if isinstance(iso_profile.get("forbidden_proper_nouns"), (list, tuple))
        else forbidden_proper_nouns,
        limit=128,
    )

    raw_exemplars = profile.get("voice_exemplars") if isinstance(profile.get("voice_exemplars"), list) else []
    exemplars = [
        _redact_reference_nouns(str(ex).strip(), combined_forbidden)[:360]
        for ex in raw_exemplars
        if isinstance(ex, str) and str(ex).strip()
    ][:2]
    if exemplars:
        lines.append("[语感样稿（仅学句长起伏与停顿，严禁照抄人名/情节）] " + " || ".join(exemplars))

    contrast_pairs = _contrast_pairs_from(profile)
    if contrast_pairs:
        pair_lines = [
            f"避免：{pair['ai_pattern']} -> 改用：{pair['preferred']}" + (f"（{pair['note']}）" if pair.get("note") else "")
            for pair in contrast_pairs[:6]
        ]
        lines.append("[纠偏对照] " + "; ".join(pair_lines))

    taboos: list[str] = []
    if active_banned:
        taboos.append("禁用AI套话: " + " / ".join(active_banned))
    if combined_forbidden:
        taboos.append("严禁混入参考专名: " + " / ".join(combined_forbidden))
    if taboos:
        lines.append(f"[禁忌] {'; '.join(taboos)}")

    free_style = str(content.get("style_requirements") or "").strip().replace("\n", " ")
    if free_style:
        sanitized_free = _redact_reference_nouns(free_style, combined_forbidden)
        digest = sanitized_free[:140] + ("…" if len(sanitized_free) > 140 else "")
        lines.append(f"[全书基调] {digest}")

    # Historical book snapshots may still contain retired cards. Only use
    # explicit character profile data, honoring an empty allowlist.
    onstage_ids = chapter_voice_ids(chapter) if onstage_entity_ids is None else onstage_entity_ids
    selected_cards = select_voice_cards(voice_cards, onstage_ids)
    if selected_cards:
        card_lines: list[str] = []
        for card in selected_cards:
            entity_id = str(card.get("entity_id") or "").strip()
            display_name = str((entity_names or {}).get(entity_id) or "").strip() or entity_id
            traits = str(card.get("speech_traits") or "").strip()[:200]
            phrases = [str(item).strip() for item in (card.get("catchphrases") or []) if str(item).strip()][:6]
            taboos = [str(item).strip() for item in (card.get("taboo_phrases") or []) if str(item).strip()][:6]
            parts = [f"角色 {display_name}"]
            if traits:
                parts.append(f"说话习惯：{traits}")
            if phrases:
                parts.append(f"口头禅：{' / '.join(phrases)}")
            if taboos:
                parts.append(f"忌用口头语：{' / '.join(taboos)}")
            if example := str(card.get("dialogue_example") or "").strip()[:300]:
                parts.append(f"典型对白：{example}")
            line = "；".join(parts)
            line = _redact_reference_nouns(line, combined_forbidden)
            card_lines.append(line)
        lines.append(_voice_block(card_lines))

    ch_note = str(ch_override.get("override_note") or "").strip().replace("\n", " ")
    if ch_note:
        lines.append(f"[本章局部调音] {ch_note[:160]}")

    override = str(temporary_override or "").strip().replace("\n", " ")
    if override:
        lines.append(f"[本轮临时调音] {override[:160]}")

    body = "\n".join(lines)
    compiled_text = f'<compiled-style-rules scene="{resolved_scene}" strictness="{strictness}">\n{body}\n</compiled-style-rules>'
    return {
        "compiled_text": compiled_text,
        "scene_type": resolved_scene,
        "scene_label": scene_label,
        "estimated_tokens": estimate_context_tokens(compiled_text),
        "active_banned_phrases": active_banned,
        "forbidden_proper_nouns": combined_forbidden,
        "rule_subset_labels": subset_labels,
        "contrast_pairs": contrast_pairs,
        "exemplar_count": len(exemplars),
        "voice_card_count": len(selected_cards),
    }


def scan_anti_ai_phrases(
    body: str,
    *,
    book_content: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Scan chapter prose deterministically for configured anti-AI clichés."""

    content = book_content if isinstance(book_content, Mapping) else {}
    profile = content.get("style_profile") if isinstance(content.get("style_profile"), Mapping) else {}
    strictness = str(profile.get("anti_ai_strictness") or "standard").strip().lower()
    if strictness == "off":
        return []
    custom = (
        profile.get("custom_banned_phrases")
        if isinstance(profile.get("custom_banned_phrases"), (list, tuple))
        else ()
    )
    phrases = _clean_terms([*ANTI_AI_PHRASE_TIERS.get(strictness, ANTI_AI_PHRASE_TIERS["standard"]), *custom], limit=80)
    if not phrases or not str(body or "").strip():
        return []

    severity = "warning" if strictness == "strict" else "info"
    findings: list[dict[str, Any]] = []
    paragraphs = str(body).splitlines()
    for p_idx, paragraph in enumerate(paragraphs, start=1):
        stripped = paragraph.strip()
        if not stripped or stripped.startswith("#"):
            continue
        hits = [phrase for phrase in phrases if phrase in stripped]
        if not hits:
            continue
        findings.append(
            {
                "rule_id": "style.anti_ai_phrase",
                "severity": severity,
                "message": f"第 {p_idx} 段命中禁用或 AI 腔高频词：{'、'.join(hits)}",
                "source": {
                    "paragraph_index": p_idx,
                    "matched_phrases": hits,
                    "strictness": strictness,
                    "excerpt": stripped[:140],
                },
            }
        )
    return findings


def _non_ws_len(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    cursor = 0
    for match in _SENTENCE_SPLIT_RE.finditer(text):
        end = match.end()
        if end > cursor:
            spans.append((cursor, end))
            cursor = end
    if cursor < len(text):
        spans.append((cursor, len(text)))
    return spans


def _paragraph_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    cursor = 0
    for line in text.split("\n"):
        end = cursor + len(line)
        if line.strip():
            spans.append((cursor, end))
        cursor = end + 1
    return spans


def _term_positions(text: str, term: str) -> list[int]:
    hits: list[int] = []
    start = 0
    while start < len(text):
        idx = text.find(term, start)
        if idx < 0:
            break
        hits.append(idx)
        start = idx + len(term)
    return hits


def compute_prose_metrics(text: str) -> dict[str, Any]:
    """Compute objective, deterministic length, sentence rhythm & dialogue metrics."""

    normalized = str(text or "").replace("\r\n", "\n")
    prose_lines = [line for line in normalized.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    prose_text = "\n".join(prose_lines)
    total_chars = _non_ws_len(prose_text)

    sentence_lengths: list[int] = []
    for start, end in _sentence_spans(prose_text):
        seg = prose_text[start:end].strip()
        if not seg:
            continue
        length = _non_ws_len(seg)
        if length > 0:
            sentence_lengths.append(length)

    short_count = sum(1 for length in sentence_lengths if length <= 18)
    long_count = sum(1 for length in sentence_lengths if length >= 50)
    avg_len = round(sum(sentence_lengths) / len(sentence_lengths), 1) if sentence_lengths else 0.0
    med_len = round(float(median(sentence_lengths)), 1) if sentence_lengths else 0.0
    short_ratio = round(short_count / len(sentence_lengths), 3) if sentence_lengths else 0.0
    long_ratio = round(long_count / len(sentence_lengths), 3) if sentence_lengths else 0.0

    dialogue_chars = sum(_non_ws_len(match.group(0)) for match in _DIALOGUE_SPAN_RE.finditer(prose_text))
    dialogue_ratio = round(min(1.0, dialogue_chars / total_chars), 3) if total_chars > 0 else 0.0

    return {
        "char_count": total_chars,
        "paragraph_count": len(prose_lines),
        "sentence_count": len(sentence_lengths),
        "avg_sentence_chars": avg_len,
        "median_sentence_chars": med_len,
        "short_sentence_ratio": short_ratio,
        "long_sentence_ratio": long_ratio,
        "dialogue_ratio": dialogue_ratio,
    }


def scan_style_signals(
    content: str,
    *,
    max_per_rule: int = 2,
    max_findings: int = 8,
) -> dict[str, Any]:
    """Scan prose deterministically for structural style signals (zero LLM calls).

    Reports statistical evidence only (transition repetition, comma-dense long sentences,
    softener clustering, action-adverb stacking); never decides canon or rewrites prose.
    """

    text = str(content or "").replace("\r\n", "\n")
    findings: list[dict[str, Any]] = []
    counts_by_rule: dict[str, int] = {}

    def _emit(rule_id: str, start: int, end: int, matched_terms: list[str], hits: int, chars: int, commas: int = 0) -> None:
        if len(findings) >= max_findings or counts_by_rule.get(rule_id, 0) >= max_per_rule:
            return
        excerpt = text[start:end].strip()[:160]
        if not excerpt:
            return
        counts_by_rule[rule_id] = counts_by_rule.get(rule_id, 0) + 1
        findings.append({
            "rule_id": rule_id,
            "excerpt": excerpt,
            "from": start,
            "to": min(end, start + len(excerpt)),
            "matched_terms": matched_terms,
            "hits": hits,
            "characters": chars,
            "commas": commas,
        })

    for term in TRANSITION_SIGNAL_TERMS:
        positions = _term_positions(text, term)
        if len(positions) < 2:
            continue
        for pos in positions[1:]:
            _emit("template.transition", pos, min(len(text), pos + len(term) + 48), [term], len(positions), len(term))

    # WP-09: punctuation mixing (quote / ellipsis / dash variants) — objective
    # statistics only, info-level signal evidence, never rewrites prose.
    punctuation_issues: list[tuple[int, int, list[str]]] = []
    body_text = text
    # Mixed quote styles: both Chinese curved quotes and ASCII straight double quotes.
    has_curved_quotes = any(ch in body_text for ch in ("“", "”"))
    has_straight_double = '"' in body_text
    if has_curved_quotes and has_straight_double:
        pos = body_text.find('"')
        punctuation_issues.append((pos, pos + 1, ["curly+straight-quotes"]))
    # Ellipsis forms: "……" vs "..." or "。。。"
    has_cn_ellipsis = "……" in body_text or "…" in body_text
    has_ascii_ellipsis = "..." in body_text
    has_circle_ellipsis = "。。。" in body_text
    if has_cn_ellipsis and (has_ascii_ellipsis or has_circle_ellipsis):
        pos = body_text.find("...") if has_ascii_ellipsis else body_text.find("。。。")
        punctuation_issues.append((pos, pos + 3, ["cn+ascii/circle-ellipsis"]))
    elif has_ascii_ellipsis and has_circle_ellipsis:
        pos = body_text.find("...")
        punctuation_issues.append((pos, pos + 3, ["ascii+circle-ellipsis"]))
    # Dash forms: "——" vs standalone "--" (ignore Markdown horizontal rules and table dividers).
    has_cn_dash = "——" in body_text
    ascii_dash_pos = -1
    if has_cn_dash:
        line_offset = 0
        for line in body_text.split("\n"):
            is_hr = bool(re.match(r"^\s*([-*_])(?:\s*\1){2,}\s*$", line))
            is_table_divider = bool(
                re.match(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$", line)
            )
            if not is_hr and not is_table_divider:
                dash_match = re.search(r"(?<!-)(?<!\|)--(?!-)(?!\|)", line)
                if dash_match is not None:
                    ascii_dash_pos = line_offset + dash_match.start()
                    break
            line_offset += len(line) + 1
    if has_cn_dash and ascii_dash_pos >= 0:
        punctuation_issues.append((ascii_dash_pos, ascii_dash_pos + 2, ["cn+ascii-dash"]))
    for issue_start, issue_end, matched in punctuation_issues:
        if issue_start < 0:
            issue_start = 0
        _emit(
            "punctuation.mixed_quotes_or_ellipsis",
            issue_start,
            min(len(text), issue_end + 48),
            matched,
            len(matched),
            max(1, issue_end - issue_start),
        )

    # WP-09: degeneration.repeated_openings — 3+ consecutive paragraphs sharing the
    # same opening subject/template (first token before punctuation).
    paragraphs = [
        (line_start, line_end, text[line_start:line_end])
        for line_start, line_end in _paragraph_spans(text)
        if not text[line_start:line_end].lstrip().startswith("#")
    ]

    cjk_pronoun_openings = frozenset({"我", "你", "他", "她", "它", "咱"})

    def _opening_subject(paragraph: str) -> str:
        stripped = paragraph.strip()
        if not stripped:
            return ""
        first = stripped[0]
        # Single-char CJK pronouns trigger directly (e.g. consecutive "他……" openings);
        # other CJK openings require a 2-char prefix so unrelated words like
        # "一个 / 一阵 / 一夜" or "不知 / 不过 / 不久" do not false-positive.
        if first in cjk_pronoun_openings:
            return first
        if "\u4e00" <= first <= "\u9fff":
            if len(stripped) >= 2 and "\u4e00" <= stripped[1] <= "\u9fff":
                return stripped[:2]
            return first
        match = re.match(r"^([A-Za-z]{1,8})", stripped)
        return match.group(1) if match else ""

    run: list[tuple[int, int, str]] = []
    opening_runs: list[list[tuple[int, int, str]]] = []
    previous_subject = ""
    for para_start, para_end, para_text in paragraphs:
        subject = _opening_subject(para_text)
        if subject and subject == previous_subject:
            run.append((para_start, para_end, subject))
        else:
            if len(run) >= 3:
                opening_runs.append(list(run))
            run = [(para_start, para_end, subject)] if subject else []
            previous_subject = subject
    if len(run) >= 3:
        opening_runs.append(list(run))
    for opening_run in opening_runs:
        subject = opening_run[0][2]
        _emit(
            "degeneration.repeated_openings",
            opening_run[0][0],
            opening_run[-1][1],
            [subject],
            len(opening_run),
            len(opening_run),
        )

    for start, end in _sentence_spans(text):
        sentence = text[start:end]
        if sentence.lstrip().startswith("#"):
            continue
        chars = _non_ws_len(sentence)
        if chars < 12:
            continue
        commas = len(re.findall(r"[,，]", sentence))
        if chars >= 80 and commas >= 4:
            _emit("rhythm.comma-density", start, end, [], commas, chars, commas)

        for rule_id, terms in (
            ("surface.repeated-softeners", SOFTENER_SIGNAL_TERMS),
            ("surface.action-adverb-stack", ACTION_ADVERB_SIGNAL_TERMS),
        ):
            hits_by_term = [(term, len(_term_positions(sentence, term))) for term in terms]
            matched = [term for term, cnt in hits_by_term if cnt > 0]
            total_hits = sum(cnt for _, cnt in hits_by_term)
            if total_hits >= 3:
                _emit(rule_id, start, end, matched, total_hits, chars, commas)

    return {
        "revision": "style-signals-v1",
        "source_content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "findings": findings,
    }


def _parse_dialogue_ratio_hint(raw_hint: str) -> tuple[float, float] | None:
    clean = str(raw_hint or "").strip()
    if not clean:
        return None
    match = _RATIO_RANGE_RE.search(clean)
    if not match:
        return None
    low = float(match.group(1))
    high = float(match.group(2)) if match.group(2) else low
    if low > 1.0 or high > 1.0:
        low /= 100.0
        high /= 100.0
    if match.group(2) is None:
        low = max(0.0, low - 0.15)
        high = min(1.0, high + 0.15)
    return (min(low, high), max(low, high))


def check_prose_style(
    body: str,
    *,
    book_content: Mapping[str, Any] | None = None,
    chapter_content: Mapping[str, Any] | None = None,
    scene_type: str = "auto",
    protected_terms: Iterable[str] = (),
) -> dict[str, Any]:
    """Run comprehensive deterministic style check: clichés, isolation leaks, signals, metrics & anchors."""

    from .story_analysis_import import scan_reference_proper_noun_leaks

    content = book_content if isinstance(book_content, Mapping) else {}
    chapter = chapter_content if isinstance(chapter_content, Mapping) else {}
    profile = content.get("style_profile") if isinstance(content.get("style_profile"), Mapping) else {}
    ch_override = chapter.get("style_override") if isinstance(chapter.get("style_override"), Mapping) else {}

    metrics = compute_prose_metrics(body)
    anti_ai_hits = scan_anti_ai_phrases(body, book_content=content)
    raw_leaks = scan_reference_proper_noun_leaks(body, book_content=content)
    reference_noun_leaks = [
        {
            "noun": item.get("source", {}).get("matched_noun", ""),
            "paragraph_index": item.get("source", {}).get("paragraph_index"),
            "replacement": item.get("source", {}).get("suggested_replacement") or "",
            "message": item.get("message", ""),
        }
        for item in raw_leaks
    ]
    signal_scan = scan_style_signals(body)

    rhythm = str(ch_override.get("sentence_rhythm") or profile.get("sentence_rhythm") or "unspecified").strip().lower()
    pov_distance = str(ch_override.get("pov_distance") or profile.get("pov_distance") or "unspecified").strip().lower()
    ratio_hint = str(ch_override.get("dialogue_ratio_hint") or profile.get("dialogue_ratio_hint") or "").strip()

    alignment_notes: list[str] = []
    target_range = _parse_dialogue_ratio_hint(ratio_hint)
    if target_range is not None and metrics["char_count"] >= 40:
        low, high = target_range
        actual = metrics["dialogue_ratio"]
        if actual < low:
            alignment_notes.append(
                f"实测对话占比约 {round(actual * 100)}%，低于目标区间 {round(low * 100)}~{round(high * 100)}%，可适当增加人物交锋对白。"
            )
        elif actual > high:
            alignment_notes.append(
                f"实测对话占比约 {round(actual * 100)}%，高于目标区间 {round(low * 100)}~{round(high * 100)}%，可补足动作与环境后果描写。"
            )

    if rhythm == "action_short" and metrics["sentence_count"] >= 3 and metrics["avg_sentence_chars"] > 34:
        alignment_notes.append(
            f"当前平均句长 {metrics['avg_sentence_chars']} 字，对「短句动作推动」偏长，建议拆短从句、少用连贯修饰。"
        )
    elif rhythm == "atmospheric_long" and metrics["sentence_count"] >= 3 and metrics["short_sentence_ratio"] > 0.75:
        alignment_notes.append(
            f"当前短句占比达 {round(metrics['short_sentence_ratio'] * 100)}%，对「氛围细描」偏碎，可适当合并感官描写。"
        )
    elif rhythm == "dialogue_driven" and metrics["char_count"] >= 40 and metrics["dialogue_ratio"] < 0.25:
        alignment_notes.append(
            f"当前对话占比约 {round(metrics['dialogue_ratio'] * 100)}%，偏离「对白主导」定位。"
        )

    pov_risk_excerpts: list[str] = []
    if pov_distance in {"close_third", "first_person"}:
        for line in str(body or "").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if _CLOSE_THIRD_PSYCH_RE.search(stripped):
                pov_risk_excerpts.append(stripped[:120])
                if len(pov_risk_excerpts) >= 3:
                    break
        if pov_risk_excerpts:
            alignment_notes.append("检测到疑似直接写他人内心想法的句段，限知视角下建议改写为动作/神态/语气推断。")

    resolved_scene = scene_type
    if resolved_scene in {"", "auto"}:
        resolved_scene = infer_scene_type_for_chapter("", chapter_content=chapter, default_scene="general")

    numbers = _NUMBER_TERM_RE.findall(str(body or ""))
    merged_protected = _clean_terms([*list(protected_terms), *numbers], limit=64)

    return {
        "scene_type": resolved_scene,
        "metrics": metrics,
        "target_dialogue_ratio_range": (
            {"min": target_range[0], "max": target_range[1]} if target_range is not None else None
        ),
        "anti_ai_hits": anti_ai_hits,
        "reference_noun_leaks": reference_noun_leaks,
        "signals": signal_scan["findings"],
        "pov_risk_excerpts": pov_risk_excerpts,
        "alignment_notes": alignment_notes,
        "protected_terms": merged_protected,
    }


def analyze_style_sample(sample_text: str) -> dict[str, Any]:
    """Extract objective rhythmic & dialogue traits from a sample text and suggest a style profile patch."""

    text = str(sample_text or "").strip()
    metrics = compute_prose_metrics(text)
    signal_scan = scan_style_signals(text)

    if metrics["dialogue_ratio"] >= 0.45:
        rhythm = "dialogue_driven"
    elif metrics["avg_sentence_chars"] <= 24 or metrics["short_sentence_ratio"] >= 0.6:
        rhythm = "action_short"
    elif metrics["avg_sentence_chars"] >= 42 or metrics["long_sentence_ratio"] >= 0.3:
        rhythm = "atmospheric_long"
    else:
        rhythm = "balanced"

    pct = round(metrics["dialogue_ratio"] * 100)
    low_pct = max(0, pct - 10)
    high_pct = min(100, pct + 10)
    dialogue_hint = f"{low_pct}~{high_pct}%"

    paragraphs = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    exemplar_excerpt = ""
    for para in paragraphs:
        candidate = f"{exemplar_excerpt}\n{para}".strip() if exemplar_excerpt else para
        if len(candidate) > 300:
            if not exemplar_excerpt:
                exemplar_excerpt = para[:300]
            break
        exemplar_excerpt = candidate

    return {
        "metrics": metrics,
        "signals": signal_scan["findings"],
        "suggested_style_profile": {
            "sentence_rhythm": rhythm,
            "dialogue_ratio_hint": dialogue_hint,
            **({"voice_exemplars": [exemplar_excerpt]} if exemplar_excerpt else {}),
        },
        "exemplar_excerpt": exemplar_excerpt,
    }
