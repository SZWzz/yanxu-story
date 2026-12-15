"""K07 片3：章节重排之后，"这篇之前的正文"要跟着新顺序走（§6 K07 退出第一句点名的那一格）。

形状是这样：`backend/context_builder.py` 取"前文"用的是 `store.list_chapters()` 的**列表位置**
（`chapter_list[:current_index]`），而 `backend/story_state.py#StoryStateStore.list_chapters` 排的是
`ORDER BY updated_at, id` —— 也就是"最近被改过的那一篇"。稿件顺序本身在库里另有一处口径：
`backend/story_narrative.py#StoryDelivery._ordered_delivery_chapters` 按 `note_path` 的自然序排。
于是同一个问题（谁在谁前面）有两个答案，而送给模型的那一个会随"作者最后编辑了哪篇"漂。
"""

from __future__ import annotations

import hashlib

import pytest

from backend.context_builder import build_context
from backend.story_state import StoryStateStore

# 每篇一个独有词：检索/断言都靠它认出"这一篇被端出去了没有"
SENTENCES = {
    "0001": "灯塔熄了一刻，甲板上只剩风声。",
    "0002": "示例人物把账簿压在舱板下面。",
    "0003": "盐帮的人在天亮前来了两次。",
    "0010": "总督改主意是在潮水退下去之后。",
    "0100": "第一块界碑立在被烧掉的码头上。",
    "9001": "挪到最后的第七章，写的是空船回来。",
}


