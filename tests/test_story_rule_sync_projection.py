"""Behaviour lock for ``sync_story_rule_documents`` (step 2b, 2026-10-02).

Step 2b lifts the nested closures of ``sync_story_rule_documents``
(``process_entity`` / ``process_relationship`` / ``process_fact`` /
``can_reconcile`` / ``remove_stale_record`` and the four ``mark_*`` helpers) to
module-level functions. That is a *refactor*, not a pure move, so D3 (AST
equality) cannot be its gate; this projection lock is. ``GOLDEN`` was captured
from the pre-refactor implementation (``SYNC_LOCK_CAPTURE=1`` prints it) and must
stay identical afterwards.

Three passes over hand-authored rule documents (the author-facing shape, labels
taken from what the writer itself emits):

1. create: two entities, one relationship, one fact, one thread — plus one
   relationship whose ``关系：`` label is not registered, which must be skipped
   with an error rather than silently dropped.
2. re-sync over the now-marked documents: no new rows, no deletes.
3. author deletes the ``对手`` block: the reverse sync must delete that row.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from backend.story_state import StoryStateStore

ID_RE = re.compile(r"\b(?:rel|fact|thread|ent(?:ity)?)_[0-9a-f]{8,}\b")

ENTITY_DOC = """# 人物与设定

## 人物

### Luna
- 类型：人物
- 简介：灯塔守望者
- 状态：有效

### Mira
- 类型：人物
- 简介：雾港调查员
- 状态：有效
"""

RELATION_DOC = """# 关系与事实

## 关系

### Luna与Mira：对手
- 主体：Luna
- 关系：对手
- 对象：Mira
- 状态：有效

### Luna与Mira：守护着
- 主体：Luna
- 关系：守护着
- 对象：Mira
- 状态：有效

## 事实

### Luna守护灯塔
- 主体：Luna
- 谓词：守护
- 对象：灯塔
- 状态：有效
"""

THREAD_DOC = """# 故事线

## 故事线

