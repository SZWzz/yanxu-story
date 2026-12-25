"""Tests for SimulationStore composing yanxu_harness 0.8.0a1 SQLite stores."""

from __future__ import annotations

import asyncio
from pathlib import Path

from yanxu_harness.context.compartments import VisibilityScope
from yanxu_harness.testing.isolation import check_blackboard_contract

from backend.agent_simulations import SimulationStore
from backend.story_simulation_rules import SimulationCastMember


def test_blackboard_passes_yanxu_harness_contract(tmp_path: Path) -> None:
    created: list[SimulationStore] = []

    def _factory():
        store = SimulationStore(tmp_path / f"sim_{len(created)}.sqlite3")
        created.append(store)
        return store.blackboard

    try:
        asyncio.run(check_blackboard_contract(_factory))
    finally:
        for store in created:
            store.close()


def test_simulation_bindings_are_isolated_by_project_id(tmp_path: Path) -> None:
    store = SimulationStore(tmp_path / "simulations.sqlite3")
    try:
        cast_a = (
            SimulationCastMember(actor_id="director", role_kind="director", name="导演"),
            SimulationCastMember(actor_id="lin", role_kind="character", name="林渊", entity_id="ent_lin"),
        )
        store.create_binding(
            project_id="proj-a",
            group_id="grp-1",
            title="茶楼暗战",
            chapter_id="ch-1",
            topology_kind="router",
            max_rounds=4,
            scene_goal="逼出密信下落",
            director_rules="禁止直接泄密",
            cast=cast_a,
        )
        store.create_binding(
            project_id="proj-b",
            group_id="grp-1",
            title="另一本书的房间",
            chapter_id="ch-9",
            topology_kind="round_robin",
            max_rounds=3,
            scene_goal="议会投票",
            director_rules="",
            cast=cast_a,
        )

        rows_a = store.list_bindings("proj-a")
        rows_b = store.list_bindings("proj-b")
        assert [r["title"] for r in rows_a] == ["茶楼暗战"]
        assert [r["title"] for r in rows_b] == ["另一本书的房间"]
        assert store.get_binding("proj-a", "grp-1")["chapter_id"] == "ch-1"
        assert store.get_binding("proj-b", "grp-1")["chapter_id"] == "ch-9"
        assert store.get_binding("proj-c", "grp-1") is None
    finally:
        store.close()


def test_private_blackboard_entries_are_hidden_from_other_actors(tmp_path: Path) -> None:
    async def _run() -> None:
        store = SimulationStore(tmp_path / "simulations.sqlite3")
        try:
            await store.blackboard.put(
                "secret:lin",
                {"note": "密信藏在靴底"},
                namespace="proj-a",
                group_id="grp-1",
                author_actor_id="lin",
                visibility=VisibilityScope.PRIVATE,
            )
            await store.blackboard.put(
                "monologue:lin",
                {"note": "先稳住对方再看破绽"},
                namespace="proj-a",
                group_id="grp-1",
                author_actor_id="lin",
                visibility=VisibilityScope.PRIVATE,
                allowed_actors=("director",),
            )
            await store.blackboard.put(
                "alert:host",
                {"note": "资源校验告警"},
                namespace="proj-a",
                group_id="grp-1",
                author_actor_id="director",
                visibility=VisibilityScope.COORDINATOR_ONLY,
            )
            await store.blackboard.put(
                "stage:cue",
                {"note": "茶杯落桌"},
                namespace="proj-a",
                group_id="grp-1",
                author_actor_id="director",
                visibility=VisibilityScope.PUBLIC,
            )
            lin_view = await store.blackboard.list_entries(
                namespace="proj-a", group_id="grp-1", reader_actor_id="lin"
            )
            enemy_view = await store.blackboard.list_entries(
                namespace="proj-a", group_id="grp-1", reader_actor_id="enemy"
            )
            coord_view = await store.blackboard.list_entries(
                namespace="proj-a", group_id="grp-1", reader_actor_id="director", is_coordinator=True
            )
            assert {e.key for e in lin_view} == {"secret:lin", "monologue:lin", "stage:cue"}
            assert {e.key for e in enemy_view} == {"stage:cue"}
            assert {e.key for e in coord_view} == {"monologue:lin", "alert:host", "stage:cue"}
        finally:
            store.close()

    asyncio.run(_run())
