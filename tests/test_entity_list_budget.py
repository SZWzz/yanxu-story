"""实体列表只该端列表要的那截摘要（P1-2，2026-11-25）。

审计发现：`GET /api/story/entities` 47 条共 31,258B，其中 `summary` 占 8,685 字。
而列表行把它渲染成**一行 `truncate`**（约 30–40 字可见）：

```tsx
<span className="truncate">
  {typeLabel}
  {entity.summary ? ` · ${entity.summary}` : ''}
</span>
```

最长的一条 `顾宁` 的 summary 是 665 字，列表只显示前几十字 —— 剩下 600 多字白传。

这一文件守的是「列表只端列表要的东西」这一层（与 P1-1 同一类）。
"""

from __future__ import annotations

import json

import pytest

from backend.story_state import StoryStateStore

#: 列表行里 `summary` 的上限。列表只显示一行，200 字足够覆盖任何视口。
LIST_SUMMARY_LIMIT = 200


def _project_with_long_summaries(tmp_path, count: int = 3):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    store.create_project(project_id="alpha", name="列表预算")
    store = StoryStateStore(tmp_path, project_id="alpha")
    for index in range(count):
        store.create_entity(
            kind="character",
            name=f"角色 {index}",
            summary="小传" * 400,  # 800 字
        )
    return store


def test_the_entity_listing_truncates_the_summary(tmp_path):
    """列表行的 summary 必须截断 —— 界面只显示一行。"""

    store = _project_with_long_summaries(tmp_path)
    rows = store.list_entities()

    assert rows, "没有实体行，这条断言是空的"
    for row in rows:
        summary = str(row.get("summary") or "")
        assert len(summary) <= LIST_SUMMARY_LIMIT, (
            f"列表行 summary 有 {len(summary)} 字（上限 {LIST_SUMMARY_LIMIT}）"
        )


def test_the_entity_detail_keeps_the_full_summary(tmp_path):
    """反方向看守：详情必须保留全文 —— 那是作者写的小传。"""

    store = _project_with_long_summaries(tmp_path)
    row = store.list_entities()[0]
    detail = store.get_entity(row["id"])

    assert len(str(detail.get("summary") or "")) == 800, "详情的小传被截断了"


def test_the_listing_keeps_every_field_the_ui_reads(tmp_path):
    """裁 summary 不许顺手裁掉界面真正用的字段。"""

    store = _project_with_long_summaries(tmp_path)
    row = store.list_entities()[0]

    for field in ("id", "kind", "name", "status", "revision_id", "created_at", "updated_at"):
        assert field in row, f"列表行少了界面要的字段：{field}"


def test_a_truncated_summary_is_still_a_prefix(tmp_path):
    """截断必须是**前缀**，不是随便切一段 —— 否则列表显示的话读不通。"""

    store = _project_with_long_summaries(tmp_path)
    row = store.list_entities()[0]
    detail = store.get_entity(row["id"])

    listed = str(row.get("summary") or "")
    full = str(detail.get("summary") or "")
    assert full.startswith(listed), "列表的摘要不是全文的前缀"


def test_list_entities_escapes_sql_like_wildcards(tmp_path):
    """查询里的 %、_ 与 \\ 必须按字面量匹配，不能变成 SQL LIKE 通配符。"""

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="通配符转义")
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_entity(kind="character", name="100%纯度", summary="字面百分号")
    store.create_entity(kind="character", name="1000纯度", summary="不是百分号")
    store.create_entity(kind="character", name="a_b", summary="字面下划线")
    store.create_entity(kind="character", name="axb", summary="不是下划线")
    store.create_entity(kind="character", name=r"c\d", summary="字面反斜杠")

    assert [row["name"] for row in store.list_entities(query="100%")] == ["100%纯度"]
    assert [row["name"] for row in store.list_entities(query="a_b")] == ["a_b"]
    assert [row["name"] for row in store.list_entities(query=r"c\d")] == [r"c\d"]
