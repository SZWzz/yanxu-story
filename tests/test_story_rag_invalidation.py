"""K07 片2：检索那份派生物到底跟不跟正文走 —— 误命中、全库重算、删除残留逐条量。

§6 K07 的退出第一句就是"先测正文编辑/外部编辑……"，而这一片此前**一格判据都没有**：
`ensure_rag_index` 与 `retrieve_story_context` 在 `tests/` 里从没被断过
（`grep ensure_rag_index tests/` 为空是本轮实测）。所以这里先量现状，
再按量出来的形状决定要不要动实现 —— 不预设"应该已经对了"。

口径与 §4.3 一致：这里量的是 **DB/盘上材料的修订**有没有把派生索引带歪，
不是故事发生顺序，也不是读者知不知道。
"""

from __future__ import annotations

from backend.story_rag import retrieve_story_context
from backend.story_rag_index_repository import RagIndexRepository
from backend.story_state import StoryStateStore

BIG_FILLER = "海风把缆绳吹得吱嘎响。" * 300  # 约 4200 字，切成好几块，用来数"重算了多少块"


def _project(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    notes = tmp_path / ".storyide" / "projects" / "alpha" / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return store, notes


def _write(notes, relative, content):
    target = notes / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _paths(result):
    return {str(item.get("path") or "") for item in result["results"]}


def _snippets(result):
    return " | ".join(str(item.get("snippet") or "") for item in result["results"])


def test_an_edited_passage_answers_with_the_new_sentence_not_the_old_one(tmp_path):
    """改了正文，检索不许再答出被改掉的那句 —— 答出来就是索引误命中。"""

    store, notes = _project(tmp_path)
    _write(notes, "章节/0001.md", "# 第1章\n\n灯塔熄了一刻，甲板上只剩风声。\n")
    _write(notes, "章节/0002.md", f"# 第2章\n\n{BIG_FILLER}\n")

    first = retrieve_story_context(notes, store, "灯塔", limit=5)
    assert first["index"]["chunk_count"] > 0, f" dense 那一臂根本没建索引，下面那半句是空转：{first['index']}"
    assert "章节/0001.md" in _paths(first), first["results"]

    _write(notes, "章节/0001.md", "# 第1章\n\n信标整夜没灭，甲板上只剩风声。\n")
    second = retrieve_story_context(notes, store, "灯塔", limit=5)
    # 断的是"被改掉那句话不再被当成现行材料端出来"。
    # 这篇**还可能出现在结果里**（图/反链那一臂照样能走到它），那不是本条要管的事。
    # 〔2026-09-27 更新：当时写下这段的原因是"dense 臂对零重合也给 0.5 底分、任何查询都带得动"，
    # 那一格已按 DEC-012 收进 `#_dense_search`（本地臂按 token 有无交集判）；
    # 当时它挡的是"别把检索精度问题混进失效判据"，这句仍然成立，只是不再有那个底分了。〕
    assert "灯塔" not in _snippets(second), (
        "改掉的句子还在被当作正文答案返回：向量块或图节点没跟着这次修订失效"
    )
    fingerprints = {str(item.get("content_fingerprint") or "") for item in second["results"]}
    old_fingerprint = first["results"][0]["content_fingerprint"]
    assert old_fingerprint and old_fingerprint not in fingerprints, (
        "结果里还带着旧稿的内容指纹：派生物把修订前那一版当成了现行材料"
    )


def test_only_the_touched_note_is_recomputed_not_the_whole_vault(tmp_path):
    """§6 K07"未改材料不全库重算"：改一篇，重算数要停在那一篇的块数上。"""

    store, notes = _project(tmp_path)
    _write(notes, "章节/0001.md", "# 第1章\n\n灯塔熄了一刻。\n")
    _write(notes, "章节/0002.md", f"# 第2章\n\n{BIG_FILLER}\n")
    _write(notes, "人物/示例人物.md", "# 示例人物\n\n他记得那盏灯。\n")

    warm = retrieve_story_context(notes, store, "灯塔", limit=5)
    total = warm["index"]["chunk_count"]
    assert total > 4, f"夹具没切出多块，下面那条比较没有牙口：{warm['index']}"

    _write(notes, "章节/0001.md", "# 第1章\n\n信标整夜没灭。\n")
    after = retrieve_story_context(notes, store, "信标", limit=5)
    assert after["index"]["chunk_count"] == total, after["index"]
    assert after["index"]["updated_chunks"] < total, (
        f"只改了一篇却重算了 {after['index']['updated_chunks']}/{total} 块：全库重算"
    )


def test_a_dangling_reference_is_reported_even_with_no_seeds_at_all(tmp_path):
    """"图上还挂着一篇已不在盘上的稿子"是一句**事实**，不许取决于这一趟检索到了谁（OPEN-035）。

    第一版我把这一格放在整条检索链上量（删掉一篇、只留一篇毫不相关的稿子引用它）—— 结果**当场就绿**：
    `matched` 那一圈会拿 token 重合去过每个节点的 `label/snippet/metadata`，而 metadata 里带着反向链接，
    于是引用关系自己把那条路径带进了 `add_note`。那不是我要钉的性质，是另一条巧合的路径。
    所以观察点搬到这里：直接问 `_graph_retrieval`，`seed_paths` 传空、查询词与所有节点都不重合 ⇒
    今天 `dangling` 一格都不报（`dangling` 只在 `add_note` 被叫到时累加，而它是否被调用取决于种子与图扩展）。
    真正的后果在 DEC-012 那一面：相关度一收，`test_a_deleted_note_stops_answering…` 的
    `dangling_reference_count` 从 1 掉到 0 —— 一条失效保证的可见性不能靠"另一条臂恰好把无关稿子塞进结果"兑现。
    """
    from backend.story_rag import _graph_retrieval

    store, notes = _project(tmp_path)
    doomed = "章节/0001.md"
    _write(notes, doomed, "# 第1章\n\n盐帮欠的是血债。\n")
    _write(notes, "章节/0002.md", "# 第2章\n\n信标整夜没灭：[[章节/0001.md]]\n")
    retrieve_story_context(notes, store, "信标", limit=3)  # 建索引，让图与 DB 那侧的引用先落下来
    (notes / doomed).unlink()

    arm = _graph_retrieval(notes, store, "毫无关系的问句", seed_paths=set())
    assert arm["trace"]["dangling_reference_count"] >= 1, (
        f"图上挂着一篇已不在盘上的稿子，却没有一格留痕（留痕被检索结果牵着走）：{arm['trace']}"
    )
    assert doomed in arm["trace"]["dangling_paths"], arm["trace"]


def test_a_deleted_note_stops_answering_and_its_chunks_leave_the_index(tmp_path):
    """删掉的稿子不许还在索引里被答出来（残留块 = 拿旧稿当现行材料）。"""

    store, notes = _project(tmp_path)
    _write(notes, "章节/0001.md", "# 第1章\n\n盐帮欠的是血债。\n")
    _write(notes, "章节/0002.md", f"# 第2章\n\n{BIG_FILLER}\n")
    assert "章节/0001.md" in _paths(retrieve_story_context(notes, store, "血债", limit=5))

    (notes / "章节" / "0001.md").unlink()
    result = retrieve_story_context(notes, store, "血债", limit=5)
    assert "章节/0001.md" not in _paths(result), result["results"]
    assert "血债" not in _snippets(result), result["results"]
    with RagIndexRepository(store).store._connect() as connection:
        documents = connection.execute(
            "SELECT path FROM story_rag_index_documents WHERE project_id = ?", (store.project_id,)
        ).fetchall()
        vectors = connection.execute(
            "SELECT path FROM story_rag_index_vectors WHERE project_id = ?", (store.project_id,)
        ).fetchall()
    assert "章节/0001.md" not in {str(row["path"]) for row in documents}, (
        "检索没答它，但台账行还在：下一次重建之前的每一趟都带着这条僵尸块"
    )
    assert "章节/0001.md" not in {str(row["path"]) for row in vectors}, (
        "台账删了、向量还留在派生表里同样会被后续查询选中"
    )
    # 挡下要留痕：图那一臂本来会把这篇交出去，静默少答一篇会被读成"故事里没有这一条"
    graph_trace = result["trace"]["graph"]
    assert graph_trace["dangling_reference_count"] >= 1, graph_trace
    assert "章节/0001.md" in graph_trace["dangling_paths"], graph_trace


def test_a_model_change_recomputes_every_chunk(tmp_path, monkeypatch):
    """换嵌入模型是唯一该"全库重算"的那一格：向量不同域，留着旧向量等于拿别家的尺子量。

    这里不真的去连远端（那是 §8 授权边界内的事），而是让配置 owner 报出另一个模型 —— 量的就是
    `config_id` 那一层身份比较本身：身份变 ⇒ 新 generation ⇒ 全库重嵌；旧的 provider-only 行
    不再可信，也不能把旧向量继续拿来排序。
    """
    import dataclasses

    import backend.story_rag as story_rag

    store, notes = _project(tmp_path)
    _write(notes, "章节/0001.md", "# 第1章\n\n灯塔熄了一刻。\n")
    _write(notes, "章节/0002.md", f"# 第2章\n\n{BIG_FILLER}\n")
    warm = retrieve_story_context(notes, store, "灯塔", limit=5)
    total = warm["index"]["chunk_count"]

    original = story_rag.embedding_spec
    monkeypatch.setattr(
        story_rag, "embedding_spec",
        lambda inner: dataclasses.replace(original(inner), model=original(inner).model + "-v2"),
    )

    after = retrieve_story_context(notes, store, "灯塔", limit=5)
    assert after["index"]["updated_chunks"] == total, (
        f"模型换了却只重算 {after['index']['updated_chunks']}/{total}：旧向量继续被拿来排序 = 跨域误命中"
    )
    assert after["index"]["generation_id"] != warm["index"]["generation_id"]


def test_an_external_edit_answers_without_any_api_write(tmp_path):
    """作者在外面改的文件（不走 API、不触发 on_note_saved）也要在同一次检索里跟上。

    这一条盯的是"派生物靠回调失效"这条路：回调漏了外部改动，检索就会拿旧稿答。
    """

    store, notes = _project(tmp_path)
    _write(notes, "章节/0001.md", "# 第1章\n\n旧稿：灯标是三月修的。\n")
    retrieve_story_context(notes, store, "灯标", limit=5)

    # 直接改盘，不经过任何服务调用
    (notes / "章节" / "0001.md").write_text("# 第1章\n\n新稿：灯标是秋天修的。\n", encoding="utf-8")

    result = retrieve_story_context(notes, store, "秋天", limit=5)
    assert "章节/0001.md" in _paths(result), f"外部改动没进索引：{result['results']}"
    assert "三月" not in _snippets(result) or "秋天" in _snippets(result), result["results"]
    assert result["index"]["updated_chunks"] >= 1, result["index"]
