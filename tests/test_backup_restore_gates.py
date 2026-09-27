"""T19 门禁：备份不许丢新字段、不许带走秘密、恢复出来的运行不许装成还活着。

三条都朝着「备份/恢复说的是同一件事」这个方向：清单里没记的表不等于丢不了，
包里少了一行也不等于没人发现。每条都配一个反方向的看守，免得把「能恢复」修成
「什么都恢复不了」。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from backend.agent_store import AgentStore
from backend.ai import get_model_settings, update_model_settings
from backend.provider_credentials import _CONFIG_FILE_ENV
from backend.story_backup import (
    BackupError,
    create_story_backup,
    restore_story_backup,
)
from backend.story_state import StoryStateStore

ARTIFACT_BODY = "夜色压下来，灯塔还在转。"
RESTORED_DB = Path(".storyide") / "story.sqlite3"


def _project(tmp_path: Path, project_id: str) -> StoryStateStore:
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id=project_id, name="恢复门禁")
    return StoryStateStore(tmp_path, project_id=project_id)


def _stage_artifact(store: StoryStateStore) -> tuple[AgentStore, str, str]:
    """One complete turn through the same calls the service makes."""

    agent = AgentStore(store)
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="req-gate", prompt="写一段")
    claimed = agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    result = agent.finalize_success(
        attempt_id=claimed["id"],
        assistant_text=ARTIFACT_BODY,
        result_history=[],
        worker_id="worker",
        lease_token=claimed["lease_token"],
        artifact={"kind": "assistant_answer"},
    )
    return agent, session["id"], result["artifact"]["artifact_id"]


def _rewrite_zip(source: Path, target: Path, *, member: str, data: bytes) -> None:
    with zipfile.ZipFile(source) as reader, zipfile.ZipFile(target, "w") as writer:
        for name in reader.namelist():
            writer.writestr(name, data if name == member else reader.read(name))


def _manifest(artifact: Path) -> dict:
    with zipfile.ZipFile(artifact) as archive:
        return json.loads(archive.read("manifest.json"))


# ── 新字段不丢 ─────────────────────────────────────────────────────────────


def _outside_vault_credentials(monkeypatch, tmp_path: Path) -> None:
    """Point the credential store out of the vault, the way the default path does.

    The conftest default is ``tmp_path/agent/providers.json`` and these tests use
    ``tmp_path`` as the vault, so writing provider settings would otherwise trip the
    secret guard below — which is the guard working, not these tests' subject.
    """

    monkeypatch.setenv(_CONFIG_FILE_ENV, str(tmp_path.parent / f"{tmp_path.name}-credentials" / "providers.json"))


def test_the_manifest_names_every_table_the_current_code_fills(tmp_path, monkeypatch):
    """A count the manifest never took cannot be checked on restore."""

    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-counts")
    _stage_artifact(store)
    update_model_settings(store, provider="deepseek", model="deepseek-v4-flash")
    artifact = create_story_backup(store, tmp_path, tmp_path / "counts.zip")

    counts = _manifest(artifact)["counts"]
    assert counts["agent_v2_artifacts"] == 1
    # The author's provider choice is project state too; a restore that lost it would
    # report a healthy backup and the settings panel would come back as `offline`.
    assert counts["story_model_settings"] == 1


def test_the_author_provider_choice_comes_back_from_the_archive(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-settings")
    update_model_settings(store, provider="glm", model="glm-5.2")
    artifact = create_story_backup(store, tmp_path, tmp_path / "settings.zip")

    restored = tmp_path / "restored-settings"
    restore_story_backup(artifact, restored, project_id="gate-settings")

    settings = get_model_settings(StoryStateStore(restored, project_id="gate-settings"))
    assert settings["provider"] == "glm"
    assert settings["model"] == "glm-5.2"


def test_a_deletable_counts_line_is_not_a_deletable_claim(tmp_path):
    """Deleting a count without deleting the manifest's claim that it counted must fail."""

    store = _project(tmp_path, "gate-claim")
    _stage_artifact(store)
    artifact = create_story_backup(store, tmp_path, tmp_path / "claim.zip")

    manifest = _manifest(artifact)
    assert manifest["counted_tables"] == sorted(manifest["counts"])
    dropped = manifest["counts"].pop("agent_v2_artifacts")
    assert dropped == 1
    forged = tmp_path / "edited.zip"
    _rewrite_zip(artifact, forged, member="manifest.json", data=json.dumps(manifest).encode("utf-8"))

    with pytest.raises(BackupError) as refused:
        restore_story_backup(forged, tmp_path / "restored-claim", project_id="gate-claim")
    assert "counts do not match" in str(refused.value)


