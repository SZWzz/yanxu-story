"""H50-09（第一片）：故事资料 source adapter 的 resolve/recheck。

用假 store 做单元合同：摘要格式、版本、bounded content、跨 scope 拒绝、资料消失 → revoked、
资料改动 → stale（required 源在组装期会因此整步拒绝）。
"""

from __future__ import annotations

import asyncio

import pytest

import hashlib

from backend.agent_runtime.step_materials import StoryStepMaterialResolver
from yanxu_harness.context.step_assembler import StepMaterialResolutionRequest
from yanxu_harness.context.step_context import StepMaterialKind, StepMaterialSource, StepMaterialValidity
from yanxu_harness.context.step_preparation import StepContextRefused


def _sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


class FakeStore:
    def __init__(self, chapters: dict[str, dict]) -> None:
        self.chapters = chapters

    def get_chapter(self, chapter_id: str):
        return self.chapters.get(chapter_id)


def _request(source_id: str = "chapter:ch-1", **overrides) -> StepMaterialResolutionRequest:
    data = dict(
        namespace="alpha",
        scope="alpha",
        source=StepMaterialSource.HOST,
        kind=StepMaterialKind.HOST_FACT,
        source_id=source_id,
        source_version="1",
        required=True,
    )
    data.update(overrides)
    return StepMaterialResolutionRequest(**data)


def test_resolve_returns_a_digest_version_and_bounded_content() -> None:
    store = FakeStore({"ch-1": {"chapter_id": "ch-1", "title": "第一章", "content": "雨落在旧站台。", "version": 7}})
    resolver = StoryStepMaterialResolver(store, namespace="alpha", scope="alpha")

    resolution = asyncio.run(resolver.resolve(_request()))

    assert resolution.source_version.source_digest.startswith("sha256:")
    assert len(resolution.source_version.source_digest) == 71
    assert resolution.source_version.source_version == "7"
    assert resolution.source_version.authorized is True
    assert resolution.material.content == "雨落在旧站台。"
    assert resolution.material.required is True


def test_content_is_bounded_by_the_request() -> None:
    store = FakeStore({"ch-1": {"chapter_id": "ch-1", "content": "字" * 500, "version": 1}})
    resolver = StoryStepMaterialResolver(store, namespace="alpha", scope="alpha")

    resolution = asyncio.run(resolver.resolve(_request()))

    assert len(resolution.material.content.encode("utf-8")) <= resolution.material.max_inline_bytes


def test_recheck_stays_current_when_nothing_changed_and_turns_stale_after_an_edit() -> None:
    store = FakeStore({"ch-1": {"chapter_id": "ch-1", "content": "初稿", "version": 1}})
    resolver = StoryStepMaterialResolver(store, namespace="alpha", scope="alpha")
    resolution = asyncio.run(resolver.resolve(_request()))

    same = asyncio.run(resolver.recheck(_request(), resolution))
    assert same.validity is StepMaterialValidity.CURRENT and same.authorized is True

    store.chapters["ch-1"] = {"chapter_id": "ch-1", "content": "改过的稿子", "version": 2}
    changed = asyncio.run(resolver.recheck(_request(), resolution))
    assert changed.validity is StepMaterialValidity.STALE
    assert changed.authorized is False
    assert changed.source_digest != resolution.source_version.source_digest

    same_text_new_version = {"chapter_id": "ch-1", "content": "改过的稿子", "version": 3}
    store.chapters["ch-1"] = same_text_new_version
    bumped = asyncio.run(resolver.recheck(_request(), resolution))
    assert bumped.validity is StepMaterialValidity.STALE


def test_a_vanished_material_rechecks_as_revoked() -> None:
    store = FakeStore({"ch-1": {"chapter_id": "ch-1", "content": "初稿", "version": 1}})
    resolver = StoryStepMaterialResolver(store, namespace="alpha", scope="alpha")
    resolution = asyncio.run(resolver.resolve(_request()))

    store.chapters.clear()

    revoked = asyncio.run(resolver.recheck(_request(), resolution))
    assert revoked.validity is StepMaterialValidity.REVOKED
    assert revoked.authorized is False


