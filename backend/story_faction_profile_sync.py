"""Markdown synchronization for faction profiles."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .story_faction_profile_markdown import is_faction_profile_field
from .story_faction_profile_rules import normalize_faction_profile
from .story_profile_sync import ProfileSync


def _sync(store: Any) -> ProfileSync:
    return ProfileSync(
        store=store,
        kinds=("faction",),
        module="entities",
        normalize=normalize_faction_profile,
        read=store.get_faction_profile,
        write=store.update_faction_profile,
        is_owned_field=is_faction_profile_field,
    )


def apply_markdown_faction_profile(store: Any, entity_id: str, profile: Any) -> bool:
    return _sync(store).apply_markdown(entity_id, profile)


def update_story_faction_profile_record(
    notes_root: str | Path, store: Any, entity_id: str, profile: Any, *, expected_revision_id: str | None
) -> dict[str, Any]:
    return _sync(store).update_record(notes_root, entity_id, profile, expected_revision_id=expected_revision_id)