def test_a_backup_taken_before_artifacts_were_counted_still_restores_them(tmp_path):
    """「新字段不丢」的真形状：清单没记这一表，包里的那一行仍然必须回到磁盘上。

    A backup taken between T15 and T19 carries artifact rows while its manifest says
    nothing about the table — and honestly says nothing, because that program had no
    ``counted_tables`` field to omit. Refusing such a backup over a missing counter is
    the failure mode T09 already ruled unacceptable ("旧备份恢复不了").
    """

    store = _project(tmp_path, "gate-old")
    agent, session_id, artifact_id = _stage_artifact(store)
    artifact = create_story_backup(store, tmp_path, tmp_path / "old.zip")

    legacy = tmp_path / "pre-t19.zip"
    manifest = _manifest(artifact)
    dropped = manifest["counts"].pop("agent_v2_artifacts")
    # Guard the premise: the archive really did carry the row we are about to test.
    assert dropped == 1
    manifest["counted_tables"].remove("agent_v2_artifacts")
    payload = json.dumps(manifest).encode("utf-8")
    _rewrite_zip(artifact, legacy, member="manifest.json", data=payload)

    restored = tmp_path / "restored-old"
    report = restore_story_backup(legacy, restored, project_id="gate-old")

    row = AgentStore(StoryStateStore(restored, project_id="gate-old")).get_artifact(
        artifact_id, session_id=session_id
    )
    assert row["content"] == ARTIFACT_BODY
    assert row["content_sha256"] == hashlib.sha256(ARTIFACT_BODY.encode("utf-8")).hexdigest()
    assert report["counts"]["agent_v2_artifacts"] == 1


def test_restore_refuses_an_archive_whose_database_lost_the_artifact_row(tmp_path):
    """The other half: rows the manifest promised and the database lacks stay refused."""

    store = _project(tmp_path, "gate-loss")
    _stage_artifact(store)
    artifact = create_story_backup(store, tmp_path, tmp_path / "loss.zip")

    database = tmp_path / "lossy.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        original = archive.read("story.sqlite3")
        database.write_bytes(original)
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("DELETE FROM agent_v2_artifacts")
    connection.commit()
    # Close it: a WAL left open means the main file has not been rewritten yet, and a
    # "tampered" archive that is byte-identical to the original proves nothing.
    connection.close()
    tampered_bytes = database.read_bytes()
    assert tampered_bytes != original
    # A "lossy archive" has to be internally consistent, or this only proves the
    # checksum gate works: re-sign the member so the manifest still promises one
    # artifact row while the database inside the zip has none.
    manifest = _manifest(artifact)
    assert manifest["counts"]["agent_v2_artifacts"] == 1
    manifest["files"]["story.sqlite3"] = {
        "sha256": hashlib.sha256(tampered_bytes).hexdigest(),
        "size": len(tampered_bytes),
    }
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(artifact) as reader, zipfile.ZipFile(tampered, "w") as writer:
        for name in reader.namelist():
            if name == "story.sqlite3":
                writer.writestr(name, tampered_bytes)
            elif name == "manifest.json":
                writer.writestr(name, json.dumps(manifest).encode("utf-8"))
            else:
                writer.writestr(name, reader.read(name))

    with pytest.raises(BackupError) as refused:
        restore_story_backup(tampered, tmp_path / "restored-loss", project_id="gate-loss")
    assert "counts do not match" in str(refused.value)


