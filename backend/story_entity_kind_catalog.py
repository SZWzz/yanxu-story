"""Author-facing classifications for persisted story entity kinds."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

from .story_state_base import ENTITY_KINDS

EntityCreationMode = Literal["entity", "specialized", "legacy_alias", "legacy"]


@dataclass(frozen=True, slots=True)
class EntityKindDefinition:
    id: str
    label: str
    creation_mode: EntityCreationMode
    canonical_kind: str | None


_DEFINITIONS = (
    # AM09：普通资料由作者类型服务创建（AM10 起），旧 POST entities 不放行。
    EntityKindDefinition("generic", "普通资料", "specialized", "generic"),
    EntityKindDefinition("world", "世界", "entity", "world"),
    EntityKindDefinition("character", "人物", "entity", "character"),
    EntityKindDefinition("organization", "组织", "entity", "organization"),
    EntityKindDefinition("faction", "势力", "entity", "faction"),
    EntityKindDefinition("place", "地点", "entity", "place"),
    EntityKindDefinition("location", "地点", "legacy_alias", "place"),
    EntityKindDefinition("term", "术语", "entity", "term"),
    EntityKindDefinition("world_rule", "世界规则", "entity", "world_rule"),
    EntityKindDefinition("object", "物件", "entity", "object"),
    EntityKindDefinition("item", "物件", "legacy_alias", "object"),
    EntityKindDefinition("event", "事件", "specialized", None),
    EntityKindDefinition("thread", "故事线", "specialized", None),
    EntityKindDefinition("fact", "事实", "specialized", None),
)

_BY_ID = {definition.id: definition for definition in _DEFINITIONS}


def list_story_entity_type_definitions() -> list[dict[str, str | None]]:
    """Return all persisted kinds with their author-facing creation semantics."""

    if set(_BY_ID) != ENTITY_KINDS:
        raise RuntimeError("story entity kind catalog does not cover persisted kinds")
    return [asdict(_BY_ID[kind]) for kind in sorted(_BY_ID)]


def get_story_entity_kind_definition(kind: str) -> EntityKindDefinition | None:
    return _BY_ID.get(str(kind or "").strip().lower())


def can_create_story_entity(kind: str) -> bool:
    definition = get_story_entity_kind_definition(kind)
    return definition is not None and definition.creation_mode == "entity"
