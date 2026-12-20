"""T18: 故事工作面 —— 设定/关系写入的读写范围。

交接表第 83 行的门禁之一是「读写范围清楚」。这一文件守的是最窄的一条：Agent 与
界面之外的**设定写入也必须在同一套文档写入纪律之内**。T17 已经查明「谁都能改登记章节
的正文而不留版本」是真会丢正文的（`DocumentService` 之外的 `save_note` 既不看章节也不
做 CAS），而设定文档恰好就是普通的 markdown 文件 —— 作者完全可以把一章存成 `人物.md`
（设定条目的固定路径，见 `story_knowledge.STORY_ENTRY_DEFINITIONS`）。

被断言锁住的事实：
1. 结构化设定落进 markdown 时，作者已有正文一字不少。
2. 目标若是登记章节，这一笔必须多出 `chapter_revisions` 一行（与 T17 的写入层同口径）。
3. 目标不是章节时，不得凭空造出版本行。
"""

from pathlib import Path

import pytest

from backend.document_service import DocumentService
from backend.story_documents import content_fingerprint
from backend.story_knowledge import delete_story_record, sync_story_record
from backend.story_state import StoryRevisionError, StoryStateStore


def _vault(tmp_path, *, chapter_at: str | None):
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    chapter = None
    if chapter_at is not None:
        author_text = "# 第一章\n她推门进来，没有回头。\n"
        (root / chapter_at).write_text(author_text, encoding="utf-8")
        chapter = store.create_chapter(
            note_path=chapter_at,
            title="第一章",
            content_hash=content_fingerprint(author_text),
            content_length=len(author_text),
        )
    return store, root, chapter


def _character(store):
    return store.create_entity(kind="character", name="林九", summary="调查者", aliases=["小九"])


def test_a_setting_written_into_a_registered_chapter_leaves_a_chapter_revision(tmp_path):
    store, root, chapter = _vault(tmp_path, chapter_at="人物.md")
    entity = _character(store)
    before = len(store.list_chapter_revisions(chapter["id"]))

    result = sync_story_record(root, store, "entity", entity)

    written = (root / "人物.md").read_text(encoding="utf-8")
    assert result["path"] == "人物.md"
    # 作者的那一句必须还在：设定是追加，不是覆盖。
    assert "她推门进来，没有回头。" in written
    assert entity["name"] in written
    after = store.list_chapter_revisions(chapter["id"])
    assert len(after) == before + 1, "登记章节的正文被改了，却没有任何版本记录"
    assert after[-1]["content_hash"] == content_fingerprint(written)


def test_a_setting_written_into_an_ordinary_document_creates_no_chapter_revision(tmp_path):
    store, root, _ = _vault(tmp_path, chapter_at=None)
    entity = _character(store)

    sync_story_record(root, store, "entity", entity)

    assert "人物.md" in {path.name for path in root.glob("*.md")}
    # 控制组：没有章节登记，就不该有版本行，也不该有 journal 之外的副作用。
    assert store.list_chapters() == []
    documents = DocumentService(store=store, notes_root=root)
    assert documents.operation_status("op-does-not-exist") is None