# ── 秘密不进备份 ───────────────────────────────────────────────────────────


def test_a_credential_file_inside_the_vault_refuses_the_backup(tmp_path, monkeypatch):
    """打包只认「notes 树里的文件都是正文」，所以秘密进来了必须当场拒绝。

    The default credential path is outside the vault; an operator who points it inside
    would otherwise get an archive that carries the key file and its Fernet sibling.
    Refusing is the only option that cannot lose author data quietly.
    """

    store = _project(tmp_path, "gate-secret")
    credentials = tmp_path / "agent" / "providers.json"
    credentials.parent.mkdir(parents=True, exist_ok=True)
    credentials.write_text(
        json.dumps({"providers": {"deepseek": {"api_key": "sk-live-secret"}}}), encoding="utf-8"
    )
    key_file = credentials.with_name("providers.key")
    key_file.write_text("fernet-key-material", encoding="utf-8")
    monkeypatch.setenv(_CONFIG_FILE_ENV, str(credentials))

    destination = tmp_path / "secret.zip"
    with pytest.raises(BackupError) as refused:
        create_story_backup(store, tmp_path, destination)
    assert _CONFIG_FILE_ENV in str(refused.value)
    assert not destination.exists()


def test_a_vault_without_credentials_backs_up_unchanged(tmp_path, monkeypatch):
    """The guard must not become a reason the author cannot back up their work."""

    store = _project(tmp_path, "gate-clean")
    _stage_artifact(store)
    monkeypatch.setenv(_CONFIG_FILE_ENV, str(tmp_path.parent / "outside-vault" / "providers.json"))

    artifact = create_story_backup(store, tmp_path, tmp_path / "clean.zip")

    names = set(zipfile.ZipFile(artifact).namelist())
    assert "story.sqlite3" in names
    assert _manifest(artifact)["counts"]["agent_v2_artifacts"] == 1


def test_the_engine_directory_never_enters_the_archive(tmp_path):
    """Deliveries, trash and the live database are engine state, not 正文."""

    store = _project(tmp_path, "gate-engine")
    deliveries = tmp_path / ".storyide" / "deliveries" / "gate-engine"
    deliveries.mkdir(parents=True, exist_ok=True)
    (deliveries / "delivery_1.md").write_text("交付正文", encoding="utf-8")

    artifact = create_story_backup(store, tmp_path, tmp_path / "engine.zip")

    names = set(zipfile.ZipFile(artifact).namelist())
    assert not any(".storyide" in name or "delivery_1.md" in name for name in names)