def _project(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    notes = tmp_path / ".storyide" / "projects" / "alpha" / "notes"
    (notes / "章节").mkdir(parents=True)
    return store, notes


def _seed(store, notes, numbers):
    """按给定的编号顺序建章（编号即稿件顺序），并写下各自的正文。"""

    chapters = {}
    for number in numbers:
        path = f"章节/{number}.md"
        (notes / "章节" / f"{number}.md").write_text(f"# 第{number}章\n\n{SENTENCES[number]}\n", encoding="utf-8")
        chapters[number] = store.create_chapter(note_path=path, title=f"第{number}章", status="completed")
    return chapters


def _previous_chapter_paths(store, notes, current):
    bundle = build_context(
        notes, store, scene="chapter_generation", chapter_id=current["id"], scope="author", max_chars=8_000
    )
    # `chapter:` 这个前缀三条通道都在用：当前章契约、当前章的章末窗口、以及"之前各章正文"。
    # 前两条的 path 就是当前章自己，按路径剔掉它们，留下的才是"被当成前文端出去的那些章"。
    return {
        str(row["path"])
        for row in bundle["manifest"]
        if str(row["source_id"]).startswith("chapter:") and str(row["path"]) != current["note_path"]
    }


def test_the_previous_chapters_the_pack_sends_follow_the_manuscript_order(tmp_path):
    store, notes = _project(tmp_path)
    chapters = _seed(store, notes, ["0001", "0002", "0003"])

    assert _previous_chapter_paths(store, notes, chapters["0002"]) == {"章节/0001.md"}


def test_prior_chapter_body_is_optional_evidence_with_explicit_manuscript_order_and_status(tmp_path):
    store, notes = _project(tmp_path)
    prior_path = "章节/0001.md"
    current_path = "章节/0002.md"
    (notes / prior_path).write_text("草稿章节里，灯塔还没有熄灭。", encoding="utf-8")
    (notes / current_path).write_text("当前章节的正文。", encoding="utf-8")
    prior = store.create_chapter(note_path=prior_path, title="草稿章节", status="drafting")
    current = store.create_chapter(note_path=current_path, title="当前章节", status="drafting")

    bundle = build_context(
        notes, store, scene="chapter_generation", chapter_id=current["id"], scope="author", max_chars=8_000
    )
    source = next(row for row in bundle["manifest"] if row["source_id"] == f"chapter:{prior['id']}")

    assert source["type"] == "chapter_text"
    assert source["bucket"] == "evidence"
    # 2026-12-08 语义变更：紧邻的上一章从"可选证据"改成"必需证据"。
    # 原断言是 `required is False`，理由是"前章不是作者点名的必需项"——那仍然成立，
    # 但它同时意味着"预算一紧就先被截"。真实 vault 实测：47 实体 + 46 关系吃光 50k，
    # 9 章前文全部 `omitted: budget`，模型写第 11 章时看不到第 10 章。
    # `required=True` 的语义是"放不下时先报缺口、再借全局空位"，正是这里需要的；
    # 它不改桶额度（仍是 evidence），所以这条用例量的"跟着稿件顺序走"不受影响。
    assert source["required"] is True
    assert source["status"] == "drafting"
    assert source["path"] == prior_path
    assert source["revision_id"] == prior["current_revision_id"]
    assert source["content_fingerprint"] == hashlib.sha256(
        "草稿章节里，灯塔还没有熄灭。".encode("utf-8")
    ).hexdigest()
    assert "稿件顺序" in source["reason"]


def test_reordering_chapters_moves_what_counts_as_the_previous_one(tmp_path):
    """把第一章挪到最后：中间那一章的"前文"要变成原来那篇第三章，而不是空、也不是被挪走的第一章。"""

    store, notes = _project(tmp_path)
    chapters = _seed(store, notes, ["0001", "0002", "0003"])
    first, third, middle = chapters["0001"], chapters["0003"], chapters["0002"]

    # 重排 = 改文件名 + 把章节重新指向新路径（`update_chapter_note_path` 就是这条路径的正主，
    # 它存在的理由正是审计 F04：改了名而章节还指着旧路径）。
    (notes / "章节" / "0001.md").rename(notes / "章节" / "9001.md")
    store.update_chapter_note_path(first["id"], "章节/9001.md")
    (notes / "章节" / "0003.md").rename(notes / "章节" / "0001.md")
    store.update_chapter_note_path(third["id"], "章节/0001.md")

    previous = _previous_chapter_paths(store, notes, middle)
    assert previous == {"章节/0001.md"}, (
        f"重排后送给模型的「前文」是 {previous}，而稿件顺序说应该是 {{'章节/0001.md'}}（原第三章）"
    )


def test_the_chapter_sequence_read_is_stable_under_edits(tmp_path):
    """存储层要有一个"稿件顺序"的读法：改哪一篇都不许让它换位置（否则两处口径还会再漂）。"""

    store, notes = _project(tmp_path)
    chapters = _seed(store, notes, ["0001", "0002", "0003"])
    assert [item["id"] for item in store.chapter_sequence()] == [
        chapters["0001"]["id"],
        chapters["0002"]["id"],
        chapters["0003"]["id"],
    ]

    # 作者回头改第一章：时间最新，但顺序上还是第一
    store.update_chapter(chapters["0001"]["id"], title="第1章（改过）")
    assert [item["id"] for item in store.chapter_sequence()] == [
        chapters["0001"]["id"],
        chapters["0002"]["id"],
        chapters["0003"]["id"],
    ]
    # 而"最近改动"那一问仍归 `list_chapters()` 管：两个问题不许共用一个答案。
    # 这里刻意不断言它的方向（`ORDER BY updated_at` 是升序，我先前按直觉写成"最新在前"，
    # 一跑就红 —— 那正好说明把内部排序方向写进判据只会让判据跟着实现漂）。
    # 要断的是"这一问与稿件顺序是两回事"：同一条命令改完之后，两个读法给出的顺序不一样。
    assert [item["id"] for item in store.list_chapters()] != [item["id"] for item in store.chapter_sequence()], (
        "两个读法给出同一个顺序，就说明其中一个并没有真在回答自己那一问"
    )


@pytest.mark.parametrize("numbers", [["0001", "0002", "0010"], ["0002", "0010", "0100"]])
def test_the_sequence_orders_by_number_not_by_character(tmp_path, numbers):
    """`10` 要排在 `2` 之后：纯字符串序会把 0010 排到 0002 前面，那是另一种错位。"""

    store, notes = _project(tmp_path)
    _seed(store, notes, numbers)
    assert [item["note_path"] for item in store.chapter_sequence()] == [f"章节/{n}.md" for n in sorted(numbers)]
