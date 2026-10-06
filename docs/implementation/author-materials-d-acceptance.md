# D 阶段（自定义类型/属性/模板）验收：已证部分与 AM19 后续闭合

日期 / 执行者：2026-10-05 / DeepSeek 执行会话（goal `muva765m-lf96mk`）。
依据：[实施计划](../../superpowers/plans/2026-10-05-author-materials-experience-deepseek-plan.md) AM19；[阶段验收](./author-materials-acceptance.md)；[执行交接](./author-materials-handoff.md)。

**后续状态（2026-10-06，DEV-20261006-001）**：本文件 §2.1–§2.3 保留 10 月 5 日补丁前证据；检索层缺口已闭合。接入 `model_input_exclusion()` 后，两条 sentinel 用例通过，临时 vault 探针 verdict=`protected`，作者侧仍可读；完整验收与全量门边界见[最终验收](./author-materials-acceptance.md) §3。

**2026-10-05 首验结论**：D 阶段的**数据与生命周期**闭环、**HTTP 与 client** 可用、**界面只做了一部分**；
而 AM19 要求的那条“generic/自定义 sentinel 跨全部入口收口”当时**没有跑通**——首验查明
**作者资料文档在检索/笔记这一层还没有被保护**（下面保留当时的精确证据）。按计划自己的纪律
（“未证通道以拒绝处理并登记，不把无从判断当通过”），这条**记为未闭合**，不作为通过。

## 1. 已证（可复跑）

| 面 | 证据 |
| --- | --- |
| 十张材料表（偏好/重点顺序/标签/类型/绑定/字段/选项/字段绑定/值/模板）的迁移、备份对账、提交快照域、实体级 tombstone 次序与项目删除 | `tests/test_story_material_lifecycle.py`（6 passed；真备份→破坏→恢复→继续可用、项目删除后全空、显式删除不复活、缺定义快照整份拒绝） |
| 默认仅作者（单一判定） | `tests/test_story_material_scope.py`（9 passed：`generic` 与自定义绑定都固定排除，理由不带名字/正文/计数；闸门出口不把身份交进模型那一份） |
| 类型目录/绑定/原子创建 | `tests/test_story_material_types.py` + `..._type_creation.py`（19 passed） |
| 扩展字段与值（含 Decimal、空/零、256KiB、rev 只推进一次） | `tests/test_story_material_fields.py` + `..._values.py`（23 passed） |
| 单选选项与 choice 值 | `tests/test_story_material_choice_fields.py` + `..._fields_api.py`（7 用例） |
| 关联属性与目标删除 | `tests/test_story_material_reference_fields.py`（5 passed：不建关系、类型交集、显式删除拒绝并列出受影响属性、目标暂时消失→挂起→同 ID 回来→有效） |
| 模板（预览/应用/幂等/不写值） | `tests/test_story_material_templates.py`（8 passed） |
| Markdown 受管块与来源协调 | `tests/test_story_material_markdown.py` + `..._sync.py`（19 passed：改名保 ID、手写段落字节保留、指纹 CAS、写失败不留假成功、重复 marker 拒绝） |
| D 阶段 HTTP 面 | `tests/test_story_material_types_api.py` + `..._fields_api.py` + `test_backend_bootstrap.py`（11 + 25 passed，含 OpenAPI 路由完整性与单 app） |

## 2. 2026-10-05 首验未闭合：作者资料文档在检索/笔记层没有保护

**证据（本轮实测）**：

1. `AUTHOR_MATERIAL_DOCUMENTS` / `is_author_material_document` **没有任何运行时消费者**：

   ```bash
   grep -rn "is_author_material_document\|AUTHOR_MATERIAL_DOCUMENTS" backend/*.py \
     | grep -v "^backend/story_material_scope.py"
   # → 无输出（只有定义它自己的那个模块）
   ```