def test_a_backup_snapshot_is_a_self_contained_file(tmp_path, monkeypatch):
    """The archived database must be complete on its own, without a WAL beside it.

    Only ``story.sqlite3`` goes into the ZIP. If the snapshot's newest frames are still
    sitting in a sidecar when the file is moved into place, that sidecar is named for a
    path that no longer exists and the archive silently predates the author's work.
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-standalone")
    store.create_entity(kind="character", name="最近写的人物", summary="最后一次提交")

    snapshot = tmp_path / "snap.sqlite3"
    store.backup_to(snapshot)

    assert [path.name for path in tmp_path.glob("snap.sqlite3-*")] == []
    artifact = create_story_backup(store, tmp_path, tmp_path / "standalone.zip")
    inner_dir = tmp_path / "extracted"
    inner_dir.mkdir()
    with zipfile.ZipFile(artifact) as archive:
        (inner_dir / "story.sqlite3").write_bytes(archive.read("story.sqlite3"))
    # Extracted into a directory of its own, so there is no sidecar it could lean on:
    # what this file answers with is what the archive actually preserved.
    with sqlite3.connect(inner_dir / "story.sqlite3") as connection:
        rows = connection.execute("SELECT name FROM entities WHERE project_id = 'gate-standalone'").fetchall()
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    assert ("最近写的人物",) in rows
    assert integrity == "ok"




# ── 一个项目的包必须只是这个项目 ──────────────────────────────────────────


def _two_projects(tmp_path: Path) -> tuple[StoryStateStore, StoryStateStore, Path]:
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="甲")
    catalog.create_project(project_id="beta", name="乙")
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    return alpha, beta, tmp_path / ".storyide" / "projects" / "alpha" / "notes"


def test_a_project_backup_carries_no_rows_from_another_project(tmp_path, monkeypatch):
    """一个 vault 里所有项目共用一个 sqlite 文件，整库快照因此会带走别人的稿子。

    The backup is handed around as *this* project's data, so another project's rows are
    a leak rather than a convenience — and restoring the archive would republish them.
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, notes = _two_projects(tmp_path)
    alpha.create_entity(kind="character", name="甲的人物", summary="只在甲的包里")
    beta.create_entity(kind="character", name="乙的人物", summary="乙的秘密")
    AgentStore(beta).create_session()
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "a.md").write_text("# 甲\n", encoding="utf-8")

    artifact = create_story_backup(alpha, notes, tmp_path / "alpha.zip")

    inner = tmp_path / "inner.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        assert set(archive.namelist()) == {"manifest.json", "story.sqlite3", "documents/a.md"}
        inner.write_bytes(archive.read("story.sqlite3"))
        leaked = [
            name
            for name in archive.namelist()
            if "乙的秘密" in archive.read(name).decode("utf-8", "ignore")
        ]
    with sqlite3.connect(inner) as connection:
        owners = {row[0] for row in connection.execute("SELECT DISTINCT project_id FROM entities").fetchall()}
        projects = {row[0] for row in connection.execute("SELECT id FROM projects").fetchall()}
        agent_sessions = connection.execute("SELECT COUNT(*) FROM agent_v2_sessions").fetchone()[0]
    assert owners == {"alpha"}
    assert projects == {"alpha"}
    assert agent_sessions == 0
    assert leaked == []


def test_the_manifest_counts_describe_the_archive_not_the_live_vault(tmp_path, monkeypatch):
    """The numbers are the restore's only description of what the package holds."""

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, notes = _two_projects(tmp_path)
    alpha.create_entity(kind="character", name="甲的人物", summary="甲")
    beta.create_entity(kind="character", name="乙的人物", summary="乙")
    beta.create_chapter(title="乙的章节", note_path="章节/乙.md")

    artifact = create_story_backup(alpha, notes, tmp_path / "twin.zip")

    inner = tmp_path / "inner2.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        inner.write_bytes(archive.read("story.sqlite3"))
        counts = json.loads(archive.read("manifest.json"))["counts"]
    with sqlite3.connect(inner) as connection:
        for table, promised in counts.items():
            actual = connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE project_id IN (?, ?)',
                ("alpha", "__global__"),
            ).fetchone()[0]
            assert actual == promised, table


