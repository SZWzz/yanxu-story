# 手写规则条目稳定身份 · Plan B（补 marker + 回执 + 前端）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让手写规则条目在首次同步后拿到**显式稳定身份**（`<!-- storyide:entity:<id> -->` 这种 marker），并且编辑器不会因为工具改写正文而跳光标、丢撤销、或陷入"补上→被抹→再补"的回环。

**Architecture:** 同步只**算**一份 promotion 计划（哪个条目的 marker 该插在哪一行），调用方按 CAS 落盘；落盘结果连同"插了哪几行"一起回给前端，前端把它当一次**最小 change** 应用（不是整篇替换），并跳过"算作作者编辑 / 计入撤销历史"这两条路径。

**Tech Stack:** Python 3.12 标准库 + FastAPI（既有）+ React/CodeMirror 6（既有）。不新增依赖。

**设计依据:** `docs/superpowers/specs/2026-10-03-handwritten-rule-entry-identity-design.md`（已提交 `b0e334d`）§4.3、§4.4、§4.5，以及 §6 里 promotion 与前端相关用例。依赖 Plan A 的 `backend/story_entry_identity.py`（`docs/superpowers/plans/2026-10-03-handwritten-rule-entry-identity-plan-a.md`）已实施。

## Global Constraints

- 前置条件：Plan A 已实施并入库；`backend/story_record_markdown.py` 等不再是 `??`。
- **同步函数本身绝不写文件**：`sync_story_rule_documents` 仍在 agent 读路径上被调用，它只产出计划。
- 落盘一律走 `DocumentService`（`_write_story_document`），带 `expected_fingerprint` 做 CAS；CAS 撞车与任何异常都**不许**让作者那次保存失败（HTTP 仍 200，原因写进 `story_sync`）。
- marker 形态与 GUI 生成的块**逐字一致**：`<!-- storyide:entity:<id> -->` 紧贴在 `### 标题` 上一行、中间不空行；世界条目插在 `- 名字：说明` 上一行。类型→marker 的映射复用既有那四支，不另抄。
- 回执里的 `line` 是**作者这次发出去的正文**里的 1 基行号；多条插入**从后往前**应用。
- 前端最小 diff 三条硬要求：不进 undo 历史、不被上报为作者编辑、不把刚保存干净的草稿重新标脏。
- Python：`.venv\Scripts\python.exe`（Windows）。前端：`npm --prefix frontend run test` / `run build` / `run test:browser`。
- 每个任务末尾提交一次。

## File Structure

| 文件 | 责任 |
|---|---|
| `backend/story_rule_documents.py`（修改） | 位置版行扫描 + 条目带 `source_line` / `heading_level` |
| `backend/story_marker_promotion.py`（新建） | **纯函数**：由"条目 + 本轮记录 id"算出 marker 插入计划，并自检计划是否真的能解析出同一批条目 |
| `tests/test_story_rule_positions.py`（新建） | Task 1 的位置与注释语义测试 |
| `tests/test_story_marker_promotion.py`（新建） | Task 2 的计划器单测 |
| `backend/story_record_markdown.py`（修改） | 同步结果里带 `promotion_plan` |
| `backend/http/routers/documents.py`（修改） | 落盘 + 回执（CAS、失败容错） |
| `tests/test_story_marker_promotion_api.py`（新建） | Task 3 的 HTTP 级集成测试 |
| `frontend/src/domain/markerInsertions.ts`（新建） | 纯函数：按行号把 marker 行插进文本 / 算成 CodeMirror changes |
| `frontend/src/services/documents.ts`（修改） | `saveDocument` 解析 `story_sync.promotion` |
| `frontend/src/state/documents.ts`（修改） | 新动作 `applyServerEdits`（贴文本 + 重定基准 + 发编辑请求） |
| `frontend/src/components/editor/MarkdownEditor.tsx`（修改） | 最小 change 应用 + 自定义 annotation |
| `frontend/browser-tests/marker-promotion.spec.ts`（新建） | 浏览器级：插入 marker 后光标不跳 |

---

### Task 1: 条目带上它在文件里的行号

**Files:**
- Modify: `backend/story_rule_documents.py`（新增 `_section_lines_with_positions`；`_named_rule_blocks` 与 `_parse_world_rules` 改用它；条目加 `source_line`、`heading_level`）
- Test: `tests/test_story_rule_positions.py`

**Interfaces:**
- Consumes: 既有 `_section_lines`、`_strip_markdown_comment`、`_named_rule_blocks`、`STORY_MARKER_RE`
- Produces: 每个条目多两个键 —— `source_line`（0 基，指向该条目**标题/规则行**在原文件里的行号）、`heading_level`（实体/故事线是 2 或 3，世界条目是 `None`）；`_section_lines_with_positions(content, names, *, retain_unknown_level_two=False) -> tuple[str, list[str], list[int]]`

**为什么不能只改一行**：`_section_lines` 在 `_without_markdown_comments(content).splitlines()` 上迭代 —— 那个函数把 `<!-- ... -->`（**可跨行**）整段连同行尾一起删掉，所以"去注释后的第 n 行"跟"原文件的第 n 行"不是一个东西。要拿到文件行号，只能在原文件的行上走，并且逐行复现既有的注释语义：

- 行内注释（同一行有 `<!--` 和 `-->`）是**先被整段删掉、再交给 `_strip_markdown_comment`**，所以 `- 类型：character <!-- c -->` 仍然是一个字段；
- 跨行注释整段消失（`_without_markdown_comments` 用 `DOTALL`），普通注释行不留痕；
- **独立 marker 行受保护**：哪怕它嵌在一段跨行注释里也不会被当成条目（这是既有代码专门处理过的一种老项目写法）。

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_story_rule_positions.py`：

```python
"""条目要能说出自己在文件里的哪一行 —— 补 marker 全靠这个位置。"""

from pathlib import Path

from backend.story_rule_documents import parse_story_rule_document


def parse(tmp_path: Path, module: str, name: str, text: str) -> dict:
    (tmp_path / name).write_text(text, encoding="utf-8", newline="")
    return parse_story_rule_document(tmp_path, "pos", module)


def lines_of(tmp_path: Path, name: str) -> list[str]:
    return (tmp_path / name).read_text(encoding="utf-8").splitlines()


