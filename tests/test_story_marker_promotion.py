"""Plan B · Task 2（先行件）：marker 补写计划器的纯逻辑。

真解析器那份往返测试要等 Task 1 把 `parse_story_rule_content` / `source_line` 落地；
这里用手工条目 + 桩解析器验证计划器本身：插入、复制块改 marker、校验与整体拒绝、
以及"应用后重解析"的自检。
"""

from backend.story_marker_promotion import (
    BoundRuleEntry,
    apply_marker_edits,
    plan_marker_edits,
)

PEOPLE = (
    "# 人物设定\n"          # 0
    "\n"                    # 1
    "## 人物\n"              # 2
    "\n"                    # 3
    "### 甲\n"               # 4
    "- 类型：character\n"    # 5
    "\n"                    # 6
    "### 乙\n"               # 7
    "- 类型：character\n"    # 8
)


def entry(name: str, *, source_line: int, marker: dict | None = None, marker_line: int | None = None):
    row = {
        "name": name,
        "kind": "character",
        "source_entry_key": f"position:entities:人物.md:{source_line}",
        "source_line": source_line,
        "heading_level": 3,
    }
    if marker:
        row["marker"] = marker
        row["marker_line"] = marker_line
    return row


def bind(parsed, record_id: str, *, collection: str = "entities", record_type: str = "entity", index: int = 0):
    return BoundRuleEntry(
        collection=collection,
        entry_index=index,
        entry=parsed,
        record_type=record_type,
        record_id=record_id,
    )


def reparse_stub(text: str) -> dict:
    """桩：按行扫出 `### 名字` 条目，并认紧邻上一行的 marker。"""

    entries = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if not line.startswith("### "):
            continue
        row = {"name": line[4:].strip(), "kind": "character"}
        above = lines[index - 1].strip() if index else ""
        if above.startswith("<!-- storyide:"):
            body = above[len("<!-- storyide:"):].removesuffix("-->").strip()
            kind, _, marker_id = body.partition(":")
            row["marker"] = {"kind": kind, "id": marker_id}
        entries.append(row)
    return {"entries": entries, "entry_count": len(entries)}


def plan(bindings, text: str = PEOPLE, **kwargs):
    return plan_marker_edits(
        "entities", text, bindings, project_id="p", path="人物.md", reparse=reparse_stub, **kwargs
    )


def test_plans_one_insert_line_above_each_heading():
    edits, problems = plan([bind(entry("甲", source_line=4), "ent_a"), bind(entry("乙", source_line=7), "ent_b", index=1)])

    assert problems == []
    assert edits == [
        {"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"},
        {"line": 8, "text": "<!-- storyide:entity:ent_b -->\n"},
    ]
    applied = apply_marker_edits(PEOPLE, edits)
    assert applied.splitlines()[4] == "<!-- storyide:entity:ent_a -->"
    assert applied.splitlines()[8] == "<!-- storyide:entity:ent_b -->"


def test_edits_are_sorted_so_applying_them_never_shifts_a_later_line():
    edits, problems = plan([bind(entry("乙", source_line=7), "ent_b", index=1), bind(entry("甲", source_line=4), "ent_a")])

    assert problems == []
    assert [edit["line"] for edit in edits] == [5, 8]


def test_an_entry_that_already_has_the_right_marker_is_left_alone():
    text = PEOPLE.replace("### 甲", "<!-- storyide:entity:ent_a -->\n### 甲", 1)
    parsed = entry("甲", source_line=5, marker={"kind": "entity", "id": "ent_a"}, marker_line=4)

    edits, problems = plan([bind(parsed, "ent_a")], text=text)

    assert problems == []
    assert edits == []


def test_a_copy_block_gets_its_own_marker_by_replacing_the_borrowed_one():
    text = PEOPLE.replace("### 甲", "<!-- storyide:entity:ent_original -->\n### 甲", 1)
    parsed = entry("甲", source_line=5, marker={"kind": "entity", "id": "ent_original"}, marker_line=4)

    edits, problems = plan([bind(parsed, "ent_copy")], text=text)

    assert problems == []
    assert edits == [
        {
            "line": 5,
            "removeText": "<!-- storyide:entity:ent_original -->",
            "text": "<!-- storyide:entity:ent_copy -->\n",
        }
    ]
    applied = apply_marker_edits(text, edits)
    assert "ent_original" not in applied
    assert "<!-- storyide:entity:ent_copy -->" in applied