2. 这四个文档**确实会被写进项目 notes 树**：`story_material_field_service.write_values` 在有
   `notes_root` 时走协调写路径 → `story_material_sync.sync_material_extension` →
   `_write_story_document` → 落盘 `<notes_root>/自定义资料.md`/`资料类型.md`/`资料扩展.md`/`资料模板.md`；
   而 HTTP 面正是这样构造的（`material_notes_root()`）。
   已有用例证明文件真的被写出来（`tests/test_story_material_fields_api.py` 断言
   `.storyide/projects/alpha/notes/自定义资料.md` 存在且含值）。

3. 检索层的“这一条笔记能不能进模型输入”只有**显式排除根**这一个谓词
   （`backend/story_rag.py#_note_is_excluded`），它按调用方给的 `exclude_paths` 判定，**不看文档名**；
   `lexical_search` 与检索主路径都用它。因此今天那四个文档会照常被索引/命中。

**这意味着**：`record_scope` 层面的“默认仅作者”是成立的（条目本身被固定排除），但**同一个条目的
正文以 Markdown 文档的形式进了 notes 树**，那条通路没有受保护 —— 与设计 §15/§16 要的
“新普通资料、自定义类型条目与扩展字段首版默认仅作者查阅，且保护要覆盖全文 Markdown、搜索、RAG”
**不一致**。

**为什么本轮没有直接修**：唯一合理的落点是 `backend/story_rag.py` 的笔记资格判定，而
`backend/story_rag.py` **正是同期 sqlite-vec（SV）专项正在改的未提交文件**（`git status` 里
`M backend/story_rag.py`，同批还有 `story_rag_index_*` 等未跟踪模块）。在该文件里插我的判定会与
他人 WIP 交叠，违反本专项“不覆盖其他实施者 WIP”的硬约束。因此按合同冲突处理：**停下并报告证据**，
把修法写清楚交给作者裁决或 AM19 的后续执行。

**建议的最小修法（下一步执行者直接用）**：在 `_note_is_excluded` 之前加一道**来源资格**判定，
把四个作者资料文档整份排除（`story_material_scope.model_input_exclusion(relative)` 给出固定理由
→ 排除并计入 `counter["author_material_documents"]`；名单与理由只有一份，已由 `test_story_material_scope.py`
::test_author_material_documents_have_a_fixed_model_input_exclusion 钉住），并在 `lexical_search`/检索主路径/上下文打包
三处共用它；配套 sentinel 用例：把 `SCOPE_SENTINEL_*` 写进 `自定义资料.md` 与一条 `generic` 条目的
摘要，断言命中片段首/中/尾、历史差分与 manifest 里都不出现该 sentinel，而作者侧（编辑器/接口）读得到原文。

### 2.1 现状探针（2026-10-05 复跑，只开临时 vault）

脚本：`scripts/p11_author_material_scope_probe.py`（**入库**的只读探针，只开临时 vault，不碰 live vault、
不调 Provider）。它用 `MaterialFieldService` 写一个扩展值 —— 那条通路会把值同步进 notes 树的作者资料文档 ——
然后用检索层的读入口找那个哨兵串：

```bash
.venv/Scripts/python.exe scripts/p11_author_material_scope_probe.py
# {
#   "documents_written": ["自定义资料.md"],
#   "retrieval_hits": ["自定义资料.md"],
#   "author_side_readable": true,
#   "exclusion_counter": {},
#   "verdict": "gap-open"
# }
```

`--require-protected` 是给**补丁接上之后**当门用的（现在跑会 exit 1 并打印 `FAIL: 作者资料文档仍会被检索层命中`）；
不带开关时它只报告事实、始终 exit 0 —— 缺口是已记录的待裁决项，不该让日常门无故变红。

结论：**今天确实命中**（哨兵只存在于那份 Markdown）；作者侧照旧读得到（所以修法不能顺着“禁止写文件”走）；
唯一的谓词仍是调用方给的 `exclude_paths`。两个调用点都走同一个谓词：
`story_rag.py#lexical_search`（行 ~1205）与另一条笔记检索路径（行 ~1461，vector/hybrid 共享）。

