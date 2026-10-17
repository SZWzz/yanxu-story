"""T19 第 2 步（其一）：项目删除必须删干净，且只删干净这一个项目。

删除是这一版里唯一不可逆的入口：包里的正文可以不再回来，但项目删掉之后还在磁盘上
留着它的回收区副本和交付文件，等于「作者以为删了」。反过来删一个项目碰到别的项目
的行或安装级配置，也是同一枚硬币的另一面。
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_store import AgentStore
from backend.document_service import DocumentService
from backend.story_state import StoryStateError, StoryStateStore


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def _create_project(client, project_id: str) -> dict:
    created = client.post(
        "/api/story/projects", json={"project_id": project_id, "name": f"项目 {project_id}"}
    )
    assert created.status_code == 200, created.text
    return created.json()


def _seed_documents(client, project_id: str) -> Path:
    """One live note plus one trashed copy, through the real write layer."""

    notes = Path(main.get_project_notes_dir(project_id, create=True))
    # notes = <vault>/.storyide/projects/<id>/notes → the vault root is three levels up
    vault_root = notes.parents[3]
    (notes / "正文.md").write_text("# 正文\n要被删掉的项目文字\n", encoding="utf-8")
    store = StoryStateStore(vault_root, project_id=project_id)
    service = DocumentService(store=store, notes_root=notes)
    service.register_existing()
    service.trash("正文.md", operation_id=f"trash-{project_id}")
    return notes


def _vault_root(client) -> Path:
    return Path(main.config["storage"]["notes_dir"]).resolve()


# ── 删干净 ─────────────────────────────────────────────────────────────────


def test_deleting_a_project_removes_its_trash_copies(client):
    """回收区里的那一份是项目正文的副本：项目删了它还在，就是「没删干净」。"""

    _create_project(client, "doomed")
    _seed_documents(client, "doomed")
    trash_root = _vault_root(client) / ".storyide" / "trash" / "doomed"
    assert trash_root.is_dir(), "前提：回收区里确实留着这个项目的字节"
    assert "要被删掉的项目文字" in next(p for p in trash_root.rglob("*.md")).read_text(encoding="utf-8")

    deleted = client.request("DELETE", "/api/story/projects/doomed", json={"confirm": True})

    assert deleted.status_code == 200, deleted.text
    assert not trash_root.exists(), "项目删除后回收区还留着它的正文"
    body = deleted.json()
    assert body["trash_removed"] is True
    assert body["trash_documents_removed"] == 1


def test_deleting_a_project_removes_its_deliveries(client):
    """交付文件落在 `.storyide/deliveries/<project>/`，同样属于被删项目。"""

    _create_project(client, "shipped")
    notes = Path(main.get_project_notes_dir("shipped", create=True))
    (notes / "第一章.md").write_text("# 第一章\n交付用的正文\n", encoding="utf-8")
    delivery_dir = _vault_root(client) / ".storyide" / "deliveries" / "shipped"
    delivery_dir.mkdir(parents=True, exist_ok=True)
    (delivery_dir / "delivery_1.md").write_text("# 交付\n内容\n", encoding="utf-8")

    deleted = client.request("DELETE", "/api/story/projects/shipped", json={"confirm": True})

    assert deleted.status_code == 200, deleted.text
    assert not delivery_dir.exists()
    assert deleted.json()["deliveries_removed"] == 1


def test_deleting_a_project_revokes_its_public_share(client, vendored_export_assets):
    """公开链接不能在被删项目上继续把正文吐出来。"""

    _create_project(client, "shared")
    notes = Path(main.get_project_notes_dir("shared", create=True))
    (notes / "私密章节.md").write_text("# 私密\n只发给一个链接的正文\n", encoding="utf-8")
    from backend.share import create_share_token

    token = create_share_token(str(notes), "私密章节.md", "light")
    assert token

    anonymous = client.get(f"/share/{token}", params={"project_id": "shared"})
    assert anonymous.status_code == 200 and "只发给一个链接的正文" in anonymous.text

    deleted = client.request("DELETE", "/api/story/projects/shared", json={"confirm": True})
    assert deleted.status_code == 200, deleted.text

    after = client.get(f"/share/{token}", params={"project_id": "shared"})
    assert after.status_code == 404
    assert "只发给一个链接的正文" not in after.text


def test_deletion_requires_explicit_confirmation(client):
    _create_project(client, "careful")

    refused = client.request("DELETE", "/api/story/projects/careful", json={})

    assert refused.status_code == 400
    assert "confirm=true" in refused.text
    assert Path(main.get_project_notes_dir("careful")).exists()


# ── 只删干净这一个项目 ─────────────────────────────────────────────────────


def test_deleting_one_project_leaves_the_other_projects_and_global_settings(client):
    vault_root = _vault_root(client)
    _create_project(client, "alpha-gone")
    _create_project(client, "beta-stays")
    _seed_documents(client, "alpha-gone")
    _seed_documents(client, "beta-stays")
    alpha_store = StoryStateStore(vault_root, project_id="alpha-gone")
    beta_store = StoryStateStore(vault_root, project_id="beta-stays")
    from backend.ai import update_model_settings

    update_model_settings(alpha_store, provider="glm", model="glm-5.2")

    beta_agent = AgentStore(beta_store)
    beta_session = beta_agent.create_session()
    beta_agent.create_turn(beta_session["id"], request_id="req-beta", prompt="别碰我")
    alpha_agent = AgentStore(alpha_store)
    alpha_session = alpha_agent.create_session()
    compression_fingerprint = alpha_agent.session_history_fingerprint(alpha_session["id"])
    alpha_agent.create_context_compression_operation(
        alpha_session["id"], operation_id="compress-delete", request_hash="delete-test",
        source_history_fingerprint=compression_fingerprint,
        covered_history_fingerprint=compression_fingerprint, scope_fingerprint="scope",
        covered_message_count=0, expected_checkpoint_version=0,
    )
    alpha_agent.complete_context_compression("compress-delete", summary="待删除摘要")
    alpha_agent.confirm_context_compression(
        "compress-delete", expected_checkpoint_version=0,
        source_history_fingerprint=compression_fingerprint, scope_fingerprint="scope",
    )

    deleted = client.request("DELETE", "/api/story/projects/alpha-gone", json={"confirm": True})

    assert deleted.status_code == 200, deleted.text
    body = deleted.json()
    assert body["deleted_rows"]["agent_v2_sessions"] == 1
    assert body["deleted_rows"]["agent_v2_context_compressions"] == 1
    assert body["deleted_rows"]["agent_v2_context_checkpoints"] == 1
    assert body["deleted_rows"]["documents"] >= 1
    assert body["deleted_rows"]["document_operations"] >= 1
    # 另一边：文档行、回收区字节、会话与回合都原样在
    beta_notes = Path(main.get_project_notes_dir("beta-stays"))
    beta_store = StoryStateStore(vault_root, project_id="beta-stays")
    beta_service = DocumentService(store=beta_store, notes_root=beta_notes)
    assert [item["path"] for item in beta_service.list_trash()] == ["正文.md"]
    assert (vault_root / ".storyide" / "trash" / "beta-stays").is_dir()
    assert not (vault_root / ".storyide" / "trash" / "alpha-gone").exists()
    beta_agent = AgentStore(beta_store)
    assert beta_agent.get_session(beta_session["id"])["id"] == beta_session["id"]
    assert len(beta_agent.list_turns(beta_session["id"])) == 1
    assert AgentStore(StoryStateStore(vault_root, project_id="alpha-gone")).get_session(
        alpha_session["id"]
    ) is None
    # 安装级配置行不属于任何一个项目，删项目不得带走它
    with beta_store._connect() as connection:
        rows = connection.execute(
            "SELECT provider FROM story_model_settings WHERE project_id = '__global__'"
        ).fetchall()
    assert rows and str(rows[0][0]) == "glm"


def test_project_deletion_removes_context_state_and_all_transcript_chunks_without_touching_other_projects(client):
    vault_root = _vault_root(client)
    _create_project(client, "context-gone")
    _create_project(client, "context-stays")
    seeded: dict[str, tuple[AgentStore, str, str]] = {}
    for project_id in ("context-gone", "context-stays"):
        agent = AgentStore(StoryStateStore(vault_root, project_id=project_id))
        session = agent.create_session(title=f"{project_id} 上下文")
        turn = agent.create_turn(
            session["id"], request_id=f"req-{project_id}", prompt="保留上下文状态"
        )
        attempt = agent.claim_attempt(turn["current_attempt_id"], worker_id="delete-gate")
        assert attempt is not None
        agent.append_event(
            session["id"],
            turn_id=turn["id"],
            run_id=attempt["run_id"],
            attempt_id=attempt["id"],
            event_type="request_budget",
            status="accepted",
            payload={
                "model_request_id": f"model-{project_id}",
                "provider": "test-provider",
                "model": "test-model",
                "context_window": 1_000_000,
                "estimated_input_tokens": 4_321,
                "output_reserve": 1_024,
                "safety_reserve": 128,
                "measurement_source": "local_payload_counter",
                "measurement_algorithm": "context_token_estimator_v1",
            },
        )
        agent.finalize_success(
            attempt_id=attempt["id"],
            assistant_text="上下文验收完成。",
            result_history=[],
            worker_id="delete-gate",
            lease_token=attempt["lease_token"],
            artifact={"kind": "assistant_answer"},
        )
        appended = agent.append_transcript_entries(
            session["id"],
            [{
                "entry_id": f"entry-{project_id}",
                "message": {"role": "tool", "content": "界" * 300_000},
            }],
            expected_head_revision=0,
        )
        snapshot = agent.create_transcript_snapshot(
            session["id"], expected_head_revision=appended["head_revision"]
        )
        seeded[project_id] = (agent, session["id"], snapshot["snapshot_id"])

    deleted = client.request("DELETE", "/api/story/projects/context-gone", json={"confirm": True})

    assert deleted.status_code == 200, deleted.text
    deleted_rows = deleted.json()["deleted_rows"]
    assert deleted_rows["agent_v2_event_state"] >= 1
    assert deleted_rows["agent_v2_transcript_entries"] >= 1
    assert deleted_rows["agent_v2_transcript_chunks"] >= 2
    assert deleted_rows["agent_v2_transcript_snapshots"] >= 1

    other_agent, other_session_id, other_snapshot_id = seeded["context-stays"]
    other_timeline = other_agent.get_event_recovery_snapshot(other_session_id)["timeline"]
    other_entries = other_agent.list_transcript_entries(
        other_session_id, limit=1, snapshot_id=other_snapshot_id
    )["entries"]
    assert other_timeline["context_state"]["model_request_id"] == "model-context-stays"
    assert other_entries[0]["message"]["content"] == "界" * 300_000

    with other_agent._connect() as connection:  # noqa: SLF001 - verify project-owned rows directly
        for table in (
            "agent_v2_event_state",
            "agent_v2_transcript_entries",
            "agent_v2_transcript_chunks",
            "agent_v2_transcript_snapshots",
        ):
            assert connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE project_id = ?", ("context-gone",)
            ).fetchone()[0] == 0
            assert connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE project_id = ?", ("context-stays",)
            ).fetchone()[0] >= 1


def test_project_id_that_could_escape_the_project_parent_is_refused(client, tmp_path):
    """`rmtree` 之前必须先把 id 关死，否则一个恶意 id 就是一次目录穿越。"""

    outside = tmp_path.parent / "must-survive"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "keep.txt").write_text("不该被删", encoding="utf-8")

    for candidate in ("..", "../must-survive", "a/../../must-survive", ".storyide"):
        refused = client.request("DELETE", f"/api/story/projects/{candidate}", json={"confirm": True})
        # 405/404 = the id never reaches the handler (path params cannot hold a slash and
        # ``..`` collapses onto the collection route); 400 = PROJECT_ID_RE refused it.
        assert refused.status_code in (400, 404, 405), (candidate, refused.status_code)
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "不该被删"


# ── 公开分享：链接只认 mint 它的项目，并且不许顺手写库 ──────────────────────


def test_a_share_token_only_answers_in_its_own_project(client, vendored_export_assets):
    """收件人拿到的是带 ``?project_id=`` 的完整链接；换一个作用域就必须认不出来。"""

    from backend.share import create_share_token

    for project_id in ("lettered", "other-letter"):
        _create_project(client, project_id)
        notes = Path(main.get_project_notes_dir(project_id, create=True))
        (notes / "信件.md").write_text(f"# 信\n{project_id} 的正文\n", encoding="utf-8")

    mine_notes = Path(main.get_project_notes_dir("lettered"))
    token = create_share_token(str(mine_notes), "信件.md", "light")
    assert token

    assert "lettered 的正文" in client.get(
        f"/share/{token}", params={"project_id": "lettered"}
    ).text
    stranger = client.get(f"/share/{token}", params={"project_id": "other-letter"})
    assert stranger.status_code == 404
    assert "other-letter 的正文" not in stranger.text


def test_a_share_link_cannot_use_project_id_as_a_path(client, tmp_path):
    """``project_id`` 会被拼进一条路径，公开路由上它必须先是一个已知的、合法的 id。"""

    outside = tmp_path.parent / "must-not-be-read"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / ".share-tokens.json").write_text(
        json.dumps({"leak": {"path": "secret.md", "theme": "light"}}), encoding="utf-8"
    )
    (outside / "secret.md").write_text("# 不该被读到\n这段在 vault 之外\n", encoding="utf-8")

    sneaky = client.get("/share/leak", params={"project_id": f"../{outside.name}"})

    assert sneaky.status_code == 404
    assert "这段在 vault 之外" not in sneaky.text


def test_the_public_share_lookup_writes_nothing(client):
    """一个公开的 404 不该顺手在库里建出默认项目，也不该建出目录。

    ``get_project_notes_dir`` reads the catalog with ``ensure_default=True``, which
    inserts the implicit default row — fine behind authentication, not on a route the
    whole internet can knock on. Asserted through the route, because that is where an
    anonymous caller actually reaches it.
    """

    vault_root = _vault_root(client)
    with StoryStateStore(vault_root, project_id="default")._connect() as connection:
        connection.execute("DELETE FROM projects WHERE id = ?", (main._story_project_id,))
        connection.commit()
    assert _project_rows(vault_root) == []

    anonymous = client.get("/share/nosuchtoken-at-all")

    assert anonymous.status_code == 404
    assert _project_rows(vault_root) == []
    assert not (vault_root / ".storyide" / "projects" / main._story_project_id).exists()
    with pytest.raises(StoryStateError):
        main._share_notes_root("also-unknown")


def _project_rows(vault_root: Path) -> list[tuple[str]]:
    with StoryStateStore(vault_root, project_id="default")._connect() as connection:
        return connection.execute("SELECT id FROM projects").fetchall()


def test_a_symlinked_recycle_bin_stops_the_deletion(client, tmp_path):
    """回收区目录被换成指向 vault 之外的符号链接时，删除必须停下来而不是跟进去。"""

    _create_project(client, "linked")
    _seed_documents(client, "linked")
    outside = tmp_path.parent / "outside-target"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "keep.md").write_text("不属于这个项目", encoding="utf-8")
    link_parent = _vault_root(client) / ".storyide" / "trash"
    target = link_parent / "linked"
    if target.exists():
        shutil.rmtree(target)
    target.symlink_to(outside, target_is_directory=True)

    refused = client.request("DELETE", "/api/story/projects/linked", json={"confirm": True})

    assert refused.status_code == 400
    assert "path is invalid" in refused.text
    assert (outside / "keep.md").read_text(encoding="utf-8") == "不属于这个项目"


def test_a_symlinked_project_storage_parent_stops_the_deletion(client, tmp_path):
    """项目目录的父级也必须留在 vault 内，不能先 resolve 再把外部目录当根。"""

    _create_project(client, "outside-project")
    outside = tmp_path.parent / "outside-projects"
    victim = outside / "outside-project" / "keep.md"
    victim.parent.mkdir(parents=True)
    victim.write_text("项目目录之外的文件", encoding="utf-8")

    projects_root = _vault_root(client) / ".storyide" / "projects"
    projects_root.rename(projects_root.with_name("projects-saved"))
    projects_root.symlink_to(outside, target_is_directory=True)

    refused = client.request(
        "DELETE", "/api/story/projects/outside-project", json={"confirm": True}
    )

    assert refused.status_code == 400, refused.text
    assert "path is invalid" in refused.text
    assert victim.read_text(encoding="utf-8") == "项目目录之外的文件"
    assert "outside-project" in {
        project["id"] for project in client.get("/api/story/projects").json()["projects"]
    }


@pytest.mark.parametrize("area", ("trash", "deliveries"))
def test_a_symlinked_auxiliary_storage_parent_stops_project_deletion(client, tmp_path, area):
    """回收区和交付目录的父级也不得把删除带出 vault。"""

    project_id = f"outside-{area}"
    _create_project(client, project_id)
    outside = tmp_path.parent / f"outside-{area}-root"
    victim = outside / project_id / "keep.md"
    victim.parent.mkdir(parents=True)
    victim.write_text("项目之外的辅助文件", encoding="utf-8")

    area_root = _vault_root(client) / ".storyide" / area
    area_root.mkdir(parents=True, exist_ok=True)
    area_root.rename(area_root.with_name(f"{area}-saved"))
    area_root.symlink_to(outside, target_is_directory=True)

    refused = client.request(
        "DELETE", f"/api/story/projects/{project_id}", json={"confirm": True}
    )

    assert refused.status_code == 400, refused.text
    assert "path is invalid" in refused.text
    assert victim.read_text(encoding="utf-8") == "项目之外的辅助文件"
    assert project_id in {
        project["id"] for project in client.get("/api/story/projects").json()["projects"]
    }


def test_deleting_a_project_removes_its_derived_index_rows(client):
    """索引是派生缓存，但它带 project_id：删除必须把本项目那几行一并带走。"""

    from backend.story_rag_index_repository import RagIndexRepository

    repositories = {}
    for project_id in ("alpha", "beta"):
        _create_project(client, project_id)
        store = StoryStateStore(_vault_root(client), project_id=project_id)
        repository = RagIndexRepository(store)
        repository.ensure_schema()
        repository.begin_generation(
            generation_id=f"generation-{project_id}",
            root_key=f"root-{project_id}",
            config_id="config-v1",
            space_id="space-v1",
            dimensions=4,
            expected_revision=0,
        )
        repositories[project_id] = repository

    deleted = client.request("DELETE", "/api/story/projects/alpha", json={"confirm": True})
    assert deleted.status_code == 200, deleted.text

    with repositories["alpha"].store._connect() as connection:
        for table in (
            "story_rag_index_heads",
            "story_rag_index_documents",
            "story_rag_index_vectors",
            "story_rag_index_tokens",
        ):
            remaining = connection.execute(
                f'SELECT count(*) FROM "{table}" WHERE project_id = ?', ("alpha",)
            ).fetchone()[0]
            assert remaining == 0, f"{table} 还留着 {remaining} 行已删除项目的索引数据"
        assert connection.execute(
            "SELECT count(*) FROM story_rag_index_heads WHERE project_id = 'beta'"
        ).fetchone()[0] == 1, "删除一个项目不得清理同库的另一个项目"
