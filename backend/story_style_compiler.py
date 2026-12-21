"""Compilable style engine & scene-scoped prompt compiler for Yanxu Story.

Turns book-level ``style_profile`` settings, active scene type, and anti-AI
phrase tiers into compact ~100-250 token instructions for Agent turns while
preserving author-level and chapter-level POV boundaries.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .context_builder import estimate_context_tokens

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

_SCENE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("action", ("打斗", "搏杀", "刺杀", "突围", "追逃", "交手", "厮杀", "火拼", "action")),
    ("confrontation", ("对峙", "试探", "摊牌", "逼问", "交锋", "对质", "谈判", "confrontation")),
    ("investigation", ("线索", "查验", "审讯", "账册", "验尸", "排查", "追踪", "investigation")),
    ("daily", ("日常", "休整", "闲谈", "安顿", "集市", "饭局", "daily")),
)


def infer_scene_type_from_text(
    text: str | None,
    *,
    default_scene: str = "general",
) -> str:
    """Classify the requested scene subset deterministically from author/chapter text."""

    normalized_default = str(default_scene or "general").strip().lower()
    if normalized_default not in SCENE_STYLE_PRESETS:
        normalized_default = "general"
    haystack = str(text or "").strip().lower()
    if not haystack:
        return normalized_default
    for scene_key, keywords in _SCENE_KEYWORDS:
        if any(keyword in haystack for keyword in keywords):
            return scene_key
    return normalized_default


def _clean_terms(values: Iterable[str], *, limit: int = 48) -> list[str]:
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


def compile_style_rules(
    book_content: Mapping[str, Any] | None,
    *,
    scene_type: str = "general",
    viewer_name: str = "",
    temporary_override: str = "",
    forbidden_proper_nouns: Iterable[str] = (),
) -> dict[str, Any]:
    """Compile a compact scene-scoped style block (~100-250 tokens)."""

    content = book_content if isinstance(book_content, Mapping) else {}
    profile = content.get("style_profile") if isinstance(content.get("style_profile"), Mapping) else {}
    pov_distance = str(profile.get("pov_distance") or "unspecified").strip().lower()
    sentence_rhythm = str(profile.get("sentence_rhythm") or "unspecified").strip().lower()
    strictness = str(profile.get("anti_ai_strictness") or "standard").strip().lower()
    if strictness not in ANTI_AI_PHRASE_TIERS:
        strictness = "standard"

    configured_scene = str(profile.get("default_scene_type") or "auto").strip().lower()
    resolved_scene = str(scene_type or "").strip().lower()
    if resolved_scene in {"", "auto"}:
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
    ratio_hint = str(profile.get("dialogue_ratio_hint") or "").strip()[:40]
    if ratio_hint:
        rhythm_parts.append(f"对话占比参考 {ratio_hint}")
    lines.append(f"[节奏:{scene_label}] {scene_guidance}" + (f" {'; '.join(rhythm_parts)}" if rhythm_parts else ""))

    custom_phrases = _clean_terms(
        profile.get("custom_banned_phrases")
        if isinstance(profile.get("custom_banned_phrases"), (list, tuple))
        else ()
    )
    active_banned = _clean_terms([*ANTI_AI_PHRASE_TIERS[strictness], *custom_phrases], limit=32)

    iso_profile = content.get("reference_isolation") if isinstance(content.get("reference_isolation"), Mapping) else {}
    combined_forbidden = _clean_terms(
        [
            *list(forbidden_proper_nouns),
            *(iso_profile.get("forbidden_proper_nouns") or ()),
        ]
        if isinstance(iso_profile.get("forbidden_proper_nouns"), (list, tuple))
        else forbidden_proper_nouns,
        limit=24,
    )

    taboos: list[str] = []
    if active_banned:
        taboos.append("禁用AI套话: " + " / ".join(active_banned[:10]))
    if combined_forbidden:
        taboos.append("严禁混入参考专名: " + " / ".join(combined_forbidden[:10]))
    if taboos:
        lines.append(f"[禁忌] {'; '.join(taboos)}")

    free_style = str(content.get("style_requirements") or "").strip().replace("\n", " ")
    if free_style:
        digest = free_style[:140] + ("…" if len(free_style) > 140 else "")
        lines.append(f"[全书基调] {digest}")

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
    phrases = _clean_terms([*ANTI_AI_PHRASE_TIERS.get(strictness, ANTI_AI_PHRASE_TIERS["standard"]), *custom], limit=48)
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