def test_a_restored_project_sees_only_its_own_data(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, notes = _two_projects(tmp_path)
    alpha.create_entity(kind="character", name="甲的人物", summary="甲")
    beta.create_entity(kind="character", name="乙的人物", summary="乙")
    artifact = create_story_backup(alpha, notes, tmp_path / "solo.zip")

    restored = tmp_path / "restored-solo"
    restore_story_backup(artifact, restored, project_id="alpha")

    store = StoryStateStore(restored, project_id="alpha")
    assert store.get_project()["id"] == "alpha"
    assert [row["name"] for row in store.list_entities()] == ["甲的人物"]




# ── 未知运行不盲重放 ───────────────────────────────────────────────────────


def test_a_restored_project_does_not_present_an_interrupted_run_as_still_running(tmp_path):
    """A lease copied out of a backup belongs to a process that no longer exists.

    ``recover_incomplete_turns`` only converges runs whose lease already expired, so
    restoring a project mid-run leaves a turn that reads as live — and an archivable
    session refuses to archive while it is. ``story_jobs`` is sanitized on restore for
    the same reason; the Agent v2 tables were the gap.
    """

    store = _project(tmp_path, "gate-live")
    agent = AgentStore(store)
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="req-live", prompt="写一段")
    claimed = agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed["status"] == "running"

    artifact = create_story_backup(store, tmp_path, tmp_path / "live.zip")
    restored = tmp_path / "restored-live"
    restore_story_backup(artifact, restored, project_id="gate-live")

    with sqlite3.connect(restored / RESTORED_DB) as connection:
        running_turns = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_turns WHERE project_id = ? AND status = 'running'",
            ("gate-live",),
        ).fetchone()[0]
        live_leases = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_attempts"
            " WHERE project_id = ? AND status = 'running' AND lease_expires_at > datetime('now')",
            ("gate-live",),
        ).fetchone()[0]
    assert running_turns == 0
    assert live_leases == 0


def test_a_restored_run_is_not_retried_on_its_own(tmp_path):
    """Nothing replays the unknown run: it must be reported, not resumed."""

    store = _project(tmp_path, "gate-replay")
    agent = AgentStore(store)
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="req-replay", prompt="写一段")
    claimed = agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")

    artifact = create_story_backup(store, tmp_path, tmp_path / "replay.zip")
    restored = tmp_path / "restored-replay"
    restore_story_backup(artifact, restored, project_id="gate-replay")

    restored_agent = AgentStore(StoryStateStore(restored, project_id="gate-replay"))
    # A restored attempt is neither claimable nor re-queued: the author decides.
    assert restored_agent.claim_attempt(claimed["id"], worker_id="another") is None
    row = restored_agent.get_turn(turn["id"])
    assert row["status"] == "outcome_unknown"
    assert row["error_code"] == "recovery_required"


