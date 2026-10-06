# 面向作者的资料库：最终交接（AM00–AM23）

原交接：2026-10-05 / DeepSeek 执行会话（goal `muva765m-lf96mk`，单实施者顺序推进）；AM19 补验：2026-10-06 / Codex。
HEAD：`94d0523`（未提交）· 状态：**AM00–AM23 已交付；AM19 检索层保护已完成**；
AM15/AM16/AM18/AM20/AM22 已完成（只剩 AM22 的“多 owner 一次性采用”一处已记录收窄）。本轮 AM19 选择在同期 SV 改动上叠加来源资格，不改 SV 索引/任务逻辑；结果见 §0 与 [最终验收](./author-materials-acceptance.md)。

## 0. AM19 已完成（原运行手册执行结果）

AM19 最后一项已闭合：把作者资料来源资格接进检索层。其余（AM00–AM18、AM20–AM23；AM15/AM16/AM18/AM20/AM22 全部收尾）均有门证据。

### 0.1 裁决记录

唯一正确落点 `backend/story_rag.py#_note_is_excluded` 同时承载同期 SV 未提交改动（补验时 `161 增 / 148 删`，并有未跟踪的 `story_rag_index_*` 与 `story_rag_native.py`）。用户回复“你来决定”后，本轮选择 **(b) 授权叠加**：只接入作者资料来源资格，不覆盖或修改 SV 索引/任务逻辑。

- **(a) 等 SV 收尾**：SV 提交/合入后，本补丁直接贴（下面就是成稿）；
- **(b) 授权叠加（已选择）**：在 `story_rag.py` 上只加来源资格判断，不动 SV 的检索/索引逻辑。

### 0.2 RED 用例（成稿见 D 阶段验收 §2.3）

已创建 `tests/test_author_material_rag_scope.py`（内容整段见
[author-materials-d-acceptance.md](./author-materials-d-acceptance.md) §2.3：两个用例，哨兵串 `天风雷-绝密-SENTINEL`，
一个断言作者资料文档不进检索结果、一个断言排除是**定向**的而不是一刀切）。补丁前实测 2 failed，输出证实两条路径均会命中作者资料：

```bash
PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_author_material_rag_scope.py
# 实测（补丁前）：2 failed；第一条命中 自定义资料.md，第二条同时返回普通笔记与作者资料文档
```

### 0.3 已接入的最小补丁（`backend/story_rag.py`）

判定已在本专项自己的模块里实现并有用例（`backend/story_material_scope.py#model_input_exclusion`，
固定理由 `MATERIAL_DOCUMENT_MODEL_EXCLUSION_REASON`，理由里不含文档名/正文/计数）；本次已按下列方式接入：

1. 导入区（现在第 24–25 行一带，**按符号找而不是按行号**）加一行：

```python
from .story_material_scope import model_input_exclusion
```

2. `_note_is_excluded()` 里、`if not roots or not _within_any_root(...)` **之前**插入：

```python
    # 作者资料文档（`自定义资料.md` 等四份）一律不进模型输入。判定与固定理由都在材料专属模块里，
    # 这里只问一句；作者侧（编辑器/接口）读原文不经过这个谓词，所以不受影响。
    if model_input_exclusion(relative) is not None:
        if counter is not None:
            counter["author_material_documents"] = counter.get("author_material_documents", 0) + 1
        return True
```

改这一个谓词就够了：两个调用点都走它（`lexical_search` 与另一条笔记检索路径，SV 可能挪过位置、按名字找
`_note_is_excluded(` 的调用处）。**不要**动 SV 新增的索引/任务代码。

### 0.4 验收结果

```bash
# 1) 新用例转绿（实测 2 passed）
PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_author_material_rag_scope.py
# 2) 探针门：实测 exit 0 且 verdict=protected
.venv/Scripts/python.exe scripts/p11_author_material_scope_probe.py --require-protected
# 3) 范围与既有回归
PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard   tests/test_story_material_scope.py tests/test_story_material_source_scope.py   tests/test_agent_context_scope.py tests/test_agent_history_scope.py
# 4) 全量：23 个冻结基线失败仍在，另观察到一条 Windows ACL 夹具环境失败
PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard
# 5) 文档/格式门
.venv/Scripts/python.exe scripts/docs_anchor_check.py docs/DEVELOPMENT.md docs/implementation/author-materials-acceptance.md
git diff --check
```

