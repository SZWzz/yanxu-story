"""AM19 探针：作者资料文档在**检索/笔记层**到底进不进模型输入。

只读 + 只开临时 vault：不碰 `data/.storyide`，不调用 Provider，不写任何项目数据。
它跑的是真通路：字段服务写值 → 协调写把 `自定义资料.md` 落到 notes 树 → 检索层读入口
`story_rag.lexical_search()` 找只存在于那份文档里的哨兵串。

用法::

    .venv/Scripts/python.exe scripts/p11_author_material_scope_probe.py
    .venv/Scripts/python.exe scripts/p11_author_material_scope_probe.py --require-protected

`--require-protected` 是给**补丁应用之后**当门用的：缺口还开着就 exit 1；不带这个开关时
探针只报告事实、始终 exit 0（缺口是已记录的待裁决项，不该让日常门无故变红）。

判定与名单只有一份：`story_material_scope.model_input_exclusion()`（本专项模块）；
检索层那边接入与否，这个探针用行为而不是源码来回答。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SENTINEL = "天风雷-绝密-AUTHOR-MATERIAL-PROBE"

# 探针会打印中文：自己钉住 stdout（不继承机器 locale）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def run_probe() -> dict[str, object]:
    from backend import story_rag
    from backend.story_material_field_service import MaterialFieldService
    from backend.story_state import StoryStateStore

    root = pathlib.Path(tempfile.mkdtemp(prefix="storyide-am19-probe-"))
    store = StoryStateStore(root / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    notes = root / "notes"
    notes.mkdir(parents=True, exist_ok=True)

    entity = store.create_entity(kind="character", name="顾宁")
    fields = MaterialFieldService(store, notes)
    field = fields.create_field("builtin:character", "灵根", "text")
    before = fields.read_values(entity["id"])
    fields.write_values(entity["id"], {field["id"]: SENTINEL}, before["revision_id"])

    counter: dict[str, int] = {}
    hits = story_rag.lexical_search(str(notes), SENTINEL, limit=5, excluded_counter=counter)
    author_side = fields.read_values(entity["id"])["values"][field["id"]] == SENTINEL

    return {
        "documents_written": sorted(path.name for path in notes.rglob("*.md")),
        "retrieval_hits": [hit["path"] for hit in hits],
        "author_side_readable": author_side,
        "exclusion_counter": dict(counter),
        "verdict": "protected" if not hits else "gap-open",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AM19 author-material retrieval scope probe")
    parser.add_argument(
        "--require-protected",
        action="store_true",
        help="缺口仍开着就 exit 1（给补丁应用之后当门用）",
    )
    args = parser.parse_args()

    result = run_probe()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.require_protected and result["verdict"] != "protected":
        print("FAIL: 作者资料文档仍会被检索层命中（AM19 的检索层补丁还没接上）")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
