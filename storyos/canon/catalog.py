"""Versioned entity and relationship vocabularies for Story Settings.

The catalog is intentionally data-oriented.  API consumers can render the
same labels and constraints without inventing a second vocabulary in the UI.
Legacy relation labels remain registered so existing Beta projects keep their
meaning while new Story Settings records use stable IDs.
"""

from __future__ import annotations


ENTITY_TYPE_DEFINITIONS = {
    "character": {"label": "人物", "group": "story"},
    "faction": {"label": "势力", "group": "world"},
    "organization": {"label": "组织", "group": "world"},
    "location": {"label": "地点", "group": "world"},
    "item": {"label": "物件", "group": "world"},
    "event": {"label": "事件", "group": "story"},
    "thread": {"label": "伏笔", "group": "story"},
    "world_rule": {"label": "世界规则", "group": "world"},
    "term": {"label": "术语", "group": "world"},
}

_PERSON = ("character",)
_GROUP = ("faction", "organization")
_ANY = tuple(ENTITY_TYPE_DEFINITIONS)


RELATION_TYPE_DEFINITIONS = {
    "romantic": {"label": "恋爱", "direction": "symmetric", "from_types": _PERSON, "to_types": _PERSON},
    "spouse": {"label": "夫妻", "direction": "symmetric", "from_types": _PERSON, "to_types": _PERSON},
    "engaged": {"label": "订婚", "direction": "symmetric", "from_types": _PERSON, "to_types": _PERSON},
    "ex_spouse": {"label": "前任夫妻", "direction": "symmetric", "from_types": _PERSON, "to_types": _PERSON},
    "parent_child": {"label": "亲子", "direction": "directed", "from_types": _PERSON, "to_types": _PERSON},
    "siblings": {"label": "兄弟姐妹", "direction": "symmetric", "from_types": _PERSON, "to_types": _PERSON},
    "friend": {"label": "朋友", "direction": "symmetric", "from_types": _PERSON, "to_types": _PERSON},
    "rival": {"label": "对手/敌对", "direction": "directed", "from_types": _PERSON, "to_types": _PERSON},
    "mentor": {"label": "师徒/指导", "direction": "directed", "from_types": _PERSON, "to_types": _PERSON},
    "colleague": {"label": "同事/上下级", "direction": "directed", "from_types": _PERSON, "to_types": _PERSON},
    "secret_affair": {"label": "秘密关系", "direction": "symmetric", "from_types": _PERSON, "to_types": _PERSON, "default_visibility": "private"},
    "member_of": {"label": "成员", "direction": "directed", "from_types": _PERSON, "to_types": _GROUP},
    "leader_of": {"label": "领导", "direction": "directed", "from_types": _PERSON, "to_types": _GROUP},
    "representative_of": {"label": "代表", "direction": "directed", "from_types": _PERSON, "to_types": _GROUP},
    "employed_by": {"label": "雇佣", "direction": "directed", "from_types": _PERSON, "to_types": _GROUP},
    "allied_with": {"label": "盟友", "direction": "symmetric", "from_types": _ANY, "to_types": _ANY},
    "hostile_to": {"label": "敌对", "direction": "directed", "from_types": _ANY, "to_types": _ANY},
    "informant_of": {"label": "线人", "direction": "directed", "from_types": _PERSON, "to_types": _GROUP},
    "former_member_of": {"label": "前成员", "direction": "directed", "from_types": _PERSON, "to_types": _GROUP},
    "target_of": {"label": "目标对象", "direction": "directed", "from_types": _PERSON, "to_types": _GROUP},
    # Existing Beta imports and fixtures use these labels.  Keeping them in
    # the versioned catalog lets the migration remain lossless.
    "returns": {"label": "返回", "direction": "directed", "from_types": _ANY, "to_types": _ANY, "legacy": True},
    "suspects": {"label": "怀疑", "direction": "directed", "from_types": _ANY, "to_types": _ANY, "legacy": True},
    "怀疑": {"label": "怀疑", "direction": "directed", "from_types": _ANY, "to_types": _ANY, "legacy": True},
    "相关": {"label": "相关", "direction": "directed", "from_types": _ANY, "to_types": _ANY, "legacy": True},
    "指向": {"label": "指向", "direction": "directed", "from_types": _ANY, "to_types": _ANY, "legacy": True},
    "效忠": {"label": "效忠", "direction": "directed", "from_types": _ANY, "to_types": _ANY, "legacy": True},
    "同盟": {"label": "同盟", "direction": "symmetric", "from_types": _ANY, "to_types": _ANY, "legacy": True},
}

ENTITY_TYPES = frozenset(ENTITY_TYPE_DEFINITIONS)
RELATION_TYPES = frozenset(RELATION_TYPE_DEFINITIONS)


def entity_type_catalog() -> list[dict[str, str]]:
    return [{"id": key, **value} for key, value in ENTITY_TYPE_DEFINITIONS.items()]


def relation_type_catalog() -> list[dict[str, object]]:
    return [{"id": key, **value} for key, value in RELATION_TYPE_DEFINITIONS.items()]


def relation_definition(relation_type: str) -> dict[str, object] | None:
    return RELATION_TYPE_DEFINITIONS.get(relation_type)
