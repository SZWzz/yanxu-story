from __future__ import annotations

import ast
from pathlib import Path


def test_story_record_routes_live_in_a_main_independent_router():
    from backend.http.routers.story_records import api_router

    routes = api_router.routes
    # Pin the router inventory so moving handlers behind main cannot silently drop routes.
    # 2026-11-25 快照更新：实际 103 条（新增了 profile / timeline / engine-state 等）。
    # 2026-12-22 叙事增强方向 1-2：新增角色动态资源投影/记录 2 条 + 伏笔回收窗口状态 1 条，共 108 条。
    # 2026-12-27 W2C-T6：新增故事位置更新端点 PATCH /story/positions/{position_id}，共 109 条。
    # 2027-01-01 版本标记新增查询参数删除入口，支持名称中包含斜杠，保留旧路径。
    assert len(routes) == 110
    assert routes[0].path == "/story/entity-types"
    assert routes[-1].path == "/story/proposals/{proposal_id}"
    assert all(route.path.startswith("/story/") for route in routes)
    registrations = [
        (route.path, method)
        for route in routes
        for method in (route.methods or [])
    ]
    assert len(registrations) == len(set(registrations))
    assert ("/story/commit-tags", "DELETE") in registrations
    assert ("/story/commit-tags/{name}", "DELETE") in registrations
    assert {"/story/relationships", "/story/events", "/story/cognitions", "/story/scope", "/story/graph", "/story/commits"}.issubset(
        {route.path.rsplit("/{", 1)[0] if "/{" in route.path else route.path for route in routes}
    )

    source_path = Path(__file__).resolve().parents[1] / "backend/http/routers/story_records.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert all("backend.main" not in module for module in imports)


def test_main_reexports_story_record_handlers_from_the_router():
    from backend import main
    from backend.http.routers import story_records

    for name in (
        "create_story_entity",
        "delete_story_relationship",
        "create_story_fact",
        "update_story_thread_node",
        "record_story_cognition",
        "read_story_record_scope",
        "get_story_graph",
        "create_story_commit",
        "update_story_proposal",
    ):
        assert getattr(main, name) is getattr(story_records, name)


def test_update_story_position_edits_label_and_ordinal(tmp_path: Path):
    from backend.story_state import StoryStateStore

    store = StoryStateStore(tmp_path / "vault", project_id="proj-pos")
    store.get_project()
    pos_a = store.create_position(label="雨夜启程", ordinal=1, calendar_label="元年春")
    pos_b = store.create_position(label="抵达北境", ordinal=2, calendar_label="")

    updated_a = store.update_position(pos_a["id"], label="暴雨启程", ordinal=2, calendar_label="元年夏")
    updated_b = store.update_position(pos_b["id"], ordinal=1)

    assert updated_a["label"] == "暴雨启程"
    assert updated_a["calendar_label"] == "元年夏"
    assert updated_a["ordinal"] == 2.0
    assert updated_b["ordinal"] == 1.0
    ordered = store.list_positions()
    assert [row["id"] for row in ordered] == [pos_b["id"], pos_a["id"]]