def test_entity_entries_report_the_line_of_their_heading(tmp_path):
    text = (
        "# 人物设定\n"      # 0
        "\n"                # 1
        "## 人物\n"          # 2
        "\n"                # 3
        "### 甲\n"           # 4
        "- 类型：character\n" # 5
        "\n"                # 6
        "### 乙\n"           # 7
        "- 类型：character\n" # 8
    )
    document = parse(tmp_path, "entities", "人物.md", text)
    entries = document["entries"]
    assert [entry["name"] for entry in entries] == ["甲", "乙"]
    assert [entry["source_line"] for entry in entries] == [4, 7]
    assert [entry["heading_level"] for entry in entries] == [3, 3]
    for entry in entries:
        assert lines_of(tmp_path, "人物.md")[entry["source_line"]].startswith("### ")


def test_an_inline_comment_does_not_move_the_heading_line(tmp_path):
    text = (
        "# 人物设定\n"
        "\n"
        "## 人物\n"
        "\n"
        "<!-- 示例格式（不会被读取）：### 顾宁 -->\n"
        "### 甲\n"
        "- 类型：character <!-- 行内注释 -->\n"
    )
    document = parse(tmp_path, "entities", "人物.md", text)
    entries = document["entries"]
    assert [entry["name"] for entry in entries] == ["甲"]
    assert entries[0]["source_line"] == 5
    assert entries[0]["kind"] == "character"


def test_a_marker_nested_in_a_legacy_multiline_comment_is_not_an_entry(tmp_path):
    """老项目那种跨行示例注释：里面的 marker 不许被读成条目（既有行为，不许退化）。"""
    text = (
        "# 人物设定\n"
        "\n"
        "## 人物\n"
        "\n"
        "<!-- 示例：\n"
        "<!-- storyide:entity:ent_should_not_win -->\n"
        "### 示例人物\n"
        "- 类型：character\n"
        "-->\n"
        "### 甲\n"
        "- 类型：character\n"
    )
    document = parse(tmp_path, "entities", "人物.md", text)
    entries = document["entries"]
    assert [entry["name"] for entry in entries] == ["甲"]
    assert entries[0]["source_line"] == 10
    assert entries[0]["marker"] is None


def test_a_protected_marker_outside_a_comment_keeps_its_identity_and_line(tmp_path):
    text = (
        "# 人物设定\n"
        "\n"
        "## 人物\n"
        "\n"
        "<!-- storyide:entity:ent_a -->\n"
        "### 甲\n"
        "- 类型：character\n"
    )
    document = parse(tmp_path, "entities", "人物.md", text)
    entries = document["entries"]
    assert [entry["name"] for entry in entries] == ["甲"]
    assert entries[0]["marker"] == {"kind": "entity", "id": "ent_a"}
    assert entries[0]["source_line"] == 5


def test_world_rules_report_the_line_of_the_rule_item(tmp_path):
    text = (
        "# 世界设定\n"       # 0
        "\n"                 # 1
        "## 规则\n"           # 2
        "\n"                 # 3
        "- 时代：蒸汽与潮汐\n"  # 4
        "- 灯塔：月蚀前点亮\n"  # 5
    )
    document = parse(tmp_path, "world", "世界.md", text)
    rules = document["rules"]
    assert [rule["name"] for rule in rules] == ["时代", "灯塔"]
    assert [rule["source_line"] for rule in rules] == [4, 5]
    assert lines_of(tmp_path, "世界.md")[rules[0]["source_line"]].startswith("- 时代：")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_positions.py`
Expected: FAIL —— `KeyError: 'source_line'`（前四条与第五条各报一次）

- [ ] **Step 3: 实现**

在 `backend/story_rule_documents.py` 里紧挨 `_section_lines` 之后新增（`_section_lines` 本身不动，它还有别的调用方）：

```python
def _section_lines_with_positions(
    content: str,
    names: set[str],
    *,
    retain_unknown_level_two: bool = False,
) -> tuple[str, list[str], list[int]]:
    """与 `_section_lines` 同一趟走法，但额外给出每行在**原文件**里的下标。

    `_section_lines` 在 `_without_markdown_comments(content).splitlines()` 上迭代：那个
    函数把 `<!-- ... -->`（可跨行）整段连同行尾一起删掉，所以"去注释后的第 n 行"与"原
    文件的第 n 行"不是一个东西。补 marker 要的正是后者，因此这里在原文件的行上走，并
    逐行复现既有的三条注释语义：

    1. 行内注释先整段删掉、再交给 `_strip_markdown_comment`（所以带行内注释的字段行仍然
       是字段行）；
    2. 跨行注释整段消失；
    3. 独立 marker 行受保护 —— 嵌在跨行注释里的 marker 不许被读成条目。
    """

    wanted = {_normalized_rule_key(name) for name in names}
    active_title = ""
    collected: list[str] = []
    positions: list[int] = []
    active = False
    in_comment = False
    for index, raw_line in enumerate(content.splitlines()):
        if in_comment:
            if "-->" in raw_line:
                in_comment = False
            continue
        if (
            "<!--" in raw_line
            and "-->" not in raw_line
            and not STORY_MARKER_RE.match(raw_line)
        ):
            in_comment = True
            # 整段注释在原处只留一个空行（与去注释后的空行位置对应），不参与成块判定。
            if active:
                collected.append("")
                positions.append(index)
            continue
        without_inline = (
            re.sub(r"<!--.*?-->", "", raw_line) if "-->" in raw_line else raw_line
        )
        line = _strip_markdown_comment(without_inline)
        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group("marks"))
            title = heading.group("title").strip()
            if level == 1:
                if active:
                    break
                active = False
                active_title = ""
                continue
            if level == 2:
                normalized_title = _normalized_rule_key(title)
                if active:
                    if normalized_title in _KNOWN_RULE_SECTION_TITLES:
                        break
                    if retain_unknown_level_two:
                        collected.append(line)
                        positions.append(index)
                        continue
                    break
                active = normalized_title in wanted
                active_title = title if active else ""
                continue
        if active:
            collected.append(line)
            positions.append(index)
    return active_title, collected, positions