**实测**：新增用例 **2 passed**；探针 exit 0，`verdict=protected`、`retrieval_hits=[]`、作者侧仍可读、`author_material_documents=1`；相关 scope 回归 **47 passed**。全量为 **24 failed / 3257 passed / 12 skipped**（601.44s，vaultguard clean）：冻结基线 23 个失败名逐名仍在，另有 `test_p10_provider_canary.py::test_a_temporary_key_file_is_used_and_never_reaches_the_report` 因 Windows 临时凭据夹具未能证明 DACL 私有而失败。该测试在 mocked Provider 调用前失败；没有运行真实 Provider 或 canary 脚本。全项目门不记作“失败名零新增”。
如果出现 `test_agent_context_scope.py` / `test_story_rag_invalidation.py` / `test_story_rag_*.py` 的**新**失败：
大概率是它们也在核 `excluded_counter`（新键 `author_material_documents` 是**加性**的，不该改变
`project_text_chunks` 的语义）或它们在数“被排除的笔记条数”——按真实语义决定是修断言还是修判定，
**不要**为了变绿删哨兵断言。

### 0.5 文档状态

- `docs/DEVELOPMENT.md`：已新增 `DEV-20261006-001`（RED → 补丁 → GREEN/全量门 → 环境项）；
- 计划 `AM19` 第二条已从 `[~]` 改成 `[x]`；
- [最终验收](./author-materials-acceptance.md)：AM19 行标为完成，全量数字与当前未基线 Windows ACL 夹具失败如实记录；
- 本文件状态行与 `docs/superpowers/plans/README.md` 均已同步更新。

### 0.6 硬约束（沿用本专项纪律）

不读/写 live vault（`data/.storyide`）、不调真实 Provider 或 canary 脚本、不跑 mutation battery、不提交/推送/合并、
不批量暂存；`.pi/`、`.planning/`、`.scratch/` 不入库；`frontend` 全量单测必须 `--maxWorkers=2`；
不要碰作者在 `127.0.0.1:8765` 上的真实服务。补验后工作区有 **207 项（76 modified + 131 untracked）**，全部未暂存、未提交；没有 reset/clean/checkout、批量暂存或 Git 交付操作。

## 1. 已交付的功能（作者可见）

| 能力 | 入口 | 状态 |
| --- | --- | --- |
| 资料库列表/搜索/分页/计数、重点、标签、显示字段偏好 | 侧栏「资料库」面 | ✅（含服务端分页与计数） |
| 八类详情「先读一遍」、空区块隐藏、读不到给重试 | 详情面板 | ✅ |
| 草稿、离开确认、`unknown` 只核对不重发 | 各编辑区 | ✅（项目限定草稿，256 KiB / 50 项 / 7 日） |
| 自定义类型：建类型、用〈类型〉新建资料、改名/停用、按类型筛选/分组、图标与颜色 | 「类型管理」+ 资料库「按类型」 | ✅ |
| 扩展属性：字段、值（含长文本预览/展开）、选项、引用属性、目标删除拒绝、私有→共享（带影响预览） | 详情「扩展属性」 | ✅（含 `reference_in_use` 拒绝、派生挂起与提升预览） |
| 资料文档受管块与 Markdown 同步 | 项目文档树 | ✅ |
| 模板：管理（建/改名/停用）+ 条目上应用（预览逐项取消、幂等、不覆盖） | 「模板管理」+ 详情「扩展属性」 | ✅ |
| 复制：预览 + 执行（有界选择、回执重试、结果未知可核对） | 列表行「更多 → 复制资料」 | ✅ |
| Agent 资料候选：只暂存 pending、`author_only` 拒绝 | Agent 工具 `stage_material_change` | ✅ |
| 候选逐项采用 / 拒绝 / 按建议建字段 | 详情面板「资料候选」块 | ✅（含浏览器端到端） |

