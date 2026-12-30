"""WP-06: deterministic prose sanitizer for blind reader input (pure stdlib)."""

from __future__ import annotations

from backend.story_prose_sanitizer import SanitizedProse, sanitize_prose_for_reader


def test_mixed_text_strips_frontmatter_crossline_html_obsidian_comments_and_author_notes():
    raw = """---
title: 第3章
tags: [伏笔]
---

# 第3章 雪夜

> [note] 这段交代伏笔先别给读者看

林夜推开茶棚的木门，风雪灌进领口。

<!--
作者备注：这里原本想写渡口暗号，但先藏着。
-->

他没有回头，只听见身后有人轻轻放下了一只碗。

%% 伏笔备注：青铜印信会在第 9 章揭晓 %%

（他想起父亲说过的话）

[作者注: 此处节奏要放慢]

【节拍: conflict】他把碗推到柜台上。

【伏笔: 半枚印信的来历】

[作者注: 结尾删去解释]

雪落在纸窗上，像有人在外面敲。
"""
    result = sanitize_prose_for_reader(raw)
    assert isinstance(result, SanitizedProse)
    assert "title: 第3章" not in result.clean_text
    assert "作者备注" not in result.clean_text
    assert "伏笔备注" not in result.clean_text
    assert "[作者注" not in result.clean_text
    assert "【节拍" not in result.clean_text
    assert "【伏笔" not in result.clean_text
    assert "> [note]" not in result.clean_text
    assert "林夜推开茶棚的木门，风雪灌进领口。" in result.clean_text
    assert "他没有回头，只听见身后有人轻轻放下了一只碗。" in result.clean_text
    assert "雪落在纸窗上，像有人在外面敲。" in result.clean_text
    assert result.stripped_counts["frontmatter"] >= 1
    assert result.stripped_counts["html_comments"] >= 1
    assert result.stripped_counts["obsidian_comments"] >= 1
    assert result.stripped_counts["author_notes"] >= 1


def test_clean_chinese_prose_is_never_mutated():
    raw = (
        "# 第一章 渡口\n\n"
        "“你听，”林夜压低声音，“船底又响了。”\n\n"
        "——《旧闻录》里写着：『雪夜无舟。』——\n\n"
        "他停在原地……耳边只有水声——以及另一道更轻的呼吸。\n\n"
        "「谁在那儿！」\n"
    )
    result = sanitize_prose_for_reader(raw)
    assert result.stripped_counts == {
        "frontmatter": 0,
        "html_comments": 0,
        "obsidian_comments": 0,
        "author_notes": 0,
        "engine_markers": 0,
    }
    assert result.clean_text == raw
    for expected in ("“你听，”", "『雪夜无舟。』", "……", "——", "「谁在那儿！」", "# 第一章 渡口"):
        assert expected in result.clean_text


def test_paragraph_map_maps_clean_paragraphs_back_to_original_paragraph_index_and_start_line():
    raw = """---
title: 映射测试
---

<!-- 顶部注释 -->
第一段正文。

第二段正文，带“引号”。

%% 中间注释 %%
第三段正文。
"""
    result = sanitize_prose_for_reader(raw)
    paragraphs = [line for line in result.clean_text.splitlines() if line.strip()]
    assert paragraphs == ["第一段正文。", "第二段正文，带“引号”。", "第三段正文。"]
    mapping = result.paragraph_map
    assert len(mapping) == len(paragraphs)
    assert mapping[0] == {
        "clean_paragraph_index": 0,
        "original_paragraph_index": 2,
        "original_start_line": 6,
    }
    clean_paragraphs = [
        block.strip()
        for block in result.clean_text.split("\n\n")
        if block.strip()
    ]
    for entry, text in zip(mapping, paragraphs):
        assert entry["original_start_line"] >= 1
        assert 0 <= entry["clean_paragraph_index"] < len(clean_paragraphs)
        assert clean_paragraphs[entry["clean_paragraph_index"]] == text
        assert raw.splitlines()[entry["original_start_line"] - 1].strip() == text


def test_empty_or_comment_only_text_returns_empty_clean_text():
    assert sanitize_prose_for_reader("").clean_text == ""
    assert sanitize_prose_for_reader("   \n\n\t  ").clean_text == ""
    only_comments = "---\ntitle: x\n---\n<!-- only html -->\n%% only obsidian %%\n[作者注: 只有注释]\n"
    result = sanitize_prose_for_reader(only_comments)
    assert result.clean_text.strip() == ""
    assert result.clean_text == ""


def test_engine_inline_markers_keep_readable_name_and_strip_metadata_ids():
    raw = (
        "他看着 <!-- storyide:entity:ent_abc123 -->林夜<!-- /storyide --> 走进来。\n\n"
        "<!-- storyide:fact:fact_1 -->林夜已拿到印信\n"
        "[[人物/林夜_幕后黑手|那个人]]掏出半枚印信。\n"
        "![[附件/草图.png|旧码头草图]]飘落下来。\n"
        "![[附件/平面图]]留在桌上。\n"
        "[[沈青#初见]]点了点头。\n"
    )
    result = sanitize_prose_for_reader(raw)
    assert "ent_abc123" not in result.clean_text
    assert "fact_1" not in result.clean_text
    assert "人物/林夜_幕后黑手" not in result.clean_text
    assert "附件/草图.png" not in result.clean_text
    assert "!" not in result.clean_text
    assert "那个人掏出半枚印信。" in result.clean_text
    assert "旧码头草图飘落下来。" in result.clean_text
    assert "附件/平面图留在桌上。" in result.clean_text
    assert "沈青点了点头。" in result.clean_text
    assert result.stripped_counts["engine_markers"] >= 4


def test_multiline_author_notes_beats_and_obsidian_callouts():
    raw = (
        "第一段。\n\n"
        "[作者注: 第一行\n第二行]\n\n"
        "[作者注 没有冒号也算]\n\n"
        "【节拍: 铺垫\n升级】\n\n"
        "【伏笔:\n青铜印信真相】\n\n"
        "> [!note]- 幕后设计\n"
        "> 这行是续行，不能泄漏。\n"
        "> 还有一行续行。\n\n"
        "第二段。\n"
    )
    result = sanitize_prose_for_reader(raw)
    for hidden in ("第一行", "第二行", "没有冒号", "铺垫", "升级", "青铜印信真相", "幕后设计", "不能泄漏", "还有一行续行"):
        assert hidden not in result.clean_text, f"leaked: {hidden}"
    assert "第一段。" in result.clean_text
    assert "第二段。" in result.clean_text
    assert result.stripped_counts["author_notes"] >= 5
