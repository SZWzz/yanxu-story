"""交付列表不该把界面不读的东西一起端出来（P1，2026-11-25）。

审计发现：`GET /api/story/deliveries` 每行 **10,511 字节**，其中 `preflight` 占
**8,395 字节（80%）** —— 而列表界面根本不读它。

`artifactOf`（`frontend/src/services/delivery.ts`）只读这些字段：

```
body.id / body.artifact_id / body.project_id / body.format / body.status
body.manifest / body.created_at / body.file_name / body.byte_size / body.has_file
```

`preflight` 只在 `previewDelivery` 里读（那是**预检**接口，不是列表）。
4 行就是 42KB，其中 33KB 是白传的。

这一文件守的是「列表只端列表要的东西」这一层。
"""

from __future__ import annotations

import json

import pytest

from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore


def _project_with_deliveries(tmp_path, count: int = 3):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    store.create_project(project_id="alpha", name="列表预算")
    store = StoryStateStore(tmp_path, project_id="alpha")
    ChapterDocumentAdapter(tmp_path, store).create(
        note_path="01.md", title="第一章", content="# 第一章\n她推门进来。\n", status="completed"
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    for index in range(count):
        narrative.create_delivery(format="markdown", title=f"交付 {index}")
    return narrative


def test_the_listing_does_not_carry_the_preflight_blob(tmp_path):
    """列表行不许带 `preflight` —— 界面不读它，它占 80% 的体积。"""

    narrative = _project_with_deliveries(tmp_path)
    rows = narrative.list_deliveries()

    assert rows, "没有交付行，这条断言是空的"
    for row in rows:
        assert "preflight" not in row, (
            f"列表行仍带 preflight（{len(json.dumps(row.get('preflight'), ensure_ascii=False))} 字节）"
        )


def test_the_listing_keeps_every_field_the_ui_reads(tmp_path):
    """反方向看守：裁掉 preflight 不许顺手裁掉界面真正用的字段。"""

    narrative = _project_with_deliveries(tmp_path)
    row = narrative.list_deliveries()[0]

    for field in (
        "id",
        "project_id",
        "format",
        "status",
        "manifest",
        "created_at",
        "file_name",
        "byte_size",
        "has_file",
        "freshness",
        "artifact_path",
    ):
        assert field in row, f"列表行少了界面要的字段：{field}"


def test_a_listing_row_is_much_smaller_than_a_detail_row(tmp_path):
    """列表行应该明显小于详情行 —— 否则「列表」这个词没有意义。"""

    narrative = _project_with_deliveries(tmp_path)
    row = narrative.list_deliveries()[0]
    detail = narrative.get_delivery(row["id"])

    listed = len(json.dumps(row, ensure_ascii=False))
    full = len(json.dumps(detail, ensure_ascii=False))

    assert listed < full, f"列表行（{listed}B）不比详情行（{full}B）小"
    # 真实 vault 上 preflight 占单行 80%；小项目里它只有 40% 左右。
    # 阈值取「至少小 30%」—— 钉的是「preflight 真的被裁掉了」，不是某个具体比例。
    assert listed < full * 0.7, f"列表行只小了 {100 - round(listed / full * 100)}%，不够"


def test_the_detail_still_carries_the_preflight(tmp_path):
    """详情要保留 preflight —— 那是「这份交付当时为什么能生成」的证据。"""

    narrative = _project_with_deliveries(tmp_path)
    row = narrative.list_deliveries()[0]
    detail = narrative.get_delivery(row["id"])

    assert "preflight" in detail
    assert isinstance(detail["preflight"], dict)
