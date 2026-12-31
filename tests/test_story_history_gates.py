"""Cross-layer gates for the story-history face (T18「历史的工作面」，§10.1 链路的 Story Commit 一步).

Three ways this face fails quietly, one test each:

1. The server's diff grows (or drops) a collection and the frontend's list does not move.
   The panel would then render "这一版与当前的结构化状态没有差异" about a commit that does
   change something — in the dialog the author clicks 确认恢复 from.
2. A commit route exists with no client call behind it: this is exactly how the Story Commit
   step of the mandatory chain ended up with "前端 0 处引用 /api/story/commits".
3. The confirmation dialog promises 不会改写 Markdown. That has to be the server's property,
   not the panel's wording.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from backend.document_service import DocumentService
from backend.story_state import StoryStateStore

ROOT = Path(__file__).resolve().parents[1]
HISTORY_SERVICE = ROOT / "frontend" / "src" / "services" / "history.ts"
HISTORY_STATE = ROOT / "frontend" / "src" / "state" / "history.ts"
STORY_STATE_SLICE = ROOT / "frontend" / "src" / "state" / "story.ts"
PROJECT_SHELL = ROOT / "frontend" / "src" / "shell" / "ProjectShell.tsx"
VERSION_WORKSPACE = ROOT / "frontend" / "src" / "features" / "version" / "VersionWorkspace.tsx"
CANON_TAB = ROOT / "frontend" / "src" / "features" / "version" / "CanonTab.tsx"
VERSION_SHARED = ROOT / "frontend" / "src" / "features" / "version" / "versionShared.ts"
STORY_SERVICE = ROOT / "frontend" / "src" / "services" / "story.ts"

# Keys `diff_commit` returns that are bookkeeping rather than a snapshot collection.
DIFF_ENVELOPE = {"project_id", "base_commit_id", "target_commit_id", "project_changed"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _diff_commit_return_keys() -> set[str]:
    """The literal keys of `StoryStateStore.diff_commit`'s return dict, without importing it."""
    # Step 6b (DEV-20261002-020) moved `diff_commit` into the commit repository;
    # the store only keeps a forwarding facade without the literal return dict.
    tree = ast.parse(_read(ROOT / "backend" / "story_commit_repository.py"))
    function = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "diff_commit"
    )
    returned = next(
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict)
    )
    return {
        key.value
        for key in returned.value.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }


def _frontend_diff_collections() -> list[str]:
    match = re.search(
        r"export const DIFF_COLLECTIONS = \[(.*?)\] as const", _read(HISTORY_SERVICE), re.S
    )
    assert match, "DIFF_COLLECTIONS 不再是 history.ts 里的字面量数组：这道门禁要看的是清单本身"
    return re.findall(r"'([^']+)'", match.group(1))


def _story_commit_routes() -> set[str]:
    tree = ast.parse(_read(ROOT / "backend" / "http" / "routers" / "story_records.py"))
    routes: set[str] = set()
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if not isinstance(node, functions):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not decorator.args:
                continue
            func = decorator.func
            if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)):
                continue
            if func.value.id != "api_router":
                continue
            path = decorator.args[0]
            if isinstance(path, ast.Constant) and isinstance(path.value, str):
                if path.value.startswith("/story/commits"):
                    routes.add(path.value)
    return routes


