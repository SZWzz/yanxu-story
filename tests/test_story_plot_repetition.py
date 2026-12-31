"""Conservative local checks for sentences repeated across a chapter break."""

import pytest

from backend.story_plot_repetition import has_comparable_sentence, repeated_boundary


TAIL = "河滩旁那条旧木船还停着，不走，也不靠岸。"
HEAD = "河滩旁那条旧木船停着，不走，也不靠岸。"


def test_near_repeat_survives_sentence_splitting_and_keeps_both_originals():
    left = "檐下那串铜铃还响着，不催他，也不停。"
    right = "檐下那串铜铃响着，不催，也不停。"
    assert repeated_boundary(
        f"他停下脚步。{left}雨还在下。",
        f"## 第三章 雨声\n\n一阵风起。{right}他推门进屋。",
    ) == (left, right)


def test_punctuation_spaces_and_dialogue_marks_are_preserved():
    left = "“昨晚留在东边渡口的那把伞，是你的吗？”"
    right = "「昨晚留在东边渡口的那把伞 是你的吗！」"
    assert repeated_boundary(left, right + "他摇了摇头。") == (left, right)


@pytest.mark.parametrize("line", [
    "",
    "“怎么了？”他问。",
    "许清河，许清河，许清河，许清河，许清河。",
    "——？！……！！" * 10,
    "How are you doing?",
    "ThisSingleWordContainsManyDifferentCharacters",
    "# 第一章 传说在月亮沉入海底的时候就能找到鲸鱼",
    "   ###同一个很长很长的章节标题不能当正文",
    "第四章 江上沉默的船夫终于说出藏了三年的秘密",
])
def test_titles_short_phrases_and_low_information_lines_are_ignored(line):
    assert not has_comparable_sentence(line)
    assert repeated_boundary(line, line) is None


def test_a_single_substantial_sentence_is_enough_to_compare():
    assert has_comparable_sentence(f"## 第二章\n\n好。{HEAD}")
    assert not has_comparable_sentence("“我？”\n“嗯。”\n" * 50)


def test_latin_prose_can_repeat_across_the_boundary():
    quote = "The little brass bell above the door had finally fallen silent."
    assert has_comparable_sentence(quote)
    assert repeated_boundary("He stopped. " + quote, quote + " No one moved.") == (quote, quote)


def test_a_recurring_name_and_setting_alone_are_not_a_restatement():
    assert repeated_boundary(
        "许清河站在东边的渡口，等那艘迷航的木船。",
        "许清河在东边的渡口见到了失散多年的姐姐。",
    ) is None


def test_strongest_match_wins_and_quotes_are_bounded_substrings():
    exact = "当年寄到渡口的那封信一直躺在船夫床边的抽屉里。"
    assert repeated_boundary(exact + TAIL, HEAD + exact) == (exact, exact)
    long_sentence = exact.rstrip("。") * 10 + "。"
    left, right = repeated_boundary(long_sentence, long_sentence)
    assert all(0 < len(s) <= 180 and s in long_sentence for s in (left, right))


def test_only_the_last_and_first_six_hundred_characters_are_considered():
    filler = "好。" * 300
    assert repeated_boundary(TAIL + filler, HEAD) is None
    assert repeated_boundary(TAIL, filler + HEAD) is None
    assert repeated_boundary(filler + TAIL, HEAD + filler) == (TAIL, HEAD)