def test_the_whole_plan_is_rejected_when_the_recorded_line_no_longer_holds_the_entry():
    edits, problems = plan([bind(entry("丙", source_line=4), "ent_c")])

    assert edits == []
    assert problems and "does not hold" in problems[0]


def test_an_invalid_binding_is_reported_not_raised():
    edits, problems = plan([bind(entry("甲", source_line=4), "ent_a", collection="nonsense")])

    assert edits == []
    assert problems and "collection" in problems[0]

    edits, problems = plan([bind(entry("甲", source_line=4), "ent_a", record_type="thread")])

    assert edits == []
    assert problems and "record_type" in problems[0]

    edits, problems = plan([bind(entry("甲", source_line=4), "")])

    assert edits == []
    assert problems and "record_id" in problems[0]


def test_the_self_check_rejects_a_plan_that_would_move_an_entry():
    """桩解析器故意把插入位置解析成另一条条目 ⇒ 自检必须整体拒绝。"""

    def drift(text: str) -> dict:
        return {"entries": [{"name": "别人", "kind": "character"}], "entry_count": 1}

    edits, problems = plan_marker_edits(
        "entities",
        PEOPLE,
        [bind(entry("甲", source_line=4), "ent_a")],
        project_id="p",
        path="人物.md",
        reparse=drift,
    )

    assert edits == []
    assert problems and "self_check" in problems[0]


def test_a_missing_parser_is_reported_instead_of_silently_skipping_the_self_check(monkeypatch):
    """真解析器到位后，这条要**注入**缺失，不能靠它不存在。"""

    from backend import story_marker_promotion

    monkeypatch.setattr(story_marker_promotion, "_default_reparse", lambda *args, **kwargs: None)

    edits, problems = plan_marker_edits(
        "entities", PEOPLE, [bind(entry("甲", source_line=4), "ent_a")], project_id="p", path="人物.md"
    )

    assert edits == []
    assert problems and "self_check_unavailable" in problems[0]
def test_plan_roundtrips_through_the_real_parser():
    """默认入口（不注入 reparse）走真解析器：插入后的正文必须被同一个解析器认成同一个身份。"""

    from backend.story_rule_documents import parse_story_rule_content

    text = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n'
    before = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    bound = BoundRuleEntry('entities', 0, before['entries'][0], 'entity', 'ent_a')

    edits, problems = plan_marker_edits('entities', text, [bound], project_id='p', path='人物.md')

    assert problems == []
    assert edits == [{'line': 5, 'text': '<!-- storyide:entity:ent_a -->\n'}]
    after = parse_story_rule_content(apply_marker_edits(text, edits), 'p', 'entities', '人物.md')
    assert after['entries'][0]['marker'] == {'kind': 'entity', 'id': 'ent_a'}
    assert after['entries'][0]['name'] == before['entries'][0]['name']
def test_a_copied_block_replaces_the_borrowed_marker_with_its_own():
    """复制块仍带原记录的 marker 时：绑定到副本 ID，并把那一行**替换**成副本自己的 marker。

    "存在任意 marker"不算完成 —— 计划必须给出替换整行的 `removeText`，而不是再插一行。
    """

    from backend.story_rule_documents import parse_story_rule_content

    text = (
        '# 人物设定\n\n## 人物\n\n<!-- storyide:entity:ent_original -->\n### 甲\n- 类型：character\n'
        '\n<!-- storyide:entity:ent_original -->\n### 甲\n- 类型：character\n'
    )
    entries = parse_story_rule_content(text, 'p', 'entities', '人物.md')['entries']
    assert [entry.get('marker', {}).get('id') for entry in entries] == ['ent_original', 'ent_original']

    edits, problems = plan_marker_edits(
        'entities',
        text,
        [
            BoundRuleEntry('entities', 0, entries[0], 'entity', 'ent_original'),
            BoundRuleEntry('entities', 1, entries[1], 'entity', 'ent_copy'),
        ],
        project_id='p',
        path='人物.md',
    )

    assert problems == []
    assert edits == [
        {
            'line': 9,
            'removeText': '<!-- storyide:entity:ent_original -->',
            'text': '<!-- storyide:entity:ent_copy -->\n',
        }
    ]
    after = parse_story_rule_content(apply_marker_edits(text, edits), 'p', 'entities', '人物.md')
    assert [entry.get('marker', {}).get('id') for entry in after['entries']] == ['ent_original', 'ent_copy']