def test_a_restored_project_answers_the_position_queries_it_was_backed_up_with(tmp_path, monkeypatch):
    """K07 的最后一跳：ZIP → 恢复到新目录 → 恢复出来的项目当场能用 K03 那几张新表。

    归档侧（从副本直接读 SQL）早有证据；**发布侧**在 Windows 上一直走不到 ——
    最终目录改名那步停在 WinError 5（根因见 DEV-20260926-016），所以
    "新表端到端恢复"这句话此前不能在本机说。这一条把它写成判据，并且只用
    产品自己的读法问（位置、先后/因果边、关系阶段、事件、故事线节点），
    不去手扒 SQL —— 扒得到 SQL 不等于答得回来。
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, _beta, notes = _two_projects(tmp_path)
    chapter = alpha.create_chapter(note_path="章节/0001.md", title="第1章", status="completed")
    first = alpha.create_position(label="第1章·灯灭", ordinal=10, chapter_id=chapter["id"])
    second = alpha.create_position(label="第2章·开舱", ordinal=20)
    alpha.add_position_precedence(before_position_id=first["id"], after_position_id=second["id"])
    alpha.add_position_cause(source_position_id=first["id"], target_position_id=second["id"], note="灯灭迫使开舱")
    left = alpha.create_entity(kind="faction", name="潮线帮")["id"]
    right = alpha.create_entity(kind="faction", name="盐帮")["id"]
    relationship = alpha.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    alpha.add_relationship_episode(
        relationship["id"], status="ended", start_position_id=first["id"], end_position_id=second["id"]
    )
    event = alpha.create_event(title="账簿被翻出", position_id=second["id"])
    thread = alpha.create_thread(title="盐债线")
    plant = alpha.add_thread_node(thread["id"], stage="plant", position_id=first["id"])
    payoff = alpha.add_thread_node(thread["id"], stage="payoff", event_id=event["id"], position_id=second["id"])

    artifact = create_story_backup(alpha, notes, tmp_path / "positions.zip")
    # 先记下打包前产品自己怎么答（`end_position_id` 是**排他**的：到第二幕那一点关系已经结束，
    # 所以 at=second 答 unknown 是对的语义，不是丢数据）。恢复后必须答得一模一样。
    before_covered = alpha.relationship_episode_at(relationship["id"], at_position_id=first["id"])
    before_gap = alpha.relationship_episode_at(relationship["id"], at_position_id=second["id"])
    restored = tmp_path / "restored-positions"
    restore_story_backup(artifact, restored, project_id="alpha")

    reopened = StoryStateStore(restored, project_id="alpha")
    assert [item["label"] for item in reopened.list_positions()] == ["第1章·灯灭", "第2章·开舱"], (
        "位置表回来了但顺序/内容不对：恢复后的导航面会讲成另一个故事"
    )
    order = reopened.position_order(first["id"])
    assert [item["id"] for item in order["causes"]] == [second["id"]], "因果边没跟过来（它与先后边分开存）"
    assert [item["id"] for item in order["after"]] == [second["id"]], "先后边没跟过来"
    assert reopened.relationship_episode_at(relationship["id"], at_position_id=first["id"]) == before_covered
    assert reopened.relationship_episode_at(relationship["id"], at_position_id=second["id"]) == before_gap
    assert before_covered["status"] == "ended", "夹具没造出被覆盖的那一段，上面两条相等就是空断言"
    assert reopened.get_event(event["id"])["title"] == "账簿被翻出"
    assert reopened.get_thread(thread["id"])["title"] == "盐债线"
    for node_id, stage in ((plant["id"], "plant"), (payoff["id"], "payoff")):
        node = reopened.get_thread_node(node_id)
        assert node is not None and node["stage"] == stage, f"故事线节点没跟着恢复：{node_id} / {stage}"


def test_a_restored_project_still_reads_its_conversation_and_its_commit_history(tmp_path, monkeypatch):
    """K01 §8-1 那句"恢复承诺覆盖到哪一层"要正面证据：行数对上 ≠ **读得回来**。

    对账清单看的是每张表有几行；这一条读的是两处"必须按原样问得回来"的界面 ——
    会话时间线（session / turn / 事件 / 产物）与 Story Commit 历史（提交列表 + 一次差分）。
    缺任何一层，作者看到的就是一份"清单说完整、界面却是空的"的恢复。
    """
    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-history")
    agent, session_id, artifact_id = _stage_artifact(store)
    # 顺序照 `diff_commit` 的语义来：它比的是"那次提交 → 现在的库"，所以先立基线再改动，
    # 否则差分是空的，这条判据就只是在量"什么也没发生"。
    commit = store.create_commit(message="恢复门禁的起点")
    entity = store.create_entity(kind="character", name="示例人物")
    before_commits = [row["id"] for row in store.list_commits()]

    artifact = create_story_backup(store, tmp_path, tmp_path / "history.zip")
    restored = tmp_path / "restored-history"
    restore_story_backup(artifact, restored, project_id="gate-history")

    back = StoryStateStore(restored, project_id="gate-history")
    timeline = AgentStore(back).get_timeline(session_id, after=0, limit=50)
    assert [turn["prompt"] for turn in timeline["turns"]] == ["写一段"], timeline["turns"]
    assert ARTIFACT_BODY in json.dumps(timeline, ensure_ascii=False), (
        "恢复后的时间线读不回那一轮的正文：作者会看到一条空的对话"
    )
    assert timeline["events"], "恢复后事件流是空的（对外读的那半没跟过来）"
    assert commit["id"] in [row["id"] for row in back.list_commits()], "Story Commit 历史没跟着恢复"
    assert [row["id"] for row in back.list_commits()] == before_commits, "提交顺序变了"
    diff = back.diff_commit(commit["id"])
    assert [row["id"] for row in diff["entities"]["added"]] == [entity["id"]], (
        f"差分读不回那一笔新增：{diff['entities']}"
    )