### 灯塔的秘密
- 状态：进行中
- 人物：Luna
"""


def _mask(value: Any) -> Any:
    if isinstance(value, str):
        return ID_RE.sub("<id>", value)
    if isinstance(value, dict):
        return {k: _mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return value


def _projection(result: dict[str, Any]) -> dict[str, Any]:
    return _mask(
        {
            "status": result["status"],
            "format_version": result["format_version"],
            "created": result["created"],
            "updated": result["updated"],
            "deleted": result["deleted"],
            "skipped": result["skipped"],
            "warnings": result["warnings"],
            "errors": sorted(result["errors"]),
            "documents": {m: dict(d) for m, d in sorted(result["documents"].items())},
        }
    )


def _run(tmp_path: Path) -> dict[str, Any]:
    from backend.story_knowledge import sync_story_rule_documents

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "人物.md").write_text(ENTITY_DOC, encoding="utf-8")
    (notes / "关系.md").write_text(RELATION_DOC, encoding="utf-8")
    (notes / "故事线.md").write_text(THREAD_DOC, encoding="utf-8")

    first = _projection(sync_story_rule_documents(notes, store))
    second = _projection(sync_story_rule_documents(notes, store))

    # The author deletes the whole 对手 block; the row must follow.
    relation_doc = (notes / "关系.md").read_text(encoding="utf-8")
    start = relation_doc.index("### Luna与Mira：对手")
    end = relation_doc.index("### Luna与Mira：守护着")
    (notes / "关系.md").write_text(relation_doc[:start] + relation_doc[end:], encoding="utf-8")
    third = _projection(sync_story_rule_documents(notes, store))

    # Same, but with the document left in a reconcilable state: both relationship
    # blocks go away, so the reverse sync really has to delete the row.
    store2 = StoryStateStore(tmp_path / "vault2", project_id="beta")
    notes2 = tmp_path / "notes2"
    notes2.mkdir(parents=True, exist_ok=True)
    (notes2 / "人物.md").write_text(ENTITY_DOC, encoding="utf-8")
    (notes2 / "关系.md").write_text(RELATION_DOC, encoding="utf-8")
    (notes2 / "故事线.md").write_text(THREAD_DOC, encoding="utf-8")
    sync_story_rule_documents(notes2, store2)
    clean = (notes2 / "关系.md").read_text(encoding="utf-8").split("## 事实")[0] + "## 事实\n"
    (notes2 / "关系.md").write_text(clean, encoding="utf-8")
    fourth = _projection(sync_story_rule_documents(notes2, store2))

    return {"first": first, "second": second, "third": third, "fourth": fourth}


def test_sync_projection_matches_the_pre_refactor_baseline(tmp_path) -> None:
    observed = _run(tmp_path)
    if os.environ.get("SYNC_LOCK_CAPTURE"):
        print(json.dumps(observed, ensure_ascii=True, indent=1, sort_keys=True))
        return
    assert observed == GOLDEN, json.dumps(
        {"observed": observed, "golden": GOLDEN}, ensure_ascii=True, indent=1, sort_keys=True
    )


GOLDEN: dict[str, Any] = json.loads("{\"first\": {\"created\": {\"entities\": 2, \"facts\": 1, \"relationships\": 1, \"threads\": 1}, \"deleted\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"documents\": {\"entities\": {\"applied\": 2, \"created\": 2, \"deleted\": 0, \"entry_count\": 2, \"path\": \"\u4eba\u7269.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"relations\": {\"applied\": 2, \"created\": 2, \"deleted\": 0, \"entry_count\": 3, \"path\": \"\u5173\u7cfb.md\", \"skipped\": 1, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"threads\": {\"applied\": 1, \"created\": 1, \"deleted\": 0, \"entry_count\": 1, \"path\": \"\u6545\u4e8b\u7ebf.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"world\": {\"applied\": 0, \"created\": 0, \"deleted\": 0, \"entry_count\": 0, \"path\": \"\u4e16\u754c.md\", \"skipped\": 0, \"status\": \"missing\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}}, \"errors\": [\"relations: Luna\u4e0eMira\uff1a\u5b88\u62a4\u7740: unsupported relation type: \u5b88\u62a4\u7740\"], \"format_version\": 1, \"skipped\": {\"entities\": 0, \"facts\": 0, \"relationships\": 1, \"threads\": 0}, \"status\": \"partial\", \"updated\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"warnings\": []}, \"fourth\": {\"created\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"deleted\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"documents\": {\"entities\": {\"applied\": 2, \"created\": 0, \"deleted\": 0, \"entry_count\": 2, \"path\": \"\u4eba\u7269.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"relations\": {\"applied\": 1, \"created\": 0, \"deleted\": 0, \"entry_count\": 2, \"path\": \"\u5173\u7cfb.md\", \"skipped\": 1, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"threads\": {\"applied\": 1, \"created\": 0, \"deleted\": 0, \"entry_count\": 1, \"path\": \"\u6545\u4e8b\u7ebf.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"world\": {\"applied\": 0, \"created\": 0, \"deleted\": 0, \"entry_count\": 0, \"path\": \"\u4e16\u754c.md\", \"skipped\": 0, \"status\": \"missing\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}}, \"errors\": [\"relations: Luna\u4e0eMira\uff1a\u5b88\u62a4\u7740: unsupported relation type: \u5b88\u62a4\u7740\"], \"format_version\": 1, \"skipped\": {\"entities\": 0, \"facts\": 0, \"relationships\": 1, \"threads\": 0}, \"status\": \"partial\", \"updated\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"warnings\": []}, \"second\": {\"created\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"deleted\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"documents\": {\"entities\": {\"applied\": 2, \"created\": 0, \"deleted\": 0, \"entry_count\": 2, \"path\": \"\u4eba\u7269.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"relations\": {\"applied\": 2, \"created\": 0, \"deleted\": 0, \"entry_count\": 3, \"path\": \"\u5173\u7cfb.md\", \"skipped\": 1, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"threads\": {\"applied\": 1, \"created\": 0, \"deleted\": 0, \"entry_count\": 1, \"path\": \"\u6545\u4e8b\u7ebf.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"world\": {\"applied\": 0, \"created\": 0, \"deleted\": 0, \"entry_count\": 0, \"path\": \"\u4e16\u754c.md\", \"skipped\": 0, \"status\": \"missing\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}}, \"errors\": [\"relations: Luna\u4e0eMira\uff1a\u5b88\u62a4\u7740: unsupported relation type: \u5b88\u62a4\u7740\"], \"format_version\": 1, \"skipped\": {\"entities\": 0, \"facts\": 0, \"relationships\": 1, \"threads\": 0}, \"status\": \"partial\", \"updated\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"warnings\": []}, \"third\": {\"created\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"deleted\": {\"entities\": 0, \"facts\": 0, \"relationships\": 0, \"threads\": 0}, \"documents\": {\"entities\": {\"applied\": 2, \"created\": 0, \"deleted\": 0, \"entry_count\": 2, \"path\": \"\u4eba\u7269.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"relations\": {\"applied\": 1, \"created\": 0, \"deleted\": 0, \"entry_count\": 2, \"path\": \"\u5173\u7cfb.md\", \"skipped\": 1, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 1, \"valid\": true}, \"threads\": {\"applied\": 1, \"created\": 0, \"deleted\": 0, \"entry_count\": 1, \"path\": \"\u6545\u4e8b\u7ebf.md\", \"skipped\": 0, \"status\": \"ready\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}, \"world\": {\"applied\": 0, \"created\": 0, \"deleted\": 0, \"entry_count\": 0, \"path\": \"\u4e16\u754c.md\", \"skipped\": 0, \"status\": \"missing\", \"tombstoned\": 0, \"updated\": 0, \"valid\": true}}, \"errors\": [\"relations: Luna\u4e0eMira\uff1a\u5b88\u62a4\u7740: unsupported relation type: \u5b88\u62a4\u7740\"], \"format_version\": 1, \"skipped\": {\"entities\": 0, \"facts\": 0, \"relationships\": 1, \"threads\": 0}, \"status\": \"partial\", \"updated\": {\"entities\": 0, \"facts\": 1, \"relationships\": 0, \"threads\": 0}, \"warnings\": []}}")

_MISSING_WORLD_PROFILE = {
    "path": "世界资料.md",
    "status": "missing",
    "valid": True,
    "entry_count": 0,
    "applied": 0,
    "created": 0,
    "updated": 0,
    "deleted": 0,
    "tombstoned": 0,
    "skipped": 0,
}
for _golden_run in GOLDEN.values():
    _golden_run["documents"]["world_profiles"] = dict(_MISSING_WORLD_PROFILE)