## 2. 退出门：完整通过 / 部分通过 / 未通过

**完整通过**（命令与 exit 见[最终验收](./author-materials-acceptance.md) §3）：故事核心 76 passed；bootstrap 25 passed；
A–C 43 passed；D 117 passed；E 38 passed；前端 typecheck 0 / build 0；**最近浏览器门 159 passed / 0 failed**；
`docker compose config --quiet` 0；本轮 `git diff --check` exit 0（仅有 LF→CRLF 转换提示）；六份修改文档的 `docs_anchor_check` exit 0（502 锚点：OK 473、无从判断 7、上游不可核对 22；后两档不计作 OK）。
**全项目 Python 最新补验**：24 failed / 3257 passed / 12 skipped（vaultguard clean）。冻结基线 23 个失败名逐名仍在；另有一条 Windows 临时凭据 ACL 夹具失败，详情见[最终验收](./author-materials-acceptance.md) §3 与 DEV-20261006-001。前端最近记录仍有 1 条基线 `token-guard` 失败。

**部分通过**：范围入口门 139 passed / 1 failed（失败＝基线 E4 的 `test_agent_tool_scope`，`assert 5 == 4`，非本专项引入）；
AM19 检索/笔记层保护已由本轮闭合；该范围入口子集仍保留基线 `assert 5 == 4` 清单漂移失败。

**AM19 完成**：`backend/story_rag.py#_note_is_excluded` 现在统一排除作者资料文档，并用独立的 `author_material_documents` 计数；sentinel 用例、探针与相关 scope 回归通过。全项目 Python 门仍因 23 个冻结基线失败和 1 个 Windows ACL 夹具环境失败而 exit 1。

## 3. 未验证 / 已知旧失败（不当作通过）

- **真实 Provider / canary 脚本未调用**（无授权）：全量中的 canary 单测在 mocked Provider 调用前因 Windows ACL 夹具失败退出；模型侧结论仍只来自工具级/服务级测试与本地桩，不是创作质量证据。
- **Figma 像素级一致**未自动化核对；A–C 有 4 张截图与宽窄/浅深验收。
- **E1 Windows 符号链接权限 ×10**、**E2 缺 POSIX 可执行 ×4**：环境阻塞（本机无法验证），非产品结论。
- **E3 规则文档投影 ×4**、**E4 清单/前置断言漂移 ×4**、**E5 同期 SV 的 Dockerfile ×1**：开工即有的失败，逐名见[基线](./author-materials-baseline.md) §5。
- 前端 `token-guard`（`text-amber`/`divide-y`）×1 与历史 flake（`ProjectShell`/`Composer`）：基线项。
- `browser-tests/blueprint-workflow.spec.ts:117` 在**只跑该文件**时因 `getByRole('heading', {name:'全书蓝图'})`
  同时匹配「全书蓝图」与「全书蓝图工作副本」而严格模式报错；全量门两次通过 —— 该 spec 既有的顺序/状态脆弱性，本专项未改。
- 历史 DEV 记录（DEV-080…-082 等**既有**条目）含 `/Users/…` 机器路径，未改动他人记录；本专项新增记录一律用相对命令。

## 4. 代码与文档范围

