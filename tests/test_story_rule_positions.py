"""Plan B Task 1（RED，先写测试）：解析器要保留条目在**原正文**里的行号。

为什么这是前提：不知道条目落在原文哪一行，就既没法把 marker 插对地方，也没法在返回计划前
用**同一个**解析器把结果重解析一遍自检（Plan B §1.1 的 `expected_bindings` 要求条目与 marker
一一映射，不能只比条目数）。

本文件只钉"位置"这件事；marker 的补写与拒绝策略在 `tests/test_story_marker_promotion.py`。
"""

from backend.story_rule_documents import parse_story_rule_content


def test_existing_standalone_marker_is_preserved():
    text = '# 人物设定\n\n## 人物\n\n<!-- storyide:entity:ent_a -->\n### 𠮷甲\n- 类型：character\n'
    parsed = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    entry = parsed['entries'][0]
    assert entry['marker'] == {'kind': 'entity', 'id': 'ent_a'}
    assert entry['source_line'] == 5
    assert entry['marker_line'] == 4


def test_a_plain_heading_records_its_own_line_and_level():
    text = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n'
    parsed = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    entry = parsed['entries'][0]
    assert entry.get('marker') is None
    assert entry['source_line'] == 4
    assert entry['heading_level'] == 3


def test_legacy_h2_heading_is_positioned_by_the_heading_line():
    # legacy 写法是「在已命名的 section 里用 h2 当条目标题」，不是省掉 section 标题。
    text = '# 人物设定\n\n## 人物\n\n## 甲\n- 类型：character\n'
    parsed = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    entry = parsed['entries'][0]
    assert entry['source_line'] == 4
    assert entry['heading_level'] == 2


def test_a_marker_inside_a_multiline_comment_is_not_an_identity():
    """跨行注释里的示例 marker 不是身份；条目的位置必须是它自己的标题行。"""

    text = (
        '# 人物设定\n\n## 人物\n\n<!--\n<!-- storyide:entity:ent_x -->\n-->\n\n### 甲\n- 类型：character\n'
    )
    parsed = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    entry = parsed['entries'][0]
    assert entry.get('marker') is None
    assert entry['source_line'] == 8


def test_world_list_rule_records_the_rule_line():
    text = '# 世界设定\n\n## 世界规则\n\n- 雾港终年不散：潮湿\n'
    parsed = parse_story_rule_content(text, 'p', 'world', '世界.md')
    entry = parsed['rules'][0]
    assert entry['source_line'] == 4


def test_relations_and_facts_are_positioned_in_one_pass():
    text = (
        '# 关系与事实\n\n## 关系\n\n### 甲与乙\n- 主体：甲\n- 关系：friend\n- 对象：乙\n- 状态：active\n'
        '\n## 事实\n\n### 甲的来自\n- 主体：甲\n- 谓词：来自\n- 对象：雾港\n'
    )
    parsed = parse_story_rule_content(text, 'p', 'relations', '关系.md')
    assert parsed['relationships'][0]['source_line'] == 4
    assert parsed['facts'][0]['source_line'] == 12


def test_a_compact_relation_line_is_positioned():
    text = '# 关系与事实\n\n## 关系\n\n- 甲 -- friend --> 乙\n'
    parsed = parse_story_rule_content(text, 'p', 'relations', '关系.md')
    assert parsed['relationships'][0]['source_line'] == 4


def test_threads_have_their_own_pure_entry_point():
    text = '# 故事线\n\n## 故事线\n\n### 灯塔的秘密\n- 状态：open\n- 人物：甲\n'
    parsed = parse_story_rule_content(text, 'p', 'threads', '故事线.md')
    assert parsed['entries'][0]['source_line'] == 4


def test_crlf_text_keeps_line_numbers_consistent_with_python_splitlines():
    text = '# 人物设定\r\n\r\n## 人物\r\n\r\n### 甲\r\n- 类型：character\r\n'
    parsed = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    assert parsed['entries'][0]['source_line'] == 4


def test_a_non_bmp_name_does_not_shift_a_recorded_line():
    text = '# 人物设定\n\n## 人物\n\n### 𠮷甲\n- 类型：character\n\n### 乙\n- 类型：character\n'
    parsed = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    assert [entry['source_line'] for entry in parsed['entries']] == [4, 7]