```

`_named_rule_blocks` 改成用它并记住行号（其余分类逻辑一字不动）：

```python
def _named_rule_blocks(content: str, names: set[str]) -> tuple[str, list[dict[str, Any]]]:
    section_title, lines, positions = _section_lines_with_positions(
        content, names, retain_unknown_level_two=True
    )
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    pending_marker: dict[str, str] | None = None
    pending_marker_line: int | None = None
    for offset, raw_line in enumerate(lines):
        source_line = positions[offset]
        line = _strip_markdown_comment(raw_line)
        marker = _story_marker(line)
        if marker:
            pending_marker = marker
            pending_marker_line = source_line
            continue
        heading = HEADING_RE.match(line)
        is_level_three_entry = heading and len(heading.group("marks")) == 3
        is_legacy_level_two_entry = (
            heading
            and len(heading.group("marks")) == 2
            and _normalized_rule_key(heading.group("title")) not in _KNOWN_RULE_SECTION_TITLES
        )
        if is_level_three_entry or is_legacy_level_two_entry:
            if current is not None:
                current["fields"] = _field_map(current.pop("lines", []))
                blocks.append(current)
            current = {
                "title": heading.group("title").strip(),
                "heading_level": len(heading.group("marks")),
                "source_line": source_line,
                "marker_line": pending_marker_line,
                "lines": [],
            }
            if pending_marker:
                current["marker"] = pending_marker
                pending_marker = None
                pending_marker_line = None
        elif current is not None:
            current["lines"].append(line)
    if current is not None:
        current["fields"] = _field_map(current.pop("lines", []))
        blocks.append(current)
    return section_title, [
        block
        for block in blocks
        if block.get("title")
        and (block.get("heading_level") == 3 or block.get("fields"))
    ]
```

`_parse_world_rules` 同样改成位置版（它现在用 `_section_lines`），**函数体除加位置外一字不动**：

```python
def _parse_world_rules(content: str) -> list[dict[str, str]]:
    _section, lines, positions = _section_lines_with_positions(
        content, {"规则", "世界规则", "约束", "rules", "world rules"}
    )
    rules: list[dict[str, str]] = []
    pending_marker: dict[str, str] | None = None
    for offset, raw_line in enumerate(lines):
        marker = _story_marker(raw_line)
        if marker:
            pending_marker = marker
            continue
        line = raw_line.strip()
        if not line.startswith(("-", "*")):
            continue
        text = line[1:].strip()
        if not text:
            continue
        if ":" in text or "：" in text:
            key, value = re.split(r"[:：]", text, maxsplit=1)
            rule = {"name": key.strip(), "value": value.strip(), "text": text}
        else:
            rule = {"name": "规则", "value": text, "text": text}
        rule["source_line"] = positions[offset]
        if is_owner_world_field(rule.get("name")):
            if not rules:
                raise StoryStateError("所属世界字段必须跟在一条世界规则后")
            rules[-1]["owner_world_name"] = parse_owner_world_field(rule.get("value")) or ""
            continue
        if pending_marker:
            rule["marker"] = pending_marker
            pending_marker = None
        rules.append(rule)
    return rules
```

> 注意两处**不许顺手改**的地方：`所属世界` 那一支持的是 `continue`（`pending_marker` 不解引用，
> 所以紧跟其后的 marker 会挂到再下一条真正入册的规则上），以及 `rule` 的 `text` 键要保留。

最后 `_parse_rule_document_content` 把两个键带进条目（`world` 与 `entities` 两支；关系/事实/故事线的条目是块，需要 `source_line` 时从 `block` 取）：

```python
            rules.append({
                **source,
                **rule,
                "id": public_id,
                "source_entry_key": source_key,
                "source_line": rule.get("source_line"),
                "marker_line": rule.get("marker_line"),
                "heading_level": None,
            })
```

```python
            entries.append({
                **source,
                "id": public_id,
                "source_entry_key": source_key,
                "source_line": block.get("source_line"),
                "marker_line": block.get("marker_line"),
                "heading_level": block.get("heading_level"),
                "marker": block.get("marker"),
                "name": name,
                ...
            })
```

关系/事实/故事线三支同样在 `{**source, ...}` 里补 `"source_line": block.get("source_line")`、
`"heading_level": block.get("heading_level")`。

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_positions.py tests/test_story_knowledge.py tests/test_story_rule_sync_projection.py tests/test_project_entry.py`
Expected: 全绿。`GOLDEN` 必须一字不变（这一步只加键，不改判定）。

- [ ] **Step 5: 提交**

```bash
git add backend/story_rule_documents.py tests/test_story_rule_positions.py
git commit -m "feat(story-sync): 条目带上它在文件里的行号（含注释语义的位置版扫描）"
```

---

### Task 2: promotion 计划器（纯函数）

**Files:**
- Create: `backend/story_marker_promotion.py`
- Test: `tests/test_story_marker_promotion.py`

**Interfaces:**
- Consumes: 条目（Plan A/B 的键：`name`、`kind`、`source_entry_key`、`marker`、`source_line`）、本轮的"条目下标 → 记录 id"
- Produces: `plan_marker_insertions(module, content, entries, record_ids_by_entry, *, path) -> tuple[list[dict], list[str]]` —— 返回 `(insertions, problems)`；`insertions` 形如 `[{"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"}]`（`line` 是 1 基、指向标题行；`text` 自带换行），`problems` 非空表示**不许落盘**

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_story_marker_promotion.py`：

```python
"""promotion 计划：只算不写；算不准就报 problems，绝不猜着插。"""

from backend.story_marker_promotion import plan_marker_insertions


def position_key(module: str, path: str, index: int) -> str:
    """手写条目的兼容身份（解析器给的那种）。格式只在这一个地方出现。"""

    return f"position:{module}:{path}:{index}"


PEOPLE = (
    "# 人物设定\n"
    "\n"
    "## 人物\n"
    "\n"
    "### 甲\n"
    "- 类型：character\n"
    "\n"
    "### 乙\n"
    "- 类型：character\n"
)


def entries_from(text: str) -> list[dict]:
    """照着解析器会给出的形状手搓条目（位置与 Task 1 的实现一致）。"""

    result = []
    for index, line in enumerate(text.splitlines()):
        if line.startswith("### "):
            result.append(
                {
                    "name": line[4:].strip(),
                    "kind": "character",
                    "source_entry_key": f"position:entities:人物.md:{len(result)}",
                    "marker": None,
                    "source_line": index,
                }
            )
    return result


def test_plans_one_marker_line_immediately_above_each_heading():
    entries = entries_from(PEOPLE)
    insertions, problems = plan_marker_insertions(
        "entities",
        PEOPLE,
        entries,
        {0: "ent_a", 1: "ent_b"},
        path="人物.md",
    )
    assert problems == []
    assert insertions == [
        {"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"},
        {"line": 8, "text": "<!-- storyide:entity:ent_b -->\n"},
    ]


