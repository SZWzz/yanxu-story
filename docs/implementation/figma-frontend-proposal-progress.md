# V01–V08 Figma 前端提案 · 实施进度

计划：[V01–V08：Figma 前端提案落实计划](../superpowers/plans/2026-10-01-figma-frontend-proposal-plan.md)。
本页只记**真跑过**的命令与结果；没跑的写「未验证」，不写成通过。

## 本轮（2026-10-01，接续上一次未完成的 V 线）

开工时的工作树里 V01–V03 的图谱工作面、轨道「图谱」目的地、`fetchStoryGraph` 三模式已经存在但**未提交**；
V04–V08 未开工；V06/V07 复核后确认**已在 M01–M07 期间落地**（Composer 的 `previewAgentContext` 面板、
`MarkdownPreview` + 编辑⇄预览、Timeline 的 `unknown` 不给重试）。本轮把剩下的做完。

| 片 | 状态 | 说明 |
| --- | --- | --- |
| V01 图谱工作面骨架 | 已完成（含上次未提交部分） | 三模式、页头/工具条/图布/侧栏、只看类型计数 |
| V02 POV 范围 | 已完成 | `scope.limited` 画成虚线槽＋「身份未披露」，受限节点不给「打开资料」 |
| V03 焦点邻域 | 本轮补齐 | 补 `page.truncated` 的显式说明＋「重读这一屏」＋「切回全项目」出口 |
| V04 设置：弹层 → 独立页 7 组 | 本轮完成 | 见下 |
| V05 详情卡「可见性」「披露」 | 本轮完成 | `EntityScopeSections.tsx` |
| V06 输入区「本次参考资料」 | 复核已在（M 期间） | 未改动；面板走 `previewAgentContext`（与计划写的 `previewStoryContext` 不同名，同一件事） |
| V07 文稿预览态 + 异常三态 | 复核已在（M 期间） | 未改动；`unknown` 只有「查这一笔的落盘记录」 |
| V08 形象图槽位 | 本轮完成 | 后端 `story_assets` + 前端槽位 |

### V04 的落地形状与两处偏离

- `SettingsPanel.tsx` 仍是「连接」那一组的内容组件，但**不再是弹层**（去掉 `role="dialog"` / `aria-modal`）；
  新 `SettingsPage.tsx` 是独立工作面：左栏 7 组（连接 / 检索 / 向量 / 重排 / Agentic 检索 / 项目 / 外观），
  右栏该组内容。`ProjectShell` 打开设置时用它占中栏（文稿栏还在，可以边看文稿边改设置）。
  Esc 关闭、关闭后焦点回到打开它的控件这两条 F06 行为保留。
- 新增 `services/retrieval.ts`：rag / embedding / reranker / agentic-rag 四套设置、`PUT /story/project`、
  `POST /story/model-settings/models`。`SettingsPanel` 的 **Model 换成真 `<select>`**（选项来自那条接口）；
  **Provider 仍是文本框**：后端没有任何「列出 provider」的路由，`/model-settings/models` 只按给定
  provider 回模型清单，所以这里不发明一个前端写死的品牌下拉。
- **「左右互换」（`dockSide`）没有做成开关**：`state/layout.ts` 里根本没有这个状态（计划 §V04 以为有）。
  外观组里那一格画成禁用并写明原因，符合「不发明后端/状态里没有的入口」。

### V08 的登记清单（新表要接满的地方）

`backend/story_state.py`：建表 + 索引、`add_asset` / `list_assets` / `remove_asset` / `asset_count`、
`record_scope` 答复新增 `asset_count`（只报张数，路径不在答复里 ⇒ 无从进 prompt）、
`_story_snapshot` 的 `assets`、`diff_commit` 的 `assets`、`_restore_asset_rows`、
`restore_commit` 先清后建的 `DELETE FROM story_assets`、`delete_project` 的删除优先序。
`backend/story_backup.py`：`story_assets` 进 `_OPTIONAL_COUNTED_TABLES`（对账清单）。
`backend/http/routers/story_records.py`：`GET/POST /story/assets`、`DELETE /story/assets/{id}`（照
`visibility-grants` 那一族的形状；删不存在的挂靠报 4xx）。`backend/main.py` 补三个兼容导出名。
前端：`services/story.ts` 的 `fetchStoryAssets` / `attachStoryAsset` / `removeStoryAsset` / `uploadStoryMedia`，
`features/story/EntityAssetSlot.tsx`（人物 3:4 立绘 / 地点 3:2 场景图 / 世界设定 1:1 示意图 / 组织 1:1 徽记；
空态固定 72×96 虚线槽；上传与挂靠分成两步，失败时分别说清是哪一步）。

