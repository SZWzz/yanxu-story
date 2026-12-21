"""Small, non-authoritative routing metadata for progressively loaded Skills."""

from __future__ import annotations

import re
from typing import Any


SKILL_CATEGORY_DEFINITIONS = {
    "story-planning": "章节蓝图、剧情结构、目标与推进计划",
    "story-writing": "中文正文起草、改写、叙事表达与场景写作",
    "story-review": "连贯性、事实一致性、逻辑、校对与文稿质量审阅",
    "research": "外部资料检索、事实核查与来源整理",
    "story-import": "旧稿重建、资料导入与来源核对",
    "story-cover": "封面美术方向、排版与绘图提示词",
    "workspace": "项目文件、代码、文档与本地工作区操作",
    "general": "跨领域通用任务，无法明确归入其他分类",
}
SKILL_CATEGORIES = tuple(SKILL_CATEGORY_DEFINITIONS)
SKILL_UNCLASSIFIED_DESCRIPTION = "尚未归类；没有足够的路由信息"
_CATEGORY_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SKILL_ROUTING_SIDECAR = ".storyide-routing.json"
MAX_SKILL_ROUTING_CUES = 6
MAX_SKILL_ROUTING_CUE_CHARS = 240
MAX_SKILL_CATEGORY_CHARS = 48


def normalize_category_id(value: Any, *, allow_unclassified: bool = False) -> str:
    category = str(value or "").strip().lower()
    if len(category) > MAX_SKILL_CATEGORY_CHARS or not _CATEGORY_ID_RE.fullmatch(category):
        raise ValueError("category must be a short lowercase kebab-case identifier")
    if category == "unclassified" and not allow_unclassified:
        raise ValueError("installed Skills must use a defined category")
    return category


def normalize_skill_routing(
    category: Any,
    category_description: Any,
    when_to_use: Any,
    avoid_when: Any,
    *,
    allow_unclassified: bool = False,
) -> dict[str, Any]:
    """Validate bounded install-time classification supplied by the installing Agent."""

    normalized_category = normalize_category_id(category, allow_unclassified=allow_unclassified)
    supplied_description = " ".join(str(category_description or "").split())
    if normalized_category in SKILL_CATEGORY_DEFINITIONS:
        canonical_description = SKILL_CATEGORY_DEFINITIONS[normalized_category]
        if supplied_description and supplied_description != canonical_description:
            raise ValueError("built-in Skill category descriptions cannot be changed")
        normalized_description = canonical_description
    elif normalized_category == "unclassified" and allow_unclassified:
        normalized_description = SKILL_UNCLASSIFIED_DESCRIPTION
    else:
        if not supplied_description or len(supplied_description) > 240:
            raise ValueError("a new Skill category needs a concise definition")
        normalized_description = supplied_description

    def cues(value: Any, *, required: bool) -> list[str]:
        if not isinstance(value, (list, tuple)):
            raise ValueError("Skill routing cues must be a list")
        if len(value) > MAX_SKILL_ROUTING_CUES:
            raise ValueError("too many Skill routing cues")
        result: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError("Skill routing cues must be text")
            text = " ".join(item.split())
            if not text:
                raise ValueError("Skill routing cues cannot be empty")
            if len(text) > MAX_SKILL_ROUTING_CUE_CHARS:
                raise ValueError("Skill routing cue is too long")
            if text not in result:
                result.append(text)
        if required and not result:
            raise ValueError("when_to_use must include at least one routing cue")
        return result

    return {
        "category": normalized_category,
        "category_description": normalized_description,
        "when_to_use": cues(
            when_to_use,
            required=not (allow_unclassified and normalized_category == "unclassified"),
        ),
        "avoid_when": cues(avoid_when, required=False),
    }