def test_an_entry_that_already_has_a_marker_is_not_planned_again():
    text = PEOPLE.replace("### 甲", "<!-- storyide:entity:ent_a -->\n### 甲")
    entries = entries_from(text)
    entries[0]["marker"] = {"kind": "entity", "id": "ent_a"}
    insertions, problems = plan_marker_insertions(
        "entities", text, entries, {0: "ent_a", 1: "ent_b"}, path="人物.md"
    )
    assert problems == []
    assert [item["line"] for item in insertions] == [9]


def test_an_entry_without_a_record_is_left_alone():
    entries = entries_from(PEOPLE)
    insertions, problems = plan_marker_insertions(
        "entities", PEOPLE, entries, {0: "ent_a"}, path="人物.md"
    )
    assert problems == []
    assert [item["line"] for item in insertions] == [5]


def test_a_heading_that_no_longer_matches_its_entry_is_reported_not_written():
    entries = entries_from(PEOPLE)
    entries[0]["name"] = "丙"  # 文档里已经没有这个标题了
    insertions, problems = plan_marker_insertions(
        "entities", PEOPLE, entries, {0: "ent_a", 1: "ent_b"}, path="人物.md"
    )
    assert insertions == []
    assert problems and "丙" in problems[0]


def test_the_planned_document_still_parses_into_the_same_entries():
    """落盘前的自检：插完之后再解析，条目数与身份必须对得上。"""

    entries = entries_from(PEOPLE)
    insertions, _ = plan_marker_insertions(
        "entities", PEOPLE, entries, {0: "ent_a", 1: "ent_b"}, path="人物.md"
    )
    applied = _apply(PEOPLE, insertions)
    reparsed = entries_from(applied)
    assert [entry["name"] for entry in reparsed] == ["甲", "乙"]
    assert [entry["marker"]["id"] for entry in reparsed] == ["ent_a", "ent_b"]


def test_world_rules_get_their_marker_above_the_list_item():
    text = "# 世界设定\n\n## 规则\n\n- 时代：蒸汽与潮汐\n"
    entries = [
        {
            "name": "时代",
            "value": "蒸汽与潮汐",
            "source_entry_key": position_key("world", "世界.md", 0),
            "marker": None,
            "source_line": 4,
        }
    ]
    insertions, problems = plan_marker_insertions(
        "world", text, entries, {0: "ent_w"}, path="世界.md"
    )
    assert problems == []
    assert insertions == [{"line": 5, "text": "<!-- storyide:entity:ent_w -->\n"}]