## 验证（本轮实测）

```bash
npm --prefix frontend run typecheck                 # 通过
npm --prefix frontend test                          # 63 files / 833 passed
npm --prefix frontend run build                     # 通过（src 摘要已写入 dist/.src-digest.json）
STORYIDE_PYTHON='E:\coding\StoryIDE\.venv\Scripts\python.exe' \
  npm --prefix frontend run test:browser -- graph-face.spec.ts            # 1 passed
STORYIDE_PYTHON='E:\coding\StoryIDE\.venv\Scripts\python.exe' \
  npm --prefix frontend run test:browser -- settings-memory.spec.ts story-face.spec.ts   # 23 passed
.venv\Scripts\python.exe -m pytest -q tests/test_story_assets.py \
  tests/test_story_cognition_scope.py tests/test_story_visibility_grants.py \
  tests/test_backup_restore_gates.py tests/test_backend_bootstrap.py tests/test_delivery.py  # 78 passed
PYTHONPATH=tests .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_api.py \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py   # 90 passed / 4 failed（见下）
.venv\Scripts\python.exe -m pytest -q                # 1946 passed / 17 failed / 12 skipped（见下，逐条查过）
git diff --check                                    # 通过
```

### 全量 Python 的 17 红逐条归因

- **11 条是符号链接特权**（`OSError: [WinError 1314] 客户端没有所需的特权`）：
  `test_project_deletion_gates`(4) / `test_attachment_service`(2) / `test_document_workspace`(2) /
  `test_k01_context_baseline`(1) / `test_project_backup_service`(1) / `test_document_workspace` 等 ——
  非管理员 Windows 会话建不了符号链接，不动手前就是红的。
- **4 条是本机没有 `printf`**（`allowlisted executable is not available: printf`）：
  `test_agent_bash_safety`(2) / `test_agent_rebuild`(2)，与前端无关。
- **1 条是未提交导致的工作树状态**：`test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`
  量的是「Dockerfile 的 COPY 源里有没有 git 未跟踪的文件」。本轮新增的 10 个源文件（还有上次未提交的
  `frontend/src/features/graph/` 与 `graph-face.spec.ts`）在提交前都是未跟踪的，所以这条会红；
  它要的是「这些文件进了版本库」，不是代码缺陷。本轮的约定是**不动作者 index**，因此保留原样、如实记在这里。
- **2 条是真被本轮改到、已修**：
  `test_http_story_records_router`（`story_records` 路由数 69 → **72**，V08 加了三条）与
  `test_story_history_gates`（服务端 `diff_commit` 新增 `assets`，前端 `DIFF_COLLECTIONS` 与
  `COLLECTION_LABELS` 必须同时跟上，否则历史面板会把形象图变化读成「什么都没变」）。两处都已修并复测通过。


基线对照：M07 收口时前端单测 59 files / 807 passed；本轮开工实测 60 files / 814 passed（含上次未提交的图谱用例），
本轮结束 63 files / 833 passed。生产 Browser 基线 111 passed，本轮只跑了图谱/设置/资料三支 24 条。

### 环境阻塞（不是本轮引入）

`tests/test_project_deletion_gates.py` 里 4 条符号链接用例在本机红：
`OSError: [WinError 1314] 客户端没有所需的特权` —— 非管理员 Windows 会话不能建符号链接。
这 4 条在动手前就是红的（同一句报错），与 `story_assets` 无关。

## 未做 / 未验证（如实记录）

- **`dockSide`（文稿栏左右互换）没有实现**：`state/layout.ts` 没有这一项状态；设计稿 213 里的那一格
  现在画成禁用＋原因。要做的话是「布局状态 + 渲染顺序 + 拖拽方向 + 持久化」一整套，不在 V04 里顺手塞。
- **没有为本轮新面新增浏览器用例**：图谱截断说明、设置页 7 组、形象图槽位目前只有 vitest 覆盖
  （`StoryGraphWorkspace.test.tsx`、`SettingsPage.test.tsx`、`EntityAssetSlot.test.tsx`、`EntityScopeSections.test.tsx`）。
- **真实 Provider 未跑**：设置页里的模型下拉、连接测试仍按既有 author-gated 约束，不主动调真实端点。
- 计划 §4「待核实」四条里，本轮只碰到第 3 条（`context_budget_details` 派生值）：设置页按服务端
  `agentic-rag-settings` 当场给的三行画只读事实，没有在前端重算。