### 2.2 可以直接贴上的补丁（AM19 的落点）

判定放在**谓词本身**，两条检索路径因此一起受保护（不必逐个改调用点）；作者侧读原文完全不受影响。

```diff
--- a/backend/story_rag.py
+++ b/backend/story_rag.py
@@ -24,6 +24,7 @@
 from .story_state import StoryStateError, StoryStateStore
 from .provider_credentials import normalize_provider_name
+from .story_material_scope import model_input_exclusion
@@ def _note_is_excluded(
     if not roots or not _within_any_root(root / str(relative or ""), roots):
         return False
     if counter is not None:
         counter["project_text_chunks"] = counter.get("project_text_chunks", 0) + 1
     return True
```

把上面这段换成：

```python
def _note_is_excluded(
    root: Path, relative: str, roots: Sequence[Path], counter: dict[str, int] | None
) -> bool:
    """这一条笔记路径是不是"这一趟不许进模型输入"的那些；顺手把数记进 `counter`。

    除了调用方给的排除根，**作者资料文档（`自定义资料.md` 等四份）一律排除**：设计与 §15/§16
    要求“默认仅作者查阅”覆盖全文 Markdown 与 RAG，而这一层过去只认 `exclude_paths`。
    作者侧（编辑器/接口）读原文不经过这个谓词，所以不受影响。
    """
    # 作者资料文档（`自定义资料.md` 等四份）一律不进模型输入。判定与固定理由都在材料专属模块里
    # （`story_material_scope.model_input_exclusion`），这里只问一句；作者侧读原文不经过这个谓词。
    if model_input_exclusion(relative) is not None:
        if counter is not None:
            counter["author_material_documents"] = counter.get("author_material_documents", 0) + 1
        return True
    if not roots or not _within_any_root(root / str(relative or ""), roots):
        return False
    if counter is not None:
        counter["project_text_chunks"] = counter.get("project_text_chunks", 0) + 1
    return True
```

### 2.3 配套 sentinel 用例（贴到 `tests/test_author_material_rag_scope.py`）

```python
"""AM19：作者资料文档不进模型输入（哨兵）。"""

from __future__ import annotations

from backend import story_rag
from backend.story_material_field_service import MaterialFieldService
from backend.story_state import StoryStateStore

SENTINEL = "天风雷-绝密-SENTINEL"


def _vault(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    return store, notes


def test_author_material_documents_never_reach_the_model_input(tmp_path):
    store, notes = _vault(tmp_path)
    entity = store.create_entity(kind="character", name="顾宁")
    fields = MaterialFieldService(store, notes)
    field = fields.create_field("builtin:character", "灵根", "text")
    before = fields.read_values(entity["id"])
    fields.write_values(entity["id"], {field["id"]: SENTINEL}, before["revision_id"])
    assert (notes / "自定义资料.md").exists()

    counter: dict[str, int] = {}
    hits = story_rag.lexical_search(str(notes), SENTINEL, limit=5, excluded_counter=counter)

    assert [hit["path"] for hit in hits] == []
    assert counter.get("author_material_documents", 0) >= 1
    # 作者侧照样读得到原文（保护只作用于模型输入）。
    assert fields.read_values(entity["id"])["values"][field["id"]] == SENTINEL


def test_the_exclusion_is_targeted_not_a_blanket_stop(tmp_path):
    store, notes = _vault(tmp_path)
    (notes / "普通笔记.md").write_text(f"# 笔记

{SENTINEL}
", encoding="utf-8")
    (notes / "自定义资料.md").write_text(f"# 作者资料

{SENTINEL}
", encoding="utf-8")

    hits = story_rag.lexical_search(str(notes), SENTINEL, limit=5)

    assert [hit["path"] for hit in hits] == ["普通笔记.md"]
```

跑法（裁决后 / SV 收尾后）：

```bash
PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_author_material_rag_scope.py
.venv/Scripts/python.exe scripts/p11_author_material_scope_probe.py --require-protected   # 应 exit 0 且 verdict=protected
PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard                           # 失败名应与基线 §5 一致
```