def _apply(text: str, insertions: list[dict]) -> str:
    lines = text.splitlines(keepends=True)
    for item in sorted(insertions, key=lambda row: row["line"], reverse=True):
        lines.insert(item["line"] - 1, item["text"])
    return "".join(lines)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion.py`
Expected: FAIL —— `ModuleNotFoundError: No module named 'backend.story_marker_promotion'`

- [ ] **Step 3: 写实现**

创建 `backend/story_marker_promotion.py`：

```python
"""手写条目的 marker 补写计划（设计 §4.3 / §4.4）。

同步只出计划、调用方落盘：这个模块是纯函数 —— 拿条目与"条目 → 记录 id"的映射，
算出"哪一行前面该插什么 marker"，并在返回前**自检**：把计划应用到一个字符串上、
重新解析一遍，条目数与 marker 身份必须与计划一致；对不上就把理由写进 `problems`，
调用方据此拒绝落盘（宁可不补，也不许把 marker 插错地方）。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

MARKER_KIND_BY_RECORD_TYPE = {
    "entity": "entity",
    "relationship": "relationship",
    "fact": "fact",
    "thread": "thread",
}

WORLD_RECORD_TYPE = "entity"


def marker_text(record_type: str, record_id: str) -> str:
    kind = MARKER_KIND_BY_RECORD_TYPE[record_type]
    return f"<!-- storyide:{kind}:{record_id} -->"


def plan_marker_insertions(
    record_type: str,
    content: str,
    entries: Sequence[Mapping[str, Any]],
    record_ids_by_entry: Mapping[int, str],
    *,
    path: str,
) -> tuple[list[dict[str, Any]], list[str]]:
    """返回 `(insertions, problems)`；`problems` 非空时调用方必须放弃落盘。"""

    lines = content.splitlines()
    problems: list[str] = []
    insertions: list[dict[str, Any]] = []
    for entry_index, entry in enumerate(entries):
        if entry.get("marker"):
            continue  # 已有身份：不重复补（自愈由下一轮负责）
        record_id = str(record_ids_by_entry.get(entry_index) or "").strip()
        if not record_id:
            continue  # 本轮没认领到记录（新建失败/被裁决）⇒ 这一条不动
        source_line = entry.get("source_line")
        if not isinstance(source_line, int) or source_line < 0 or source_line >= len(lines):
            problems.append(
                f"{path}: {entry.get('name')}: no usable source line for promotion"
            )
            continue
        heading = lines[source_line]
        expected = str(entry.get("name") or "").strip()
        if expected not in heading:
            problems.append(
                f"{path}: {expected}: the line recorded for this entry no longer holds it "
                f"(line {source_line + 1}: {heading!r})"
            )
            continue
        insertions.append(
            {
                "line": source_line + 1,
                "text": f"{marker_text(record_type, record_id)}\n",
            }
        )
    if problems:
        return [], problems
    return insertions, []


def apply_insertions(content: str, insertions: Sequence[Mapping[str, Any]]) -> str:
    """把计划应用成新文本（从后往前，免得多条插入互相顶掉行号）。"""

    lines = content.splitlines(keepends=True)
    for item in sorted(insertions, key=lambda row: int(row["line"]), reverse=True):
        lines.insert(int(item["line"]) - 1, str(item["text"]))
    return "".join(lines)
```

（自检那一步交给调用方：它拿到 `insertions` 后先 `apply_insertions` + 重新解析，条目数与 marker
一致才落盘 —— 这条在 Task 3 的 Step 3 里写成代码。）

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion.py`
Expected: `6 passed`

- [ ] **Step 5: 提交**

```bash
git add backend/story_marker_promotion.py tests/test_story_marker_promotion.py
git commit -m "feat(story-sync): marker 补写计划器（只算不写，算不准就报 problems）"
```

---

### Task 3: 同步出计划、路由落盘、回执带插入清单

**Files:**
- Modify: `backend/story_record_markdown.py`（结果里带 `promotion_plan`）
- Modify: `backend/http/routers/documents.py`（`sync_saved_story_rule_document` 落盘 + 回执）
- Test: `tests/test_story_marker_promotion_api.py`

**Interfaces:**
- Consumes: `plan_marker_insertions` / `apply_insertions`（Task 2）、Task 1 的 `source_line`、Plan A 的 `assignment.matched`、既有 `_write_story_document`
- Produces:
  - `sync` 结果新增 `promotion_plan: {path: {"record_type": str, "insertions": [...], "entry_count": int}}`
  - `PUT /api/documents/{id}/content` 的回执新增 `story_sync.promotion = {"documents": {path: {"content_fingerprint": str, "insertions": [...]}}, "skipped": [{"path", "reason"}]}`

- [ ] **Step 1: 写失败的测试**

创建 `tests/test_story_marker_promotion_api.py`：

```python
"""作者保存一次 ⇒ 手写条目拿到 marker；第二次保存不再改动文件。"""

import hashlib

from backend import main
from fastapi.testclient import TestClient


PEOPLE = (
    "# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n- 状态：active\n\n"
    "### 乙\n- 类型：character\n- 状态：active\n"
)


def _setup(monkeypatch, tmp_path, text: str, project: str = "promote"):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    project_id = client.post(
        "/api/story/projects", json={"project_id": project, "name": project}
    ).json()["id"]
    notes = tmp_path / ".storyide" / "projects" / project_id / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "人物.md").write_text(text, encoding="utf-8", newline="")
    client.post("/api/documents/scan", params={"project_id": project_id})
    document_id = next(
        row["document_id"]
        for row in client.get(
            "/api/documents", params={"project_id": project_id, "limit": 500}
        ).json()["documents"]
        if row["path"] == "人物.md"
    )
    return client, project_id, notes, document_id


def _save(client, project_id, notes, document_id, content: str, operation_id: str):
    response = client.put(
        f"/api/documents/{document_id}/content?project_id={project_id}",
        json={
            "content": content,
            "expected_fingerprint": hashlib.sha256((notes / "人物.md").read_bytes()).hexdigest(),
            "operation_id": operation_id,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_first_save_promotes_handwritten_entries_and_reports_the_insertions(monkeypatch, tmp_path):
    client, project_id, notes, document_id = _setup(monkeypatch, tmp_path, PEOPLE)

    body = _save(client, project_id, notes, document_id, PEOPLE, "promote-1")

    on_disk = (notes / "人物.md").read_text(encoding="utf-8")
    assert on_disk.count("<!-- storyide:entity:") == 2
    assert "<!-- storyide:entity:" in on_disk.split("### 甲")[0]
    promotion = body["story_sync"]["promotion"]
    document = promotion["documents"]["人物.md"]
    assert [item["line"] for item in document["insertions"]] == [5, 8]
    assert document["content_fingerprint"] == hashlib.sha256(
        (notes / "人物.md").read_bytes()
    ).hexdigest()


def test_second_save_is_a_no_op_because_the_markers_stay(monkeypatch, tmp_path):
    client, project_id, notes, document_id = _setup(monkeypatch, tmp_path, PEOPLE)
    first = _save(client, project_id, notes, document_id, PEOPLE, "promote-1")
    promoted = (notes / "人物.md").read_text(encoding="utf-8")

    second = _save(client, project_id, notes, document_id, promoted, "promote-2")

    assert (notes / "人物.md").read_text(encoding="utf-8") == promoted
    assert second["story_sync"]["promotion"]["documents"] == {}
    assert second["content_fingerprint"] == first["story_sync"]["promotion"]["documents"]["人物.md"]["content_fingerprint"]


def test_a_marker_the_author_deleted_is_restored_on_the_next_save(monkeypatch, tmp_path):
    client, project_id, notes, document_id = _setup(monkeypatch, tmp_path, PEOPLE)
    _save(client, project_id, notes, document_id, PEOPLE, "promote-1")

    stripped = PEOPLE  # 作者把两行 marker 都删了
    _save(client, project_id, notes, document_id, stripped, "promote-2")

    assert (notes / "人物.md").read_text(encoding="utf-8").count("<!-- storyide:entity:") == 2


def test_a_promotion_failure_never_fails_the_authors_save(monkeypatch, tmp_path):
    from backend.http.routers import documents as documents_router

    client, project_id, notes, document_id = _setup(monkeypatch, tmp_path, PEOPLE)

    def explode(*args, **kwargs):
        raise RuntimeError("promotion is on fire")

    monkeypatch.setattr(documents_router, "apply_insertions", explode)
    body = _save(client, project_id, notes, document_id, PEOPLE, "promote-boom")

    # 作者那次保存照样成功，磁盘上就是他发来的字节（没有 marker），原因是 skipped。
    assert body["success"] is True
    assert (notes / "人物.md").read_text(encoding="utf-8") == PEOPLE
    promotion = body["story_sync"]["promotion"]
    assert promotion["documents"] == {}
    assert promotion["skipped"] and promotion["skipped"][0]["path"] == "人物.md"


def test_a_promotion_that_would_change_the_entry_set_is_refused(monkeypatch, tmp_path):
    """落盘前的自检：插完之后重新解析，条目数对不上就不写（宁可不补）。"""
    from backend.http.routers import documents as documents_router

    client, project_id, notes, document_id = _setup(monkeypatch, tmp_path, PEOPLE)
    monkeypatch.setattr(
        documents_router,
        "plan_marker_insertions",
        lambda *args, **kwargs: ([{"line": 1, "text": "<!-- storyide:entity:ent_x -->\n"}], []),
    )
    body = _save(client, project_id, notes, document_id, PEOPLE, "promote-mismatch")

    assert (notes / "人物.md").read_text(encoding="utf-8") == PEOPLE
    assert body["story_sync"]["promotion"]["skipped"]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion_api.py`
Expected: FAIL —— 磁盘上没有 marker（`assert 0 == 2`）

- [ ] **Step 3: 实现**

`backend/story_record_markdown.py`：`_sync_result` 预置 `"promotion_plan": {}`；在 Plan A 的实体/关系/事实/故事线分支里，把"该条目认领到哪条记录"整理成 `record_ids_by_entry`，然后调用计划器：

```python
            record_ids_by_entry = {
                entry_index: str(records[record_index].get("id") or "")
                for entry_index, record_index in assignment.matched.items()
            }
            insertions, problems = plan_marker_insertions(
                "entity", content_of_this_document, entries, record_ids_by_entry, path=str(document["path"])
            )
            if problems:
                result["warnings"].extend(problems)
            elif insertions:
                result["promotion_plan"][str(document["path"])] = {
                    "record_type": "entity",
                    "insertions": insertions,
                    "entry_count": len(entries),
                }
```

> 文档正文从哪来：`view["documents"][module]` 里带上原始正文（若没有，就在 `read_story_rule_documents` 的
> 每份文档结果里补一个 `"content": <该文件读到的文本>`；这是同一趟读盘，不额外读一次）。

`backend/http/routers/documents.py`：`sync_saved_story_rule_document` 在同步之后落盘 promotion：

```python
def apply_story_rule_promotion(notes_dir, project_id, story_sync):
    """把同步给出的 marker 计划落到文件上；任何失败都只记进回执，不抛。"""

    plan = (story_sync or {}).get("promotion_plan") or {}
    if not plan:
        return {"documents": {}, "skipped": []}
    store = get_story_store(project_id)
    documents: dict[str, Any] = {}
    skipped: list[dict[str, Any]] = []
    for path, item in plan.items():
        try:
            target = Path(notes_dir) / path
            content = target.read_text(encoding="utf-8")
            applied = apply_insertions(content, item["insertions"])
            if applied == content:
                skipped.append({"path": path, "reason": "unchanged"})
                continue
            written = _write_story_document(
                store,
                Path(notes_dir),
                path,
                applied,
                expected_fingerprint=content_fingerprint(content),
            )
            documents[path] = {
                "content_fingerprint": written.get("content_fingerprint"),
                "insertions": item["insertions"],
            }
        except Exception as exc:  # CAS 撞车与解析异常同待遇：只记账
            logger.exception("Story marker promotion failed for project %s (%s)", project_id, path)
            skipped.append({"path": path, "reason": safe_error_message(exc, "marker 未能补写")})
    return {"documents": documents, "skipped": skipped}
```

在 `sync_saved_story_rule_document` 的返回处接上：

```python
    result = sync_story_rule_documents(notes_dir, get_story_store(project_id))
    result["trigger_module"] = module
    result["promotion"] = apply_story_rule_promotion(notes_dir, project_id, result)
    return result
```

并在落盘之后**重解析自检**（计划器的安全网）：把 `applied` 重新解析一遍，条目数与
`item["entry_count"]` 不一致、或有条目仍缺 marker，就**不写**、记 `skipped`。

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion_api.py tests/test_document_workspace.py tests/test_project_entry.py tests/test_story_knowledge.py`
Expected: 全绿（`test_document_workspace.py` 仅剩 2 条 Windows symlink 环境失败）

- [ ] **Step 5: 提交**

```bash
git add backend/story_record_markdown.py backend/http/routers/documents.py tests/test_story_marker_promotion_api.py
git commit -m "feat(story-sync): 保存后给手写条目补 marker，回执带插入清单"
```

---

### Task 4: 前端最小 diff（客户端的三个陷阱）

**Files:**
- Create: `frontend/src/domain/markerInsertions.ts`
- Create: `frontend/src/domain/markerInsertions.test.ts`
- Modify: `frontend/src/services/documents.ts`
- Modify: `frontend/src/state/documents.ts`
- Modify: `frontend/src/components/editor/MarkdownEditor.tsx`
- Create: `frontend/browser-tests/marker-promotion.spec.ts`

**Interfaces:**
- Consumes: 回执 `story_sync.promotion`（Task 3）
- Produces:
  - `applyInsertions(text: string, insertions: Insertion[]): string`
  - `insertionsToChanges(text: string, insertions: Insertion[]): { from: number; insert: string }[]`
  - `SaveResult` 的 `ok` 变体新增 `promotion?: { fingerprint: string; insertions: Insertion[] }`
  - store 新动作 `applyServerEdits(documentId, sentContent, fingerprint, insertions)`

- [ ] **Step 1: 写纯函数与它的失败测试**

创建 `frontend/src/domain/markerInsertions.test.ts`：

```ts
import { describe, expect, it } from 'vitest';

import { applyInsertions, insertionsToChanges } from './markerInsertions';

const TEXT = 'a\nb\nc\n';

describe('marker insertions', () => {
  it('inserts each marker line above the line the receipt named', () => {
    expect(applyInsertions(TEXT, [
      { line: 2, text: '<!-- storyide:entity:ent_a -->\n' },
      { line: 3, text: '<!-- storyide:entity:ent_b -->\n' },
    ])).toBe('a\n<!-- storyide:entity:ent_a -->\nb\n<!-- storyide:entity:ent_b -->\nc\n');
  });

  it('applies later lines first so earlier markers do not shift them', () => {
    const applied = applyInsertions(TEXT, [
      { line: 1, text: 'X\n' },
      { line: 3, text: 'Y\n' },
    ]);
    expect(applied).toBe('X\na\nb\nY\nc\n');
  });

  it('reports offsets against the original text, descending', () => {
    const changes = insertionsToChanges(TEXT, [
      { line: 1, text: 'X\n' },
      { line: 3, text: 'Y\n' },
    ]);
    expect(changes).toEqual([
      { from: 4, insert: 'Y\n' },
      { from: 0, insert: 'X\n' },
    ]);
  });

  it('ignores a line number outside the document', () => {
    expect(insertionsToChanges(TEXT, [{ line: 99, text: 'X\n' }])).toEqual([]);
    expect(applyInsertions(TEXT, [{ line: 99, text: 'X\n' }])).toBe(TEXT);
  });
});
```

创建 `frontend/src/domain/markerInsertions.ts`：

```ts
/**
 * 补 marker 的落点换算。
 *
 * 回执给的是"行号 + 要插的整行"（用行号而不是字符偏移，是因为偏移在 Python 是码点、
 * 在 JS 是 UTF-16 码元，遇到非 BMP 字会错位一格）。这里把行号换算成本地字符串上的
 * 偏移；多条插入一律**从后往前**，否则先插的那条会把后面的行号顶偏。
 *
 * 与编辑器共享：store 用 `applyInsertions` 把文本写进模型，编辑器用
 * `insertionsToChanges` 走最小 change（整篇替换会把光标扔到文末）。
 */

export interface Insertion {
  line: number;
  text: string;
}

function lineStartOffsets(text: string): number[] {
  const offsets = [0];
  for (let index = 0; index < text.length; index += 1) {
    if (text[index] === '\n') offsets.push(index + 1);
  }
  return offsets;
}

function sortedDescending(insertions: Insertion[]): Insertion[] {
  return [...insertions].sort((left, right) => right.line - left.line);
}

export function applyInsertions(text: string, insertions: Insertion[]): string {
  const offsets = lineStartOffsets(text);
  let result = text;
  for (const insertion of sortedDescending(insertions)) {
    const at = offsets[insertion.line - 1];
    if (at === undefined) continue;
    result = `${result.slice(0, at)}${insertion.text}${result.slice(at)}`;
  }
  return result;
}

export function insertionsToChanges(text: string, insertions: Insertion[]) {
  const offsets = lineStartOffsets(text);
  return sortedDescending(insertions)
    .map((insertion) => ({ from: offsets[insertion.line - 1], insert: insertion.text }))
    .filter((change): change is { from: number; insert: string } => change.from !== undefined);
}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `npm --prefix frontend test -- markerInsertions`
Expected: FAIL —— 找不到模块 `./markerInsertions`（写完上面的实现后应当 PASS；先只建 `.test.ts` 跑一次，确认它红）

- [ ] **Step 3: 接进保存链路**

`frontend/src/services/documents.ts` —— `SaveResult` 的 `ok` 变体与解析：

```ts
export type SaveResult =
  | {
      kind: 'ok';
      fingerprint: string;
      path: string;
      replayed: boolean;
      promotion?: { fingerprint: string; insertions: Insertion[] };
    }
  | { kind: 'conflict'; message: string }
  | { kind: 'outcome-unknown'; operationId: string; message: string }
  | Unauthorized
  | Failure;
```

```ts
  if (result.response.ok) {
    const payload = (result.body ?? {}) as {
      content_fingerprint?: unknown;
      path?: unknown;
      replayed?: unknown;
      story_sync?: unknown;
    };
    if (typeof payload.content_fingerprint !== 'string' || typeof payload.path !== 'string') {
      return { kind: 'failed', detail: 'malformed save payload' };
    }
    return {
      kind: 'ok',
      // 落盘补了 marker 之后，文件真正的当前版本是**补完之后**那个：下一次保存必须拿它当
      // 基准，否则会撞 409。这是本计划里最容易漏的一处（spec §4.5 的措辞已按此更正）。
      fingerprint: promotion?.fingerprint ?? payload.content_fingerprint,
      path: payload.path,
      replayed: payload.replayed === true,
      promotion,
    };
  }
```

```ts
/** 回执里"这份文档补了哪几行 marker"；没有就返回 undefined（普通文稿不付这份成本）。 */
function promotionFrom(storySync: unknown, path: string) {
  const promotion = (storySync as { promotion?: { documents?: Record<string, unknown> } } | null)
    ?.promotion;
  const document = promotion?.documents?.[path] as
    | { content_fingerprint?: unknown; insertions?: unknown }
    | undefined;
  if (!document || typeof document.content_fingerprint !== 'string') return undefined;
  if (!Array.isArray(document.insertions) || document.insertions.length === 0) return undefined;
  const insertions = document.insertions
    .filter((item): item is { line: number; text: string } =>
      typeof (item as { line?: unknown })?.line === 'number'
      && typeof (item as { text?: unknown })?.text === 'string')
    .map((item) => ({ line: item.line, text: item.text }));
  if (insertions.length === 0) return undefined;
  return { fingerprint: document.content_fingerprint, insertions };
}
```

`frontend/src/state/documents.ts` —— 新动作（一次动作里同时贴文本、重定基准、发编辑请求，
顺序不能拆：`markSaved` 会把 `baseContent` 记成当时的 `draft`，先贴再记才是干净的）：

```ts
  applyServerEdits: (documentId, sentContent, fingerprint, insertions) => {
    const target = get().openDocuments.find((document) => document.documentId === documentId);
    if (!target) return;
    const canSplice = target.draft === sentContent;
    const draft = canSplice ? applyInsertions(target.draft, insertions) : target.draft;
    set({
      openDocuments: get().openDocuments.map((document) =>
        document.documentId === documentId
          ? { ...document, draft, baseContent: draft, baseFingerprint: fingerprint, dirty: false }
          : document,
      ),
    });
    if (canSplice && insertions.length > 0) {
      const token = get().editorEditRequestSequence + 1;
      set({
        editorEditRequest: { documentId, insertions, token },
        editorEditRequestSequence: token,
      });
    }
    get().setSaveState(documentId, { phase: 'idle', savedAt: new Date().toISOString() });
  },

  clearEditorEditRequest: (documentId, token) => {
    const request = get().editorEditRequest;
    if (request && request.documentId === documentId && request.token === token) {
      set({ editorEditRequest: null });
    }
  },
```

配套的接口与初值（与既有 `editorSelectionRequest` 同形）：

```ts
export interface EditorEditRequest {
  documentId: string;
  insertions: Insertion[];
  token: number;
}
```

```ts
  editorEditRequest: EditorEditRequest | null;
  editorEditRequestSequence: number;
  applyServerEdits: (
    documentId: string,
    sentContent: string,
    fingerprint: string,
    insertions: Insertion[],
  ) => void;
  clearEditorEditRequest: (documentId: string, token: number) => void;
```

两个保存调用点改成"有 promotion 就走 `applyServerEdits`，否则照旧 `markSaved`"：
`frontend/src/shell/useAutosave.ts` 的 `settle`（`result.markSaved` 那一段）与
`frontend/src/shell/DocumentDock.tsx` 的 `saveNow`（`case 'ok'`）。

- [ ] **Step 4: 编辑器最小 change + 三个陷阱**

`frontend/src/components/editor/MarkdownEditor.tsx`：

```tsx
import { Annotation, EditorSelection, EditorState, type Extension } from '@codemirror/state';

/** 标记"这一笔是 StoryIDE 自己补的 marker"：不计入撤销、也不上报为作者编辑。 */
const storySyncPromotion = Annotation.define<boolean>();
```

props 加一格（与 `selectionRequest` 同形）：

```tsx
  editRequest?: { insertions: Insertion[]; token: number } | null;
  onEditRequestHandled?: (token: number) => void;
```

update listener 改成：

```tsx
      if (
        update.docChanged
        && !update.view.composing
        && !update.transactions.some((transaction) => transaction.annotation(storySyncPromotion))
      ) {
        sink.onChange(update.state.doc.toString());
      }
```

外部写入那个 effect 改成"优先走最小 change"（**不能**让整篇替换先跑，否则光标会被扔到文末）：

```tsx
  const { value, editRequest } = props;
  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    if (editRequest && editRequest.insertions.length > 0) {
      const changes = insertionsToChanges(view.state.doc.toString(), editRequest.insertions);
      if (changes.length > 0) {
        view.dispatch({
          changes,
          addToHistory: false,
          annotations: storySyncPromotion.of(true),
        });
      }
      handlers.current.onEditRequestHandled?.(editRequest.token);
      return;
    }
    const current = view.state.doc.toString();
    if (current === value) return;
    view.dispatch({
      changes: { from: 0, to: current.length, insert: value },
      userEvent: 'external',
    });
  }, [value, editRequest?.token, documentId]);
```

`frontend/src/components/editor/MarkdownEditor.test.tsx`（jsdom）**不加用例**：这三条性质
（最小 change、不进撤销、不上报）依赖 CodeMirror 真实的 selection 映射与历史栈，jsdom 里跑不出
可信结论 —— 按仓库既有约定放进浏览器用例（下一步）。

- [ ] **Step 5: 浏览器级：三条性质一起钉**

创建 `frontend/browser-tests/marker-promotion.spec.ts`：打开一份含两个条目的 `人物.md`，
把光标放在第二个条目的标题行开头、并记下草稿的 dirty 状态，然后触发一次带 `insertions` 的回执
（`{line: 5, text: '<!-- storyide:entity:ent_a -->\n'}`），断言五件事：

1. 编辑器文本在该行前面多出了 marker 行，且**其余文本一字未变**；
2. **光标还在原来那一行标题上**（行内容 `### 乙` 不变，只是行号 +1）；
3. 按一次 Ctrl+Z（Meta+Z）**不会**把 marker 撤掉（撤销栈里没有这一笔），文本仍是带 marker 的那份；
4. 草稿**没有被标脏**（保存指示器仍是"已保存"，不会因为这次改写触发第二次保存）；
5. 紧接着再触发一次同样的回执（模拟服务端重发）**不会**重复插入第二份 marker。

Run: `npm --prefix frontend run test:browser -- marker-promotion`
Expected: PASS

- [ ] **Step 6: 跑前端门并提交**

Run: `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build`
Expected: 全绿

```bash
git add frontend/src/domain/markerInsertions.ts frontend/src/domain/markerInsertions.test.ts \
        frontend/src/services/documents.ts frontend/src/state/documents.ts \
        frontend/src/components/editor/MarkdownEditor.tsx frontend/browser-tests/marker-promotion.spec.ts
git commit -m "feat(editor): 补 marker 走最小 change（不进撤销、不标脏、光标不跳）"
```

---

### Task 5: 收尾验证与进度记录

**Files:**
- Modify: `docs/implementation/rebuild-progress.md`

- [ ] **Step 1: 后端全量 + 基线对照**

Run: `.venv\Scripts\python.exe -m pytest -q`
Expected: 失败集合与基线一致（Windows symlink 家族 + 在途 WIP）。多出失败时用反向打补丁对照，不许 `git checkout --` / `git reset --hard`。

- [ ] **Step 2: 实 vault 守卫**

Run: `$env:PYTHONPATH='tests'; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_marker_promotion_api.py tests/test_story_rule_positions.py; Remove-Item Env:\PYTHONPATH`
Expected: clean

- [ ] **Step 3: 前端三件套 + 浏览器门**

Run: `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build && npm --prefix frontend run test:browser`
Expected: 全绿

- [ ] **Step 4: 文档锚点**

Run: `.venv\Scripts\python.exe scripts/docs_anchor_check.py docs/implementation/rebuild-progress.md`
Expected: 无 exit 1

- [ ] **Step 5: 记录并提交**

在 `docs/implementation/rebuild-progress.md` 追加一段：marker 形态与落点、回执契约（行为基与从后往前）、前端三个陷阱的处理、CAS 撞车与自检失败的处置、以及本任务的验证命令与结果。

```bash
git add docs/implementation/rebuild-progress.md
git commit -m "docs(story-sync): Plan B 补 marker 与前端最小 diff 落地记录"
```

---

## Self-Review

**Spec coverage**

| spec 节 | 落在哪个任务 |
|---|---|
| §4.3 promotion（谁补、补在哪、幂等/自愈） | Task 1（行号）、Task 2（计划器）、Task 3（落盘 + 自检） |
| §4.4 回执契约（行号而非偏移、行为基、从后往前、只对编辑器写路径成立） | Task 2（计划形状）、Task 3（回执）、Task 4（换算） |
| §4.5 前端最小 diff 与三个陷阱 | Task 4（含浏览器级光标用例） |
| §5 失败矩阵：CAS 撞车 / promotion 异常 / 草稿已往前走 | Task 3（前两者）、Task 4（`canSplice` 守卫） |
| §6 promotion 与前端相关用例 | Task 2/3/4 |
| §7 落地顺序第 2、3 步 | Task 3、Task 4 |

**Placeholder scan**：无 TBD / TODO。Task 1 的三处改动都给了替换后的完整函数体；Task 3 的
"文档正文从哪来"给了明确做法（在同一趟读盘里补 `content` 键）；Task 4 的 jsdom 两条用例给了
断言目标与"与文件里既有测试同形"的搭法指引，浏览器用例给了三条断言。

**Type consistency**：`insertions` 的元素形状 `{line, text}` 在 Task 2（Python 产出）、Task 3
（回执）、Task 4（TS 消费）三处一致；`promotion` 的形状 `{fingerprint, insertions}` 只在 Task 4
出现（它是前端内部的归一化结果，回执本身是 `{content_fingerprint, insertions}`）；store 动作名
`applyServerEdits` / `clearEditorEditRequest` 与 `EditorEditRequest` 字段在 Step 3、Step 4 一致。

**已知的执行期风险**

1. Task 1 是本计划最容易做错的一步：注释语义三条必须逐条复现，尤其"嵌在跨行注释里的 marker 不许被读成条目"。用 Step 1 里那五条测试当门，不要只跑全量套件（全量里未必覆盖老项目那种写法）。
2. Task 3 的落盘是**一次请求里的第二次写**：CAS 的基准必须是本次保存产出的指纹，不能是客户端发来的那个。
3. Task 4 的 effect 顺序是硬要求：promotion 的最小 change 必须在整篇替换那条路径**之前**处理，否则光标会跳到文末。
4. `line` 是**作者发出去的那份正文**的行号；`/api/notes` 那条老路径会过 `on_note_save` 插件改写正文，所以它只回指纹与计数、不做贴入（spec §4.4 已写明）。
