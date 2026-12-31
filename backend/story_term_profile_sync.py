"""Markdown synchronization for term profiles."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .story_term_profile_markdown import is_term_profile_field
from .story_term_profile_rules import normalize_term_profile
from .story_profile_sync import ProfileSync


def _sync(store: Any) -> ProfileSync:
    return ProfileSync(
        store=store,
        kinds=("term",),
        module="world",
        normalize=normalize_term_profile,
        read=store.get_term_profile,
        write=store.update_term_profile,
        is_owned_field=is_term_profile_field,
    )


def apply_markdown_term_profile(store: Any, entity_id: str, profile: Any) -> bool:
    return _sync(store).apply_markdown(entity_id, profile)


def update_story_term_profile_record(
    notes_root: str | Path, store: Any, entity_id: str, profile: Any, *, expected_revision_id: str | None
) -> dict[str, Any]:
    return _sync(store).update_record(notes_root, entity_id, profile, expected_revision_id=expected_revision_id)