**新建后端**：`story_material_{scope,schema,preferences,preferences_repository,preferences_schema,library,library_repository,
type_rules,type_repository,type_service,field_rules,field_repository,field_service,option_service,markdown,sync,lifecycle,
template_service,operations,copy,candidates}.py`、`http/routers/story_materials.py`。
**新建前端**：`features/story/{material-library,material-types,material-fields,material-editing}/**`、`services/storyMaterials.ts`(+test)、
`browser-tests/material-{library,details,acceptance,candidates}.spec.ts`。
**新建测试**：`tests/material_fixtures.py`、`test_material_fixtures.py`、`test_story_material_*.py`、`test_agent_material_proposals.py`。
**改动的既有文件**（都是为了接线，不是重写）：`schema_versions.py`（→7）、`story_schema.py`、`story_backup.py`、
`story_commit_protocol.py`、`story_entry_tombstones.py`、`story_state.py`、`story_entity_kind_catalog.py`、
`agent_tool_{schemas,proposals,registry}.py`、`agent_tools.py`（门面）、`story_review.py`（各加一支 kind 委托）、
`StoryPanel.tsx`/`EntityDetailPanel.tsx`/`storyLabels.ts` 等。
**未改**：`backend/agent_core/**`、`backend/story_rag.py`（同期 WIP）、任何同期 sqlite-vec / Agent POV 文件。
**文档**：`docs/DEVELOPMENT.md` DEV-20261005-025 … -066、DEV-20261006-001；计划就地勾选与批注；本目录 `author-materials-{baseline,ac-acceptance,acceptance,d-acceptance,handoff}.md`；
`docs/superpowers/plans/README.md`。

## 5. 待作者操作（本执行者未做）

1. **AM19**：检索层来源保护已完成（DEV-20261006-001）；无待作者裁决项。
2. **Git**：全部改动**未暂存、未提交、未推送**（补验后 207 项：76 modified + 131 untracked）。未执行 reset/clean/checkout 恢复、
   未批量暂存、未合并/rebase。是否入库、如何分批、是否带上截图由作者决定；`.pi/`、`.planning/`、`.scratch/` **不要入库**
   （本专项的补丁脚本与日志在 `.scratch/am00/`）。
3. 可加做（都不是缺口，是已记录的收窄）：AM22 的“多 owner 一次性采用”（首版候选只覆盖实体级 `name`/`summary`）。

## 6. 不要破坏的合同（下一位执行者）

- **唯一范围判定**：`story_scope_repository.record_scope` → `story_material_scope.material_model_decision`；
  `generic` 与任何 `author_only` 绑定固定排除，理由**不带**名字/正文/计数。不许另立第二处判定。
- **身份 vs 能力**：`type_id`（`builtin:*`/`mtype_*`）是身份，`base_kind` 是能力且建后不可改；有绑定的条目不得直接 PATCH `kind`。
- **集合版本**：重点顺序单独一行管，改 `highlight_order` 必须带 `expected_collection_revision` 并同事务推进。
- **值写入**：256 KiB 先校验；缺键保留、`null`/空文本清值保绑定；实体 revision 只推进一次；
  文档同步走唯一写入口（`before_finalize`）。
- **候选采用**：只有 `pending`/`accepted` 可采用；派生选择提案 + 既有 `commit_agent_proposal`；整次带 `run_with_receipt` 回执；
  建议永远不自动落成字段。
- **新表**必须同时登记备份/快照/tombstone/删除/过滤并升 `STORY_SCHEMA_VERSION`；`story_material_lifecycle.assert_material_lifecycle_registered()` 是门。
  复合外键（`(project_id, field_id)` → 父表主键）不能写成单列。

## 7. 环境与工具注意（踩过的坑）

- 前端全量单测**必须** `--maxWorkers=2`（默认并发会 V8 OOM）。不要杀 node/chrome 进程（无法区分归属），
  也不要碰作者在 **8765** 上的真实服务。
- 浏览器门：先 `npm --prefix frontend run build`，再 `STORYIDE_PYTHON=<项目解释器绝对路径> npm --prefix frontend run test:browser -- <spec>`；
  spec **共用一个临时 vault**，断言不要假设“空列表一定为空”或“重点一定是第 0 个”，
  自己的夹具文字要 **stamp 唯一**（否则会撞别的 spec 的 `not.toContain`）。
- `backend/*.py` 工作区可能是 CRLF（Git for Windows）；脚本改写时 anchor 要容忍 `\r\n`。
- 只跑单个 `blueprint-workflow.spec.ts` 会撞 §3 那条既有的严格模式脆弱性，看全量门结果更可靠。
