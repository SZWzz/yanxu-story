# 后端巨石拆分计划与差分方案

起草：2026-10-02。盘点依据：[后端巨石职责盘点](../../implementation/backend-monolith-inventory.md)（DEV-20261002-012）。本文件定义“怎么改”和“凭什么说等价”；实施记录进开发档案。

**实施状态**：第 1 步（`utils.py`）已实施并通过 D1–D6（DEV-20261002-013）；第 2 步（`story_knowledge.py`，2a 拆 4 模块 + 2b 提升 11 个闭包）已实施（DEV-20261002-014）；第 3 步（`ai.py`，拆 5 个无环模块）已实施（DEV-20261002-015）；第 4 步（`agent_store.py` schema/迁移外提）已实施（DEV-20261002-016）；第 5 步（`agent_service.py` `_run_turn` 阶段化，行为重构 + 行为快照锁）已实施（DEV-20261002-017）；第 6 步（6a/6b/6c）：6a 图投影（读侧）外提已实施（DEV-20261002-018），6b-0 共享词汇/纯助手基座已实施（DEV-20261002-019），6b 逐域 repository 化（18 个域模块）已实施（DEV-20261002-020/021），6c commit/restore `snapshot/restore_rows` 协议已实施（DEV-20261002-021）；**第 6 步三段全部完成**。

## 1. 范围与顺序

| 步 | 目标 | 可拆 | 不可拆（保留在原 owner） |
| --- | --- | --- | --- |
| **1（本次实施）** | `backend/utils.py`（1224L）拆成 7 个单职责平铺模块，`utils.py` 变 facade | 分页、vault 路径/媒体类型、扫描缓存、笔记 CRUD/搜索/反链、文件夹 CRUD、标签、模板 | `save_uploaded_image`（已是指向 `attachment_service` 的 facade）；`utils.note_index` / `utils.Path` 两个意外再导出（`document_service` 在用） |
| **2（已实施，DEV-20261002-014）** | `backend/story_knowledge.py`（4027L）拆 rules / record-docs / graph / tags，并把 `sync_story_rule_documents` 的 11 个内嵌闭包提为顶层 | 上述四块 + reconciliation 引擎 | 与 `StoryStateStore` 的写入路径、markdown 块格式；规则层不得 import 记录层 |
| **3（已实施，DEV-20261002-015）** | `backend/ai.py` 拆 5 个无环模块（provider_contracts / model_catalog / model_output / provider_openai / model_settings） | 上述五块 | `provider_credentials.py` 的凭证存储所有权；设置层与 registry 的双向依赖使二者必须同模块 |
| **4（已实施，DEV-20261002-016）** | `backend/agent_store.py` 外提 schema/迁移到 `agent_store_schema.py`（1091L）+ 共用助手 `agent_store_util.py` | DDL/迁移 | `_connect`、`_lock`、`_preflight_task_schema` 门面与调用时机（store 保留同名门面） |
| **5（已实施，DEV-20261002-017）** | `backend/agent_service.py`（3869L）`_run_turn`（870L→207L）阶段化：准入 / 上下文装配 / provider 流 / 工具事件 / 持久化 / 终态，另有模块级 `_StreamPhaseState` | 阶段边界 | **属行为重构**，不与搬文件混做；用行为快照锁（事件序列 + 终态）代替 D3 |
| 6（已实施，DEV-20261002-018/020/021） | `backend/story_state.py`（7887L→3035L）：图投影（读侧，6a）→ 逐域 repository（写侧，6b，18 个模块）→ commit/restore `snapshot/restore_rows` 协议（6c，`story_commit_protocol`） | 见盘点 §3.1 | 连接/事务/`_initialize`/58 张表的 DDL owner 未拆 |

步 2–6 的详细切法以盘点 §3 为准；本文件第 3–7 节把步 1 写到可实施的粒度，并给出后续每步复用的差分门。

## 2. 差分方案：什么叫“等价”

本计划的默认目标是**行为零变化的重排**。任何不属于“重排”的变化必须单独登记、单独写 RED、单独验收。

### 2.1 六道差分门

| 门 | 差分内容 | 判据 | 形态 |
| --- | --- | --- | --- |
| **D1 公共面冻结** | `backend.utils` 的顶层名集合（含私有名与意外再导出） | 与搬移前 AST 顶层名集合逐名相等；少一个即红 | 永久测试（golden 名单写进测试常量） |
| **D2 身份等价** | facade 的每个名字必须是新 owner 的**同一个对象** | `utils.X is owner.X`（函数/类/常量）；不是包装、不是复制 | 永久测试 |
| **D3 搬移不改写** | 每个搬走的定义，归一化 AST 与基线 `git show <base>:backend/utils.py` 中同名定义相等 | `ast.dump` 逐名相等，缺一即红（行尾按 LF 归一，见 §2.3） | 一次性证据命令 |
| **D4 无回指** | 新 owner 模块不得 `import backend.utils`；`note_index` 的反向 lazy import 改指 owner | AST 扫描：新模块的 import 集合里没有 `utils` | 永久测试 |
| **D5 调用点零改动** | 21 个 importer、28 个被导入名、10 个属性名使用点不改一行 | `git diff --stat` 对这些文件为空 + 聚焦回归通过 | 一次性证据 |
| **D6 打包/锚点/变异** | 平铺模块不新增子包 → `pyproject.packages` 不动；变异锚点不涉及 `utils.py`（实测 0 条）；文档锚点重跑 | `docs_anchor_check.py` 无新增坏引用；`p10_install_start_proof` 模块数自动跟随 | 每次实施 |