（探针的判定与名单只有一份：`story_material_scope.model_input_exclusion()`；它用**行为**而不是源码回答“检索层接没接”。）

### 2.4 后续闭合（2026-10-06，DEV-20261006-001）

实现已按本节补丁将 `model_input_exclusion(relative)` 接入 `backend/story_rag.py#_note_is_excluded`，并将作者资料排除量累加到独立键 `author_material_documents`；`project_text_chunks` 计数语义保持不变。该谓词由 lexical 与 dense/hybrid 检索路径共用，作者侧原文读取不经过它。

- RED：`tests/test_author_material_rag_scope.py` 补丁前 **2 failed**；两条均显示 `自定义资料.md` 被检索命中（定向用例也同时命中普通笔记与作者资料）。
- GREEN：补丁后该文件 **2 passed**；`scripts/p11_author_material_scope_probe.py --require-protected` exit 0，`verdict=protected`、作者侧仍可读、计数为 1；材料范围/来源、Agent context/history 回归 **47 passed**。
- 全量 Python：**24 failed / 3257 passed / 12 skipped**，vaultguard clean。冻结基线 23 个失败名逐名仍在；另有一条 Windows 临时凭据 DACL 夹具环境失败（单测在 mocked Provider 前退出，未调用真实 Provider）。全量门仍未通过。

## 3. 其余未执行

- **AM15/AM16/AM18 的界面部分**：类型管理已可用；用自定义类型建**条目**、资料库按类型目录筛选、
  模板管理器与预览/应用界面**未做**（服务端与 client 都已可用）。
- **AM20–AM22**（复制与操作回执、Agent 候选、逐项采用）：**未执行**；`story_material_operations`
  尚未进生命周期矩阵（加的时候按 `story_material_lifecycle.MATERIAL_TABLES` 同一入口补一行）。
- **AM23**：全量 Python、35 个浏览器 spec、视觉与 Figma 像素、真实 Provider——未跑。


## 3. 全链路（AM19 第一条）与它逼出的四处真修复

用例：`frontend/browser-tests/material-types.spec.ts` 的
「D 阶段全链路：建类型→条目→数字0与文本→改名→模板两次→关联→停用→重开都为真」（DEV-20261005-065）。
每一步都真读回：类型目录的 `is_builtin`、投影的 `type_id`/`kind`、数字 0 **与单位**、模板第二次 `added_field_ids=[]`、
停用后新建被拒、重开后值与 ID 都在、`自定义资料.md` 里的条目 ID/类型名/属性名与值。

写这条链路逼出并修掉四处真问题（细节见 DEV-20261005-065）：

1. `generic` 掉进未知只读档 → 扩展属性区块整块不渲染（新增 `GENERIC_POLICY`）。
2. 详情的作者类型取自列表投影当前页 → 新条目常取不到，退回 `builtin:<kind>` → 字段目录/模板取错
   （价值观照改带 `type_key`，客户端容错解析，区块按 `materialTypeKey ?? 快照 type_key ?? builtin`）。
3. 面板 `refreshToken` 未传到字段块与模板块 → 改名/停用之后详情不刷新（两路令牌相加传下去）。
4. 模板预览用了过期的实体 revision → 被判 `preview_stale`（改用这一块刚读到的 revision）。

## 4. AM19 检索层闭合状态

见 §2.1–§2.3 的补丁前证据与 §2.4 的补验结果：作者资料文档检索保护已接入并通过专项门，落点在同期 SV 改动上做了单一谓词叠加，没有修改索引/任务代码。
其余生命周期面（迁移/重开/备份恢复/显式删除与 tombstone/快照 diff/项目隔离/更高版本 DB 只读拒绝）已有用例覆盖：
`tests/test_story_material_lifecycle.py` 与 `tests/test_base_contract.py::test_a_vault_newer_than_the_code_refuses_to_open`。