def test_deleting_an_entity_cleans_target_references_only_in_its_project_and_keeps_media(tmp_path):
    store, root, _ = _vault(tmp_path, chapter_at=None)
    other_project = StoryStateStore(tmp_path, project_id="beta")
    target = _character(store)
    keep = store.create_entity(kind="place", name="青石巷")
    knower = store.create_entity(kind="character", name="旁观者")
    beta_knower = other_project.create_entity(kind="character", name="异项目旁观者")
    target_fact = store.create_fact(
        subject_entity_id=target["id"], predicate="拥有", object_value="旧宅"
    )
    keep_fact = store.create_fact(
        subject_entity_id=keep["id"], predicate="位于", object_value="城中"
    )
    target_relationship = store.create_relationship(
        source_entity_id=target["id"], target_entity_id=keep["id"], relation_type="located_in"
    )

    store.record_cognition(
        knower["id"], record_type="entity", record_id=target["id"], stance="knows", content="目标认知"
    )
    store.record_cognition(
        knower["id"], record_type="entity", record_id=keep["id"], stance="knows", content="保留认知"
    )
    store.record_disclosure(record_type="entity", record_id=target["id"], audience="reader")
    store.record_disclosure(record_type="entity", record_id=keep["id"], audience="reader")
    store.record_disclosure(
        record_type="entity", record_id=keep["id"], audience=target["id"]
    )
    store.record_cognition(
        knower["id"], record_type="relationship", record_id=target_relationship["id"],
        stance="knows", content="关系认知",
    )
    store.record_disclosure(
        record_type="relationship", record_id=target_relationship["id"], audience="reader"
    )
    with other_project._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_cognitions (
                id, project_id, knower_entity_id, record_type, record_id, stance, content,
                created_at, updated_at
            ) VALUES (?, ?, ?, 'entity', ?, 'knows', '异项目认知', 'test', 'test')
            """,
            (other_project._new_id("cog"), other_project.project_id, beta_knower["id"], target["id"]),
        )
        connection.execute(
            """
            INSERT INTO story_disclosures (
                id, project_id, record_type, record_id, audience, created_at, updated_at
            ) VALUES (?, ?, 'entity', ?, 'reader', 'test', 'test')
            """,
            (other_project._new_id("disc"), other_project.project_id, target["id"]),
        )
        connection.execute(
            """
            INSERT INTO story_assets (
                id, project_id, record_type, record_id, role, media_path, label, created_at, updated_at
            ) VALUES (?, ?, 'entity', ?, 'portrait', 'portrait.png', '', 'test', 'test')
            """,
            (other_project._new_id("asset"), other_project.project_id, target["id"]),
        )
        connection.execute(
            """
            INSERT INTO story_visibility_grants (
                id, project_id, record_type, record_id, entity_id, created_at, updated_at
            ) VALUES (?, ?, 'fact', ?, ?, 'test', 'test')
            """,
            (
                other_project._new_id("grant"), other_project.project_id,
                target_fact["id"], beta_knower["id"],
            ),
        )
    store.add_visibility_grant(record_type="fact", record_id=target_fact["id"], entity_id=knower["id"])
    store.add_visibility_grant(record_type="fact", record_id=keep_fact["id"], entity_id=knower["id"])
    store.add_visibility_grant(
        record_type="relationship", record_id=target_relationship["id"], entity_id=knower["id"]
    )
    media = root / "portrait.png"
    media.write_bytes(b"preserve uploaded media")
    store.add_asset(
        record_type="entity", record_id=target["id"], role="portrait", media_path="portrait.png"
    )
    store.add_asset(record_type="entity", record_id=keep["id"], role="portrait", media_path="portrait.png")
    store.add_asset(
        record_type="relationship", record_id=target_relationship["id"],
        role="portrait", media_path="portrait.png",
    )

    delete_story_record(
        root, store, "entity", target["id"], expected_revision_id=target["revision_id"]
    )

    assert store.list_cognitions(record_type="entity", record_id=target["id"]) == []
    assert len(store.list_cognitions(record_type="entity", record_id=keep["id"])) == 1
    assert len(other_project.list_cognitions(record_type="entity", record_id=target["id"])) == 1
    assert store.list_cognitions(
        record_type="relationship", record_id=target_relationship["id"]
    ) == []
    assert store.list_disclosures(record_type="entity", record_id=target["id"]) == []
    assert len(store.list_disclosures(record_type="entity", record_id=keep["id"])) == 1
    assert len(other_project.list_disclosures(record_type="entity", record_id=target["id"])) == 1
    assert store.list_disclosures(
        record_type="relationship", record_id=target_relationship["id"]
    ) == []
    assert store.list_visibility_grants(record_type="fact", record_id=target_fact["id"]) == []
    assert len(store.list_visibility_grants(record_type="fact", record_id=keep_fact["id"])) == 1
    assert len(other_project.list_visibility_grants(record_type="fact", record_id=target_fact["id"])) == 1
    assert store.list_visibility_grants(
        record_type="relationship", record_id=target_relationship["id"]
    ) == []
    assert store.list_assets(record_type="entity", record_id=target["id"]) == []
    assert len(store.list_assets(record_type="entity", record_id=keep["id"])) == 1
    assert len(other_project.list_assets(record_type="entity", record_id=target["id"])) == 1
    assert store.list_assets(record_type="relationship", record_id=target_relationship["id"]) == []
    assert media.read_bytes() == b"preserve uploaded media"


def test_world_delete_refusal_keeps_relationship_fact_and_markdown_untouched(tmp_path):
    store, root, _ = _vault(tmp_path, chapter_at=None)
    world = store.create_entity(kind="world", name="示例世界")
    character = store.create_entity(kind="character", name="旅人")
    rule = store.create_entity(kind="world_rule", name="灵气规则")
    store.set_world_rule_owner(
        rule["id"], world["id"], expected_revision_id=rule["revision_id"]
    )
    rule = store.get_entity(rule["id"])
    relationship = store.create_relationship(
        source_entity_id=world["id"], target_entity_id=character["id"], relation_type="contains"
    )
    fact = store.create_fact(
        subject_entity_id=world["id"], predicate="规则", object_value="灵气充盈"
    )
    sync_story_record(root, store, "entity", world)
    sync_story_record(root, store, "entity", rule)
    sync_story_record(root, store, "relationship", relationship)
    sync_story_record(root, store, "fact", fact)
    snapshots = {
        path: path.read_text(encoding="utf-8")
        for path in (root / "世界.md", root / "关系.md")
        if path.exists()
    }

    with pytest.raises(StoryRevisionError, match="world_has_rules"):
        delete_story_record(
            root, store, "entity", world["id"], expected_revision_id=world["revision_id"]
        )

    assert store.get_entity(world["id"]) is not None
    assert store.get_entity(rule["id"]) is not None
    assert store.get_relationship(relationship["id"]) is not None
    assert store.get_fact(fact["id"]) is not None
    assert {path: path.read_text(encoding="utf-8") for path in snapshots} == snapshots


def test_creating_a_missing_story_document_gives_it_an_identity_and_a_revision(tmp_path):
    """建档也必须走写入层。

    章节登记可以指向一个此刻不在磁盘上的路径（作者删掉了那份 markdown），此时设定同步
    会把模板**新建**出来 —— 章节的可见正文从「无」变成「有」。这一笔若走裸 `save_note`，
    文档表里没有它的身份、章节版本里也没有它。
    """
    store, root, chapter = _vault(tmp_path, chapter_at="人物.md")
    (root / "人物.md").unlink()
    entity = _character(store)

    result = sync_story_record(root, store, "entity", entity)

    assert result["document_created"] is True
    assert store.list_chapter_revisions(chapter["id"]) != []
    documents = DocumentService(store=store, notes_root=root)
    by_path = {document["path"]: document for document in documents.list_documents()}
    assert "人物.md" in by_path, "新建的设定文档没有稳定身份"
    assert by_path["人物.md"]["document_id"]


def test_scaffolding_a_story_document_for_a_chapter_path_keeps_the_chapter_informed(tmp_path):
    """`POST /api/story/scaffold` 单独被调用时也必须走写入层。

    这条与上一条不同：这里没有紧随其后的追加写来"顺手"补身份与版本行，所以裸
    `save_note` 会留下一份既没有 `documents` 身份、也没有章节版本的正文。
    """
    from backend.story_knowledge import ensure_story_entry

    store, root, chapter = _vault(tmp_path, chapter_at="人物.md")
    (root / "人物.md").unlink()

    result = ensure_story_entry(root, "entities", store)

    assert result["created"] is True
    assert (root / "人物.md").exists()
    documents = DocumentService(store=store, notes_root=root)
    paths = {document["path"] for document in documents.list_documents()}
    assert "人物.md" in paths, "脚手架新建的正文没有稳定身份"
    assert store.list_chapter_revisions(chapter["id"]) != [], "章节的可见正文凭空出现却没有版本行"


def test_an_author_who_saved_in_between_is_not_overwritten_by_a_setting(tmp_path, monkeypatch):
    """设定写入带 CAS：读到写之间作者存过一版，就必须明确报错而不是盖上去。

    注入的是「作者在中间保存了」这一件事本身（改磁盘），CAS、错误与版本行都由真实的
    `DocumentService.save_path` 给出 —— 不是拿实现和自己比对。
    """
    from backend.document_service import DocumentService as RealService
    from backend.story_knowledge import StoryStateError as _Err

    store, root, chapter = _vault(tmp_path, chapter_at="人物.md")
    entity = _character(store)
    original = RealService.save_path
    author_version = "# 第一章\n她在门口停住了。\n"

    def save_after_an_author_wrote(self, relative_path, content, **kwargs):
        (root / relative_path).write_text(author_version, encoding="utf-8")
        return original(self, relative_path, content, **kwargs)

    monkeypatch.setattr(RealService, "save_path", save_after_an_author_wrote)
    with pytest.raises(_Err) as raised:
        sync_story_record(root, store, "entity", entity)

    assert "fingerprint" in str(raised.value).lower()
    # 作者那一版留在磁盘上：被拒的设定写入既没盖掉它，也没多出一行版本。
    assert (root / "人物.md").read_text(encoding="utf-8") == author_version
    assert len(store.list_chapter_revisions(chapter["id"])) == 1


def test_deleting_a_character_removes_its_block_with_a_chapter_revision(tmp_path):
    """删掉一条设定同样会改作者的文档：那一笔也必须留版本。"""
    store, root, chapter = _vault(tmp_path, chapter_at="人物.md")
    entity = _character(store)
    sync_story_record(root, store, "entity", entity)
    revisions = len(store.list_chapter_revisions(chapter["id"]))

    delete_story_record(
        root, store, "entity", entity["id"], expected_revision_id=entity["revision_id"]
    )

    after = (root / "人物.md").read_text(encoding="utf-8")
    assert f"<!-- storyide:entity:{entity['id']} -->" not in after
    assert "她推门进来，没有回头。" in after
    assert len(store.list_chapter_revisions(chapter["id"])) == revisions + 1


def test_a_failed_delete_rollback_does_not_eat_a_concurrent_author_commit(tmp_path, monkeypatch):
    """回滚只准撤销自己那一笔（审计 F05 的口径），不能把作者刚存的那版盖掉。"""
    store, root, _ = _vault(tmp_path, chapter_at="人物.md")
    entity = _character(store)
    sync_story_record(root, store, "entity", entity)
    author_new = "# 第一章\n她推门进来，没有回头。\n（作者刚补的结尾）\n"

    def exploding_delete(*args, **kwargs):
        (root / "人物.md").write_text(author_new, encoding="utf-8")
        raise RuntimeError("模拟：结构化行删除失败")

    monkeypatch.setattr(store, "delete_entity", exploding_delete)
    with pytest.raises(RuntimeError):
        delete_story_record(
            root, store, "entity", entity["id"], expected_revision_id=entity["revision_id"]
        )

    assert "（作者刚补的结尾）" in (root / "人物.md").read_text(encoding="utf-8")


def test_a_rollback_puts_the_chapter_back_on_its_revision_chain(tmp_path, monkeypatch):
    """回滚之后，章节记录的内容哈希必须重新等于磁盘上的那一版。

    撤销若不接版本链，章节行就停在「我们加过块」的那一版上，而磁盘已经回到原版 ——
    此后任何按 `expected_revision_id` 或指纹判断的写都会与一个不存在的版本比对。
    """
    store, root, chapter = _vault(tmp_path, chapter_at="人物.md")
    entity = _character(store)
    sync_story_record(root, store, "entity", entity)
    with_block = (root / "人物.md").read_text(encoding="utf-8")
    revisions_before = len(store.list_chapter_revisions(chapter["id"]))

    def exploding_delete(*args, **kwargs):
        raise RuntimeError("模拟：结构化行删除失败，且期间无人动过磁盘")

    monkeypatch.setattr(store, "delete_entity", exploding_delete)
    with pytest.raises(RuntimeError):
        delete_story_record(
            root, store, "entity", entity["id"], expected_revision_id=entity["revision_id"]
        )

    restored = (root / "人物.md").read_text(encoding="utf-8")
    # 撤销 = 把设定块放回去（结构化行也没删成），但磁盘与章节记录必须重新对上。
    assert f"<!-- storyide:entity:{entity['id']} -->" in restored
    after = store.list_chapter_revisions(chapter["id"])
    # 磁盘真的变了两次（移除、撤销），所以版本行也必须多两行。
    assert len(after) == revisions_before + 2, "撤销链不完整"
    assert after[-1]["content_hash"] == content_fingerprint(restored)
    assert store.get_chapter(chapter["id"])["current_revision_id"] == after[-1]["id"]


def test_a_rollback_never_touches_a_document_it_did_not_write(tmp_path, monkeypatch):
    """撤销只准撤销自己写过的文件：没动过的那一份连一笔都不该留下。

    删一个人物会级联删关系：关系在 `关系.md`、人物在 `人物.md`。这里的关系从未同步进
    markdown（作者自己维护那份文档），所以移除它时我们什么都没写；随后结构化删除失败。
    回滚必须只回到 `人物.md`，而 `关系.md` —— 恰好也是一份登记章节 —— 必须连版本行都
    不多一行。少了 `ours` 这一层成员判断，回滚会在读它时抛 KeyError 把原异常盖掉。
    """
    store, root, chapter = _vault(tmp_path, chapter_at="人物.md")
    hand = "# 关系与事实\n\n（作者自己写的一行）\n"
    (root / "关系.md").write_text(hand, encoding="utf-8")
    relations_chapter = store.create_chapter(
        note_path="关系.md", title="关系与事实",
        content_hash=content_fingerprint(hand), content_length=len(hand),
    )
    a = _character(store)
    b = store.create_entity(kind="character", name="示例人物二", summary="船夫")
    rel = store.create_relationship(source_entity_id=a["id"], target_entity_id=b["id"], relation_type="friend")
    sync_story_record(root, store, "entity", a)
    sync_story_record(root, store, "entity", b)
    relations = root / "关系.md"
    revisions_before = len(store.list_chapter_revisions(relations_chapter["id"]))

    def exploding_delete(*args, **kwargs):
        raise RuntimeError("模拟：关系行的结构化删除失败")

    monkeypatch.setattr(store, "delete_relationship", exploding_delete)
    with pytest.raises(RuntimeError):
        delete_story_record(
            root, store, "entity", a["id"], expected_revision_id=a["revision_id"]
        )

    assert relations.read_text(encoding="utf-8") == hand, "回滚碰了它没写过的文档"
    assert len(store.list_chapter_revisions(relations_chapter["id"])) == revisions_before
    assert f"<!-- storyide:entity:{a['id']} -->" in (root / "人物.md").read_text(encoding="utf-8")
    assert store.get_relationship(rel["id"]) is not None


# ── T18 第 3 步：配置面（模型设置与连接测试）──────────────────────────────────
def _http(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    return TestClient(main.app)


def test_the_settings_face_never_learns_the_api_key_it_is_supposed_to_write(tmp_path, monkeypatch):
    """密钥只进不出：界面要能显示"已配置/未配置"，但不能读回它。"""
    client = _http(tmp_path, monkeypatch)

    read = client.get("/api/story/model-settings?project_id=default")
    assert read.status_code == 200, read.text
    body = read.json()
    assert "api_key" not in body, "设置 DTO 把密钥读了回来"
    assert body["has_api_key"] is False
    assert body["status"] in {"offline", "configured_unverified"}

    wrote = client.put(
        "/api/story/model-settings?project_id=default",
        json={"provider": "openai", "base_url": "https://example.invalid/v1", "model": "gpt-test", "api_key": "sk-secret"},
    )
    assert wrote.status_code == 200, wrote.text
    assert "sk-secret" not in wrote.text, "写请求的响应把密钥回显了"
    assert wrote.json()["has_api_key"] is True

    cleared = client.put(
        "/api/story/model-settings?project_id=default",
        json={"clear_api_key": True},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["has_api_key"] is False


def test_a_simulated_connection_test_is_never_reported_as_a_real_connection(tmp_path, monkeypatch):
    """连接测试允许显式模拟答复（测试注入），但必须自己声明"这是模拟"。

    否则设置面上会出现一条"连接成功"，而它其实来自请求体里自带的假答复 —— 正是主计划
    「不把测试模型结果当作真实证据」在配置面上的翻版。
    """
    client = _http(tmp_path, monkeypatch)
    configured = client.put(
        "/api/story/model-settings?project_id=default",
        json={"provider": "openai", "base_url": "https://example.invalid/v1", "model": "gpt-test"},
    )
    assert configured.status_code == 200, configured.text

    # 真实配置连不上：必须报可解释的失败，而不是含糊的一句"failed"。
    real = client.post("/api/story/ai/test?project_id=default", json={"task": "chapter_direction", "prompt": "ping"})
    assert real.json()["status"] == "failed", real.json()
    assert real.json()["code"], "真实失败必须给出可解释的 code"
    assert real.json()["simulated"] is False

    # 带 fake_response 也**不能**把真 provider 的失败说成成功：模拟答复只在 fake provider 下生效。
    smuggled = client.post(
        "/api/story/ai/test?project_id=default",
        json={"task": "chapter_direction", "prompt": "ping", "fake_response": "好的"},
    )
    assert smuggled.json()["status"] == "failed", smuggled.json()
    assert smuggled.json()["simulated"] is True, "自带答复必须自己声明是模拟"

    # 明确的测试注入：provider=fake 时答复是造出来的，成功也必须标着 simulated。
    fake = client.put("/api/story/model-settings?project_id=default", json={"provider": "fake"})
    assert fake.status_code == 200, fake.text
    simulated = client.post(
        "/api/story/ai/test?project_id=default",
        json={"task": "chapter_direction", "prompt": "ping", "fake_response": "好的"},
    )
    assert simulated.json()["status"] == "succeeded", simulated.json()
    assert simulated.json()["simulated"] is True


def test_an_api_key_that_cannot_be_sent_is_refused_at_the_boundary(tmp_path, monkeypatch):
    """密钥写进去就要能用：不能发到 header 的密钥必须在保存时就拒，不是留到测试连接时炸。

    红测起因是实测出来的形状：PUT 一个非 latin-1 的密钥返回 200（还标着"已配置"），
    等到 测试连接 才在 header 构造处抛 `'latin-1' codec can't encode characters`，
    以 400 的形式把一句 Python 编解码错误端给作者。
    """
    client = _http(tmp_path, monkeypatch)
    bad = client.put(
        "/api/story/model-settings?project_id=default",
        json={
            "provider": "openai",
            "base_url": "https://example.invalid/v1",
            "model": "gpt-x",
            "api_key": "sk-密钥不能发出去",
        },
    )
    assert bad.status_code == 400, bad.text
    assert "api_key" in bad.text

    # 被拒的写不留痕：设置里仍然没有密钥。
    read = client.get("/api/story/model-settings?project_id=default").json()
    assert read["has_api_key"] is False

    # 之后连接测试给的是它自己的状态，不是上一笔写的余震。
    later = client.post(
        "/api/story/ai/test?project_id=default",
        json={"task": "chapter_direction", "prompt": "ping", "output_mode": "text"},
    )
    assert later.status_code == 200, later.text
    assert later.json()["code"] == "provider_unavailable"

    # ASCII 的密钥照旧写得进去。
    ok = client.put("/api/story/model-settings?project_id=default", json={"api_key": "sk-plain-1"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["has_api_key"] is True


def test_a_committed_delivery_lands_as_lf_bytes_on_every_platform(tmp_path, monkeypatch):
    """交付物是作者会带走、会 diff 的文本：同一份稿子在 macOS / Linux / Windows 上得是同一串字节。

    `document_service._atomic_write` 早就用 `newline=""` 关掉了换行翻译，而 `commit_delivery`
    那一路还在用会翻译的 `write_text(content, encoding="utf-8")` —— Windows 上每个 `\n` 变成
    `\r\n`，同一份稿子的字节数与 sha256 就跟作者机上不一样（本轮 Windows 上那 6 条同族红就是
    这种翻译的形状：夹具那一侧已修，这一条钉的是产品这一侧）。
    """
    client = _http(tmp_path, monkeypatch)
    for path, title, body in (
            ("01.md", "第一章", "她推门进来。\n屋里很暗。"),
            ("02.md", "第二章", "雨停在四点。")):
        created = client.post(
            "/api/story/chapters",
            json={"note_path": path, "title": title, "content": body, "status": "completed"},
        )
        assert created.status_code == 200, created.text
    delivery = client.post("/api/story/deliveries", json={"format": "markdown"})
    assert delivery.status_code == 200, delivery.text

    artifacts = list((Path(tmp_path) / ".storyide" / "deliveries" / "default").glob("*.md"))
    assert len(artifacts) == 1, artifacts
    # 按字节读，不按 `read_text()`：文本模式会把 `\r\n` 翻译回 `\n`，那样这条永远核不出真相。
    raw = artifacts[0].read_bytes()
    text = raw.decode("utf-8")
    assert "她推门进来" in text, text[:200]            # 真的写出了内容，不是一份空文件在糊弄
    assert b"\r\n" not in raw, (
        f"交付物带着 CRLF（{raw.count(bytes((13, 10)))} 处）—— 同一份稿子在 Windows 上与 macOS/Linux"
        "不是同一串字节")


def test_a_delivery_download_refuses_to_serve_anything_outside_its_own_folder(tmp_path, monkeypatch):
    """下载入口的边界：记录说自己指向哪不重要，必须仍在 `<vault>/.storyide/deliveries/<project>/` 里。

    红测形状不是"id 不存在"（那会在查表时就挡住，证不了目录守卫）：这里先真生成一份交付，
    再把那一行的 `artifact_path` 改成 vault 里的敏感文件（主库），要求它被拒绝且一字节不漏。
    """
    client = _http(tmp_path, monkeypatch)
    created = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "她推门进来。", "status": "completed"},
    )
    assert created.status_code == 200, created.text
    delivery = client.post("/api/story/deliveries", json={"format": "markdown"})
    assert delivery.status_code == 200, delivery.text
    artifact_id = delivery.json()["id"]
    root = Path(tmp_path)

    ok = client.get(f"/api/story/deliveries/{artifact_id}/download?project_id=default")
    assert ok.status_code == 200 and "她推门进来" in ok.text

    from backend.story_state import StoryStateStore

    store = StoryStateStore(root, project_id="default")
    with store._connect() as connection:
        connection.execute(
            "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ?",
            (str(root / ".storyide" / "story.sqlite3"), artifact_id),
        )

    moved = client.get(f"/api/story/deliveries/{artifact_id}/download?project_id=default")
    assert moved.status_code >= 400, moved.status_code
    assert "SQLite format" not in moved.text[:200]


def test_a_missing_delivery_file_answers_its_own_code_not_a_generic_400(tmp_path, monkeypatch):
    """「文件没了」和「你请求写错了」是两件事，界面要能分开（P0-2）。

    以前两者都是 400 `invalid_payload`，前端无法区分，于是只能静默。
    """
    client = _http(tmp_path, monkeypatch)
    client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "她推门进来。", "status": "completed"},
    )
    delivery = client.post("/api/story/deliveries", json={"format": "markdown"})
    assert delivery.status_code == 200, delivery.text
    artifact_id = delivery.json()["id"]

    Path(delivery.json()["artifact_path"]).unlink()

    missing = client.get(f"/api/story/deliveries/{artifact_id}/download?project_id=default")
    assert missing.status_code == 404, missing.text
    assert missing.json()["detail"]["code"] == "delivery_file_missing"

    unknown = client.get("/api/story/deliveries/delivery_does_not_exist/download?project_id=default")
    assert unknown.status_code == 404, unknown.text
    assert unknown.json()["detail"]["code"] == "delivery_artifact_not_found"


def test_a_delivery_download_survives_the_vault_being_moved(tmp_path, monkeypatch):
    """真实 vault 上 4/4 下载 400 的形状：记录里的绝对路径指向旧 vault 根。

    这里把 vault 整个搬走，再要求下载仍然 200 —— 这是 P0-2 的端到端判据。
    """
    import shutil

    client = _http(tmp_path, monkeypatch)
    client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "她推门进来。", "status": "completed"},
    )
    delivery = client.post("/api/story/deliveries", json={"format": "markdown"})
    assert delivery.status_code == 200, delivery.text
    artifact_id = delivery.json()["id"]

    moved = tmp_path / "moved-vault"
    shutil.move(str(tmp_path / ".storyide"), str(moved / ".storyide"))
    shutil.move(str(tmp_path / "01.md"), str(moved / "01.md"))
    from backend import main

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(moved))

    downloaded = client.get(f"/api/story/deliveries/{artifact_id}/download?project_id=default")
    assert downloaded.status_code == 200, downloaded.text
    assert "她推门进来" in downloaded.text