### 2.2 明确**不算**等价、需要单独登记的变化

- 模块归属（`__module__`）变化 → 影响 `repr`、`inspect.getsource`、pickle 路径。
- `note_index ↔ utils` 的现循环被替换为 `note_index → note_tags`（这是修环，不是等价；但只在 lazy import 一处，行为不变）。
- `logging` logger 名保持 `uvicorn.error`（不随之改，避免改变日志面）。
- `__all__` 从“未定义”变为显式列表 → 若将来有 `from backend.utils import *` 会受影响；仓库内实测无 star import。

### 2.3 行尾与基线

工作树是 CRLF（`core.autocrlf=true`），`git show` 出来是 LF。因此 D3 的比较必须**先把两边按 LF 归一**，再 `ast.parse`。校验：`backend/utils.py` 的行尾归一化 sha256 必须等于 `git show HEAD:backend/utils.py` 的 sha256（起草时实测 `a5358affd2a4…`，一致）。

## 3. 第 1 步：`utils.py` 的目标布局

> **起草后的差分发现（实施前修正）**：原拟 7 个模块（`note_tags` 独立）**不是无环的**。差分分析给出两条边：`get_all_tags`/`get_notes_by_tag` 需要 `ensure_index_built`（必须与 `scan_notes_fast_walk` 同模），而 `get_tags_and_links_cached` 需要 `parse_tags`。若 `note_tags` 独占 `parse_tags`，则 `vault_scan → note_tags → vault_scan` 成环；插函数级 lazy import 会改动函数体，与 D3“搬移不改写”冲突。故把 `parse_tags`/`get_all_tags`/`get_notes_by_tag` 并入扫描层（它们本来就是“扫描产出的标签提取与索引聚合”），最终 **6 个模块**。这是布局修正，不是行为变化。

| 新模块 | 内容（原行号） | 行数 | 依赖（全为单向） |
| --- | --- | --- | --- |
| `backend/pagination.py` | `T`、`PaginationResult`(L34)、`paginate`(L64) | 99 | 无 |
| `backend/vault_paths.py` | `validate_path_security`(L226)、`resolve_vault_folder`(L245)、`collect_folder_files`(L267)、`ensure_directories`(L309)、`sanitize_filename`(L720)、`get_attachment_dir`(L756)、`MEDIA_EXTENSIONS`(L799)、`ALL_MEDIA_EXTENSIONS`(L807)、`get_media_type`(L810) | 189 | 无 |
| `backend/vault_scan.py` | `_tag_cache`/`_links_cache`/`_SCAN_WALK_CACHE*`、`_scan_cache_get/set/invalidate`(L150–171)、`_drop_path_caches`(L535)、`_drop_prefix_caches`(L542)、`get_tags_and_links_cached`(L182)、`parse_tags`(L827)、`get_all_tags`(L924)、`get_notes_by_tag`(L930)、`scan_notes_fast_walk`(L330)、`ensure_index_built`(L174) | 387 | `note_index`、`vault_paths` |
| `backend/vault_notes.py` | `EMBEDDED_MARKER_RE`(L556)、`get_note_content`(L561)、`save_note`(L576)、`delete_note`(L609)、`move_note`(L450)、`create_note_metadata`(L695)、`search_notes`(L624)、`get_backlinks`(L1189)、`_extract_backlink_references`(L1104) | 338 | `note_index`、`vault_paths`、`vault_scan` |
| `backend/vault_folders.py` | `create_folder`(L320)、`move_folder`(L477)、`rename_folder`(L504)、`delete_folder`(L509) | 82 | `note_index`、`vault_paths`、`vault_scan` |
| `backend/note_templates.py` | `_STRFTIME_PLACEHOLDER_RE`(L1031)、`get_templates`(L955)、`get_template_content`(L998)、`apply_template_placeholders`(L1034) | 162 | `vault_paths` |
| `backend/utils.py` | facade：D1 名单全量再导出 + `save_uploaded_image` 转发 | 154 | 上述 6 个 |

（行数为实施后的实际文件行数，含模块 docstring 与 import 头；实施记录见 DEV-20261002-013。）

**为什么是平铺模块**：新增子包要在 `pyproject.toml` 的 `packages` 里逐个登记，否则安装门的 117/117 会缺模块；平铺模块落在已登记的 `backend` 包里，打包成本为零。

