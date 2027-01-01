"""Book patches bound to the author's selection. Legacy whole-book writes bypass this module."""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from .story_blueprint_rules import (
    BlueprintValidationError,
    assert_proposal_budget,
    blueprint_content_hash,
    normalize_book_content,
    normalize_style_profile,
)
from .story_state_base import StoryProjectNotFound


SECTION_FIELDS = {
    "premise": ("premise",),
    "synopsis": ("synopsis",),
    "themes": ("themes",),
    "notes": ("author_notes",),
    "structure": ("structure",),
    "style": ("style_requirements", "style_profile"),
    "reference": ("reference_isolation",),
}
BOOK_SECTIONS = tuple(SECTION_FIELDS)
COMPOSE_SECTIONS = ("premise", "synopsis", "themes", "structure", "style")
STYLE_FIELDS = {
    "pov_distance", "sentence_rhythm", "default_scene_type", "anti_ai_strictness",
    "dialogue_ratio_hint", "custom_banned_phrases",
}
REFERENCE_FIELDS = {"template_name", "forbidden_proper_nouns", "local_replacement_hints"}
_APPEND_FIELDS = {"custom_banned_phrases", "forbidden_proper_nouns"}
_BINDING_FIELDS = {
    "version", "mode", "sections", "character_ids", "instance", "base_revision_id", "base_content_hash", "characters",
}


def _invalid(message: str) -> BlueprintValidationError:
    return BlueprintValidationError("book_settings_invalid", message)


def _check_selection(sections: Sequence[str], ids: Sequence[str]) -> None:
    if (not isinstance(sections, (tuple, list)) or not sections
            or tuple(sections) != tuple(key for key in BOOK_SECTIONS if key in sections)
            or not isinstance(ids, (tuple, list)) or ids):
        raise _invalid("全书设定范围无效，请重新选择栏目。角色声音卡请到人物资料中修改。")


def _require_fields(value: Any, allowed: set[str]) -> None:
    if not isinstance(value, Mapping) or not value or not set(value).issubset(allowed):
        raise _invalid("只可提交所选栏目的非空改动，请核对字段名称和范围。")


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise _invalid("请提交非空文字，清空字段或删除词条请在蓝图中手工操作。")
    return value


def _merge_fields(existing: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(existing)
    for key, value in patch.items():
        if key in _APPEND_FIELDS:
            if not isinstance(value, list) or not value:
                raise _invalid("请用非空的文字列表补充短语或专名。")
            old = existing.get(key, [])
            additions = dict.fromkeys(_text(item).strip() for item in value)
            result[key] = [*old, *(item for item in additions if item not in old)]
        elif key == "local_replacement_hints":
            if not isinstance(value, Mapping) or not value:
                raise _invalid("替换提示需提供原词和替换文字。")
            hints = {_text(k).strip(): _text(v).strip() for k, v in value.items()}
            if len(hints) != len(value):
                raise _invalid("同一原词只能提供一条替换提示。")
            result[key] = {**existing.get(key, {}), **hints}
        else:
            text = _text(value)
            if (key in ("pov_distance", "sentence_rhythm") and text.strip().lower() == "unspecified"
                    and existing.get(key, "unspecified") != "unspecified"):
                raise _invalid("如需清空已选择的文风参数，请在蓝图中手工操作。")
            result[key] = text
    return result


def merge_book_settings(
    current: Mapping[str, Any], patch: Mapping[str, Any], *, sections: Sequence[str], character_ids: Sequence[str],
) -> dict[str, Any]:
    """Validate raw keys before the global normalizer can supply defaults or drop unrecognized fields."""
    _check_selection(sections, character_ids)
    _require_fields(patch, {key for section in sections for key in SECTION_FIELDS[section]})
    merged = dict(current)
    for key, value in patch.items():
        if key in ("style_profile", "reference_isolation"):
            _require_fields(value, STYLE_FIELDS if key == "style_profile" else REFERENCE_FIELDS)
            merged[key] = _merge_fields(current.get(key, {}), value)
        else:
            merged[key] = _text(value)
    normalized = normalize_book_content(merged)
    if "style_profile" not in current and normalized.get("style_profile") == normalize_style_profile({}):
        normalized.pop("style_profile")
    if normalized == current:
        raise _invalid("本次没有实际变更，请核对后再提交。")
    return normalized


def check_book_instance(store: Any, settings: Mapping[str, Any]) -> None:
    try:
        project = store.get_project(create_if_missing=False)
    except StoryProjectNotFound:
        project = {}
    if (not isinstance(settings, Mapping) or not settings.get("instance")
            or settings["instance"] != project.get("onboarding_instance")):
        raise BlueprintValidationError("blueprint_stale", "作品已变化，请重新选择全书设定。")


def check_book_binding(
    store: Any, current: Mapping[str, Any], settings: Mapping[str, Any],
) -> None:
    check_book_instance(store, settings)
    if (set(settings) != _BINDING_FIELDS or type(settings["version"]) is not int or settings["version"] != 1
            or settings["mode"] not in ("compose", "selected") or not isinstance(settings["sections"], list)
            or not isinstance(settings["character_ids"], list) or not isinstance(settings["characters"], Mapping)):
        raise _invalid("全书设定请求无效，请重新选择。")
    sections, ids = settings["sections"], settings["character_ids"]
    _check_selection(sections, ids)
    if settings["mode"] == "compose" and tuple(sections) != COMPOSE_SECTIONS:
        raise _invalid("拟定全书蓝图时只能补充前提、梗概、主题、结构及基础文风。")
    if (current["project_id"] != store.project_id or current["scope"]["kind"] != "book"
            or current["alignment"] not in ("empty", "adopted")
            or current["adopted_revision_id"] != settings["base_revision_id"]
            or current["content_hash"] != settings["base_content_hash"]):
        raise BlueprintValidationError("blueprint_stale", "全书蓝图已变化，请核对最新版本再拟定设定。")
    if settings["characters"]:
        raise _invalid("请从人物资料拟定角色声音卡。")


def preview_book_settings(
    store: Any, current: Mapping[str, Any], patch: Mapping[str, Any], book_settings: Mapping[str, Any],
) -> dict[str, Any]:
    """Preview and stage share this exact merge and complete-candidate byte budget."""
    check_book_binding(store, current, book_settings)
    result = merge_book_settings(current["content"], patch, sections=book_settings["sections"],
                                 character_ids=book_settings["character_ids"])
    assert_proposal_budget(result)
    return result


def book_settings_summary(
    before: Mapping[str, Any], after: Mapping[str, Any], settings: Mapping[str, Any],
) -> dict[str, Any]:
    """Review metadata describes actual differences. Never copy prose or samples into a receipt."""
    sections = [key for key, fields in SECTION_FIELDS.items() if any(before.get(k) != after.get(k) for k in fields)]
    return {"version": settings["version"], "mode": settings["mode"], "sections": sections, "character_ids": []}


def check_book_settings_draft(store: Any, current: Mapping[str, Any], draft: Mapping[str, Any]) -> None:
    """Recheck the selected fields and edition inside the adoption transaction."""
    source = draft.get("source") or {}
    dependency = draft.get("dependency") or {}
    if "book_settings" not in source and "book_settings" not in dependency:
        return
    if blueprint_content_hash(draft["content"]) != draft["content_hash"]:
        raise BlueprintValidationError("blueprint_stale", "待审稿与暂存内容不一致，请重新核对。")
    check_book_binding(store, current, dependency.get("book_settings"))