def test_another_namespace_or_scope_is_refused_before_any_read() -> None:
    store = FakeStore({"ch-1": {"chapter_id": "ch-1", "content": "x", "version": 1}})
    resolver = StoryStepMaterialResolver(store, namespace="alpha", scope="alpha")

    with pytest.raises(StepContextRefused) as other_project:
        asyncio.run(resolver.resolve(_request(namespace="beta", scope="beta")))
    assert other_project.value.reason_code == "material_scope_mismatch"

    with pytest.raises(StepContextRefused) as other_scope:
        asyncio.run(resolver.resolve(_request(scope="alpha:other")))
    assert other_scope.value.reason_code == "material_scope_mismatch"


def test_a_missing_source_is_refused_at_resolve() -> None:
    resolver = StoryStepMaterialResolver(FakeStore({}), namespace="alpha", scope="alpha")

    with pytest.raises(StepContextRefused) as refusal:
        asyncio.run(resolver.resolve(_request(source_id="chapter:nope")))
    assert refusal.value.reason_code == "material_unavailable"


def test_a_chapter_note_body_comes_from_the_host_reader_and_edits_turn_it_stale() -> None:
    """真实章节行只有 note_path（没有正文），正文由宿主注入的读取器提供。"""

    notes = {"notes/ch1.md": "雨落在旧站台。"}
    store = FakeStore(
        {"ch-1": {"chapter_id": "ch-1", "title": "第一章", "note_path": "notes/ch1.md", "version": 4}}
    )
    resolver = StoryStepMaterialResolver(
        store, namespace="alpha", scope="alpha", note_reader=lambda path: notes.get(path)
    )

    resolution = asyncio.run(resolver.resolve(_request()))

    assert resolution.material.content == "雨落在旧站台。"
    assert resolution.source_version.source_digest == _sha256("雨落在旧站台。")

    notes["notes/ch1.md"] = "雨停了。"
    changed = asyncio.run(resolver.recheck(_request(), resolution))
    assert changed.validity is StepMaterialValidity.STALE


def test_without_a_note_reader_the_material_is_the_chapter_metadata() -> None:
    store = FakeStore(
        {
            "ch-1": {
                "chapter_id": "ch-1",
                "title": "第一章",
                "note_path": "notes/ch1.md",
                "status": "drafted",
                "contract": {"pov": "lin"},
                "version": 4,
            }
        }
    )
    resolver = StoryStepMaterialResolver(store, namespace="alpha", scope="alpha")

    resolution = asyncio.run(resolver.resolve(_request()))

    assert "第一章" in resolution.material.content
    assert "notes/ch1.md" not in resolution.material.content
    assert resolution.source_version.authorized is True


def test_a_material_with_a_ttl_goes_stale_after_its_valid_until() -> None:
    """时点绑定：`valid_until` 到期后 recheck 判 stale，即使内容没变。"""

    store = FakeStore({"ch-1": {"chapter_id": "ch-1", "content": "初稿", "version": 1}})
    now = {"t": 1000.0}
    resolver = StoryStepMaterialResolver(
        store, namespace="alpha", scope="alpha", ttl_seconds=5, clock=lambda: now["t"]
    )
    resolution = asyncio.run(resolver.resolve(_request()))

    assert resolution.material.valid_until == 1005.0
    now["t"] = 1003.0
    fresh = asyncio.run(resolver.recheck(_request(), resolution))
    assert fresh.validity is StepMaterialValidity.CURRENT

    now["t"] = 1006.0
    expired = asyncio.run(resolver.recheck(_request(), resolution))
    assert expired.validity is StepMaterialValidity.STALE
    assert expired.authorized is False