**facade 规则**：所有名字按对象身份再导出；`Path`、`note_index`、`logger` 以及 stdlib 再导出（`json`/`os`/`re`/`shutil`/`threading`/`time`/`traceback`/`urllib.parse`/`ThreadPoolExecutor`/`dataclass`/`datetime`/`timezone`/typing 名/`NoteRecord`/`extract_links_from_content`）都保留，因为 D1 要求“搬移前有什么，之后还得有什么”。

**修环**：`note_index.py` 第 1044 行的 `from .utils import parse_tags` 改为 `from .vault_scan import parse_tags`。这是函数体内的 lazy import（`_parse_tags_for_record`），因此 `note_index → vault_scan → note_index` 不是导入期环；`vault_scan` 可以放心在模块顶层 import `note_index`。分层（全部单向）：`pagination`/`vault_paths`（叶子）→ `vault_scan` → `vault_notes`/`vault_folders`/`note_templates`。

## 4. 增量切法与每步验证

| 增量 | 内容 | RED（先红） | GREEN |
| --- | --- | --- | --- |
| I1 | `pagination.py`、`vault_paths.py`、`note_templates.py`（叶子）**已实施** | `tests/test_utils_split_contract.py::test_owner_module_is_importable` 找不到模块 → 红（实测 60 failed / 1 passed） | 模块存在且 D2 身份等价 |
| I2 | `vault_scan.py` → `vault_notes.py`、`vault_folders.py`**已实施** | 同上（逐模块参数化） | 同上 |
| I3 | `utils.py` 变 facade、`note_index` 改指、D1/D4 守卫**已实施** | `test_facade_still_exposes_every_pre_split_binding`、`test_owner_modules_do_not_import_the_facade_back` 先红 | D1–D5 全绿（59 passed） |

每步之后跑聚焦回归（见 §5）并记录；I3 之后跑 D3 证据命令。

## 5. 验证命令

```sh
# 新增守卫（本计划的 D1/D2/D4）
.venv/Scripts/python.exe -m pytest -q tests/test_utils_split_contract.py

# 直接使用 utils 面的套件（含 note CRUD / 模板 / 搜索 / 附件）
.venv/Scripts/python.exe -m pytest -q tests/test_http_workspace_router.py tests/test_http_discovery_router.py \
  tests/test_document_workspace.py tests/test_attachment_service.py tests/test_story_surfaces.py \
  tests/test_story_knowledge.py tests/test_tool_scope_inventory.py tests/test_release_paths.py

# D3 证据（一次性，脚本在未提交的 .scratch/）
.venv/Scripts/python.exe .scratch/utils_split_proof.py            # 逐符号 AST 对照 git show HEAD:backend/utils.py

# D6
.venv/Scripts/python.exe scripts/docs_anchor_check.py docs/implementation/backend-monolith-inventory.md
.venv/Scripts/python.exe scripts/p02_mutation_proof.py --check-anchors
git diff --check
```

全量套件（`.venv/Scripts/python.exe -m pytest -q`）在树内无其他写者时跑；本机历史上存在 Windows 权限类环境失败与“未入索引新文件”导致的 release-path 失败，按既有口径如实记录，不用它掩盖或替换聚焦结果。

## 6. 回滚

每个增量只碰：新增模块、`backend/utils.py`、`backend/note_index.py` 的一行、新测试、文档。回滚 = 删除新增文件 + `git checkout -- backend/utils.py backend/note_index.py`。没有数据迁移、没有 schema 变化、没有 API 变化，所以不需要回滚脚本。

## 7. 风险登记

| 风险 | 处置 |
| --- | --- |
| 树内有并发写入者（另一进程在改 `backend/ai.py`、前端、`docs/DEVELOPMENT.md`） | 本计划只碰 `utils.py`/`note_index.py`/新文件/新测试/文档；开工与验证前重取哈希 |
| 新文件未入 git index → `tests/test_release_paths.py` 的 `test_dockerfile_only_copies_files_a_clean_checkout_has` 会报未入索引路径 | 已知且按仓库既有口径记录（不 stage 用户工作树） |
| 搬移时漏带模块级全局/导入，运行到某条路径才炸 | D3 逐符号 AST 相等 + 逐模块 free-name 检查 + 导入即加载全部新模块 |
| facade 让 `note_index` 环复活 | D4 永久守卫：新 owner 不得 import `utils` |
| 误改行为（例如顺手“整理”日志名或加 `__all__` 语句影响 star import） | §2.2 明列非等价项，逐条登记 |
| 并发写入者让 D3 基线漂移 | D3 基线固定为实施前的 `git show HEAD:backend/utils.py` 的 LF sha256 `a5358affd2a4…`，先核对再比较 |

## 8. 不做的部分

- 不动 `backend/note_index.py`（除一行 lazy import）、`backend/attachment_service.py`、`backend/document_service.py`。
- 不改任何 API、schema、备份范围、日志面。
- 不在本步做目录归类（子包化）——见盘点 §6。