def _frontend_collection_labels() -> set[str]:
    match = re.search(
        r"export const COLLECTION_LABELS: Record<string, string> = \{(.*?)\n\};",
        _read(VERSION_SHARED),
        re.S,
    )
    assert match, "COLLECTION_LABELS 不再是 versionShared.ts 里的字面量对象：这道门要看的是清单本身"
    return set(re.findall(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:", match.group(1), re.M))


def test_every_diff_collection_has_an_author_label() -> None:
    """`DIFF_COLLECTIONS` 里每一族都要有作者看得懂的标签 —— 面板那句 `?? item.name` 是兜底，不是许可。

    片 36 加 `visibility_grants` 时就只加了清单没加标签：两侧对齐那道门照样绿，
    作者在差异面板上读到的是英文键名。这一格量的正是"在册却没牙"那一种，方向两个都要管：
    少标签＝面板说行话，多标签＝标签表里留着服务端不再答的一族（读起来像"这一族永远不会变"）。
    """
    client = _frontend_diff_collections()
    labels = _frontend_collection_labels()
    missing = sorted(set(client) - labels)
    assert not missing, f"差异面板会把这些族显示成英文键名（把 `?? item.name` 的兜底当成了许可）：{missing}"
    stale = sorted(labels - set(client))
    assert not stale, f"标签表里留着 `DIFF_COLLECTIONS` 没有的一族：{stale}"


def test_the_history_client_knows_every_collection_the_server_diffs() -> None:
    server_keys = _diff_commit_return_keys() - DIFF_ENVELOPE
    client = _frontend_diff_collections()
    assert len(client) == len(set(client)), "DIFF_COLLECTIONS 里有重复项"
    # Both directions: a dropped group reads as "no difference", an invented one is a
    # collection the panel can never fill.
    assert set(client) == server_keys, (
        f"服务端有、前端不认识：{sorted(server_keys - set(client))}；"
        f"前端有、服务端不答：{sorted(set(client) - server_keys)}"
    )


def test_every_story_commit_route_has_a_call_in_the_history_client() -> None:
    routes = _story_commit_routes()
    assert routes, "backend/http/routers/story_records.py 里找不到 /story/commits 路由：这道门禁的检查对象消失了"
    service = _read(HISTORY_SERVICE)
    # The client builds the id from a variable, so the request path is matched textually — and
    # matched whole: a pattern that stops at `/diff` also accepts `/diffs`, which is exactly the
    # mutation this gate exists to catch.
    covered = {
        "/story/commits": r"const BASE = '/api/story/commits'",
        "/story/commits/{commit_id}": None,  # reached by the diff/restore templates below
        "/story/commits/{commit_id}/diff": r"\$\{BASE\}/\$\{encodeURIComponent\(commitId\)\}/diff\?project_id",
        "/story/commits/{commit_id}/restore": r"\$\{BASE\}/\$\{encodeURIComponent\(commitId\)\}/restore\?project_id",
        "/story/commits/{commit_id}/tags": r"\$\{BASE\}/\$\{encodeURIComponent\(commitId\)\}/tags\?project_id",
    }
    missing = sorted(
        route
        for route in routes
        if route not in covered
        or (covered[route] is not None and re.search(covered[route], service) is None)
    )
    assert not missing, f"这些提交路由在前端历史服务里没有对应的请求：{missing}"
    # The history service uses the shared same-origin JSON transport; the
    # credential guarantee lives once in httpClient.sendJson rather than being
    # duplicated in every caller.
    assert "from './httpClient'" in service and "sendJson" in service
    http_client = _read(ROOT / "frontend" / "src" / "services" / "httpClient.ts")
    assert "credentials: 'same-origin'" in http_client


def test_the_history_face_is_reachable_from_the_story_panel() -> None:
    # 2026-12-11 起历史工作面迁入独立「版本管理」工作区（CanonTab），不再挂在 StoryPanel 下。
    shell = _read(PROJECT_SHELL)
    assert "../features/version/VersionWorkspace" in shell, "工作壳没有引入版本管理工作区"
    assert re.search(r"versionOpen[\s\S]{0,260}<InitialVersionWorkspace", shell), (
        "工作壳引入了却没有渲染 VersionWorkspace：§10.1 的 Story Commit 那一步又没有入口了"
    )
    workspace = _read(VERSION_WORKSPACE)
    assert "from './CanonTab'" in workspace and "<CanonTab" in workspace, (
        "版本管理工作区没有渲染正典检查点标签（CanonTab）"
    )
    # A restore is a canon write: the only path to it runs through the confirmation button.
    canon_tab = _read(CANON_TAB)
    assert "确认恢复设定" in canon_tab and "恢复故事设定和章节信息。正文、修订历史和提案都不变。" in canon_tab
    assert "采用的蓝图将恢复到所选版本" in canon_tab and "正文不会改变" in canon_tab
    assert "restoring !== null" in canon_tab, "确认按钮没有防重复提交：一次点击只能有一次写"


def test_restoring_a_commit_leaves_the_markdown_and_document_identity_alone(tmp_path) -> None:
    store = StoryStateStore(tmp_path, project_id="alpha")
    vault = tmp_path / "vault"
    vault.mkdir()
    docs = DocumentService(store, vault)

    base_text = "# 第一章\n\n灯塔的光每六秒扫过一次。\n"
    author_text = "# 第一章\n\n灯塔的光每六秒扫过一次。\n她数到第三下就听见了脚步声。\n"
    docs.save_path(
        "第一章.md", base_text, expected_fingerprint=None, if_absent=True, operation_id="op-h-1"
    )

    luna = store.create_entity(kind="character", name="Luna")
    commit = store.create_commit(message="定稿前")

    # After the commit: a structured change the restore must undo, and a prose change it must not.
    store.create_entity(kind="character", name="Mira")
    store.create_fact(
        subject_entity_id=luna["id"], predicate="guards", object_value="the archive"
    )
    saved = docs.save_path(
        "第一章.md",
        author_text,
        expected_fingerprint=docs.current_fingerprint_by_path("第一章.md"),
        operation_id="op-h-2",
    )
    fingerprint_after_writing = docs.current_fingerprint_by_path("第一章.md")
    document_id = saved["document_id"]

    # 先确认"要回退的东西"确实存在，否则后面的 `== []` 是一句空话。
    assert {row["name"] for row in store.list_entities()} == {"Luna", "Mira"}
    assert store.list_facts(entity_id=luna["id"]) != []

    store.restore_commit(commit["id"])

    # 正文：字节与指纹都还是作者刚写的那一份 —— 面板上「不会改写 Markdown」就是这个意思。
    assert (vault / "第一章.md").read_text(encoding="utf-8") == author_text
    assert docs.current_fingerprint_by_path("第一章.md") == fingerprint_after_writing
    # 文档身份表也不许被恢复顺手改写：路径、id 都得是同一行。
    assert docs.resolve_path("第一章.md")["document_id"] == document_id
    # 结构化状态确实回到了那一版。
    assert {row["name"] for row in store.list_entities()} == {"Luna"}
    assert store.list_facts(entity_id=luna["id"]) == []
def _python_status_set(name: str) -> set[str]:
    # Step 6b-0 (DEV-20261002-019) moved the story vocabulary to the base module;
    # ``story_state`` only re-exports it, so the literal lives in the owner.
    tree = ast.parse(_read(ROOT / "backend" / "story_state_base.py"))
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not node.targets:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and target.id == name:
            return {
                item.value
                for item in node.value.elts
                if isinstance(item, ast.Constant) and isinstance(item.value, str)
            }
    raise AssertionError(f"backend/story_state_base.py 里没有 {name} 的字面量集合")


def _frontend_string_list(export: str) -> list[str]:
    match = re.search(rf"export const {export} = \[(.*?)\] as const", _read(STORY_SERVICE), re.S)
    assert match, f"{export} 不再是 services/story.ts 里的字面量数组"
    return re.findall(r"'([^']+)'", match.group(1))


def test_the_write_faces_offer_only_the_statuses_the_server_accepts() -> None:
    """事实与伏笔的登记面（T18 补 第 2 段）：下拉里的值必须是服务端接受的那些。

    一个界面自己编出来的状态，作者无论怎么选都只会得到一条 400 —— 那不是校验，是陷阱。
    """
    for export, constant in (("FACT_STATUSES", "FACT_STATUSES"), ("THREAD_STATUSES", "THREAD_STATUSES")):
        client = _frontend_string_list(export)
        server = _python_status_set(constant)
        assert len(client) == len(set(client)), f"{export} 里有重复项"
        assert set(client) == server, f"{export} 与服务端 {constant} 不一致：{set(client) ^ server}"


def test_the_story_client_calls_every_write_route_the_faces_expose() -> None:
    """两面能点的按钮，必须真的对应一条后端路由（而不是把请求发给一个不存在的路径）。"""
    service = _read(ROOT / "frontend" / "src" / "services" / "story.ts")
    for pattern in (
        r"send\('POST', `\$\{ENDPOINT\}/facts\?",
        r"send\(\s*\n?\s*'PATCH',\s*\n?\s*`\$\{ENDPOINT\}/facts/",
        r"send\('POST', `\$\{ENDPOINT\}/threads\?",
    ):
        assert re.search(pattern, service), f"故事客户端里找不到匹配 {pattern} 的请求"
