"""Create bounded M01 story datasets in a disposable temporary vault.

This utility never resolves the configured StoryIDE runtime or a user data path.
All files live under TemporaryDirectory and are removed when the command exits.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from backend.story_state import StoryStateStore  # noqa: E402


ENTITY_KINDS = ("character", "place", "organization", "world_rule", "object", "term")


def counts(store: StoryStateStore) -> dict[str, int]:
    return {
        "entities": len(store.list_entities(status=None)),
        "relationships": len(store.list_relationships()),
        "facts": len(store.list_facts()),
        "events": len(store.list_events()),
        "storylines": len(store.list_threads()),
        "cognitions": len(store.list_cognitions()),
    }


def build_typical(store: StoryStateStore) -> None:
    entities = [
        store.create_entity(
            kind=kind,
            name=f"M01 合成资料 {index:02d}",
            summary=f"仅用于 M01 基线的虚构简介 {index:02d}。",
        )
        for index, kind in enumerate(
            ("character", "character", "place", "organization", "world_rule", "object", "term", "faction"),
            start=1,
        )
    ]
    for index in range(4):
        store.create_relationship(
            source_entity_id=entities[index]["id"],
            target_entity_id=entities[index + 1]["id"],
            relation_type="rival",
            evidence=[{"source": "合成章节-01.md", "quote": "只用于临时基线。"}],
        )
    events = [
        store.create_event(
            title=f"M01 合成事件 {index:02d}",
            summary="虚构的已发生或计划事件。",
            occurrence="planned" if index % 2 else "occurred",
        )
        for index in range(1, 5)
    ]
    for index in range(3):
        store.create_fact(
            subject_entity_id=entities[0]["id"],
            predicate=f"合成事实{index + 1}",
            object_value=f"值{index + 1}",
        )
    store.create_thread(
        title="M01 合成故事线",
        summary="用于检查故事线入口与资料卡的边界。",
        entity_ids=[entities[0]["id"], entities[2]["id"]],
    )
    store.record_cognition(
        entities[0]["id"],
        record_type="event",
        record_id=events[0]["id"],
        stance="misbelieves",
        content="作者登记的虚构误解。",
    )


def build_single_page_ceiling(store: StoryStateStore, size: int = 200) -> None:
    entities = [
        store.create_entity(
            kind=ENTITY_KINDS[index % len(ENTITY_KINDS)],
            name=f"M01 上限资料 {index:03d}",
            summary="合成说明，用于当前 200 行单页读取尺寸基线。",
        )
        for index in range(size)
    ]
    for index in range(size):
        store.create_relationship(
            source_entity_id=entities[index]["id"],
            target_entity_id=entities[(index + 1) % size]["id"],
            relation_type="rival",
            evidence=[],
        )
        store.create_event(
            title=f"M01 上限事件 {index:03d}",
            summary="合成事件",
            occurrence="planned" if index % 2 else "occurred",
        )
        store.create_fact(
            subject_entity_id=entities[index]["id"],
            predicate="合成关系",
            object_value="合成对象",
        )


def main() -> None:
    with TemporaryDirectory(prefix="storyide-m01-") as temporary_root:
        empty = StoryStateStore(temporary_root, project_id="m01-empty")
        typical = StoryStateStore(temporary_root, project_id="m01-typical")
        ceiling = StoryStateStore(temporary_root, project_id="m01-page-limit")

        build_typical(typical)
        build_single_page_ceiling(ceiling)
        report = {
            "fixture": "m01-synthetic-v1",
            "scope": "temporary vault only; deleted at process exit",
            "profiles": {
                "empty": counts(empty),
                "typical": counts(typical),
                "single_page_ceiling_200": counts(ceiling),
            },
        }
        assert all(value == 0 for value in report["profiles"]["empty"].values())
        assert report["profiles"]["typical"] == {
            "entities": 8,
            "relationships": 4,
            "facts": 3,
            "events": 4,
            "storylines": 1,
            "cognitions": 1,
        }
        assert report["profiles"]["single_page_ceiling_200"] == {
            "entities": 200,
            "relationships": 200,
            "facts": 200,
            "events": 200,
            "storylines": 0,
            "cognitions": 0,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
