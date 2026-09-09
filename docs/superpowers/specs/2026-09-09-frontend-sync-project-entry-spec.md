# StoryIDE 0.2.2–0.3.0 前端同步与项目入口 Spec

- 日期：2026-09-09
- 执行分支：`rebuild/0.2.1`
- 关联重建 Spec：[`2026-09-08-rebuild-0.2.2-0.3.0-spec.md`](2026-09-08-rebuild-0.2.2-0.3.0-spec.md)
- 目标：在当前 `backend.main:app`、当前 SQLite 和当前 `/` 工作区内，把已有后端能力变成可操作、可回看的前端流程，并修正无项目首屏状态。

## 1. 问题与产品决定

当前后端已经提供模型设置、RAG、durable jobs、审计/发现项/豁免、审阅提交和 ZIP
备份接口，但前端只显示了部分摘要。与此同时，`StoryStateStore.get_project()` 为
兼容旧调用会创建 `default / Untitled Story`，导致新用户在没有创建项目时看到故事
上下文内容。

本轮固定以下决定：

1. 全局“新建”是统一创建入口，其中的“新建项目”与故事上下文的兜底入口复用同一套
   `openStoryProjectCreator()` / `createStoryProject()` 流程。没有可用项目时，故事上下文
   只显示项目入口，不显示伪造的项目名称、设定、关系、章节、检查或任务。
2. 右侧故事上下文栏是摘要和快捷入口，不承担所有长表单。完整编辑、工具和审阅流转在
   同一个 `/` 工作区的中央 Story 工作区展开。
3. 兼容旧 API 的隐式 `default` 不等于用户创建的项目。项目目录列表接口必须是只读的，
   不因读取而插入占位项目；已有真实 `default` 项目仍可打开。
4. AI、审阅、备份和恢复都保持作者控制。任何模型结果先显示为结果/任务/提案，不能
   通过前端快捷操作静默写入正文或正典。

## 2. 项目状态与首屏行为

### 2.1 状态机

```text
项目目录为空
    │ 点击“新建项目”
    ▼
project-setup（中央创建表单）
    │ 创建成功
    ▼
active-project（中央故事工作区 + 右侧摘要栏）
    │ 选择其他项目
    └──────────────► active-project（清空旧项目派生状态后重新加载）
```

前端状态要求：

- `storyProjectId` 在无项目时为空字符串，而不是回退为 `default`。
- `storyProject` 在无项目时使用空对象；所有项目内容区以 `storyProjectReady()` 守卫。
- `loadStoryProjects()` 只读取目录，不触发 `/story/project`、章节或实体读取。
- 创建或选择项目后，才加载项目详情、章节、实体、关系、提案、诊断和检查点。
- 如果 localStorage 保存的项目已经不存在，清除该值并回到项目入口。

后端兼容要求：

- `StoryStateStore.list_projects()` 保留旧的直接调用兼容性；HTTP 项目目录路由调用非
  创建模式，不能因为 GET 插入 `default`。
- 启动任务恢复同样使用非创建模式，空项目目录启动不产生项目记录。
- 仅在明确的项目写入或兼容的显式 `GET /story/project` 调用中创建/读取旧默认项目。

### 2.2 项目入口界面

无项目时右侧栏显示：

- 标题“开始一个故事”；
- 一句说明，明确故事设定、章节和工具会在创建项目后出现；
- 主按钮“新建项目”；
- 当目录中已有项目时显示“打开已有项目”选择器和打开按钮；
- 不显示 `Untitled Story`、设定表单、关系表单、待审阅项或空任务数字。

点击“新建项目”打开中央 `project-setup` 视图，表单包含项目 ID、名称、描述和取消/创建
操作。创建成功后直接进入中央 Story 工作区，首屏可继续创建世界设定或绑定第一篇章节。

### 2.3 统一创建菜单

文件侧栏的全局“新建”菜单分为两个语义组：

- 故事入口：新建章节、新建项目、新建绘图；
- 文档入口：新建笔记、新建文件夹、从模板新建。

“新建项目”不在右栏活动项目摘要中重复出现；右栏只负责显示当前项目和数量。只有在
没有可用项目时，右栏的 `story-project-gate` 保留一个同样指向中央创建工作区的兜底按钮。
“新建章节”在已有项目时打开中央故事工作区并定位到章节表单；没有项目时先进入项目创建，
创建成功后再定位到章节表单。绘图继续复用现有媒体创建能力，不要求先创建故事项目。

## 3. 故事上下文栏信息架构

### 3.1 右栏职责

右栏保留以下摘要：

- 当前项目选择器和项目名称；
- 设定、章节、关系、待审阅和需要处理的发现数量；
- 当前章节的 StoryLink 摘要；
- “打开故事工作区”“打开故事工具”“运行故事检查”等快捷入口。

实体/关系新增表单、审计细节、模型设置和备份路径等长内容不再作为无项目或默认状态的
首屏内容。已有项目内的快速新增可以保留，但必须以当前项目存在为前提。

### 3.2 中央工作区入口

中央工作区增加“故事工具”导航，使用同一页面内的渐进式面板：

- 模型与 AI
- 上下文检索
- 任务队列
- 审阅与审计
- 备份与恢复
- 故事数据（事实、故事线、图谱）

面板默认收起，打开一个面板时只显示该面板的操作和结果，避免把 0.2.2–0.3.0 所有
能力堆成一条长侧栏。

## 4. 后端能力到前端操作映射

| 能力 | 前端入口 | API | 约束 |
| --- | --- | --- | --- |
| Provider 设置 | 普通设置 → AI API；故事工具 → 模型与 AI | `GET/PUT /api/story/model-settings` | 两处共用全局配置；无项目也可设置；API key 只提交，不回显；显示 offline/configured/failed |
| Provider 测试 | 模型与 AI → 测试连接 | `POST /api/story/ai/test` | 结果只显示状态、provider、model、错误码 |
| CJK RAG | 普通设置 → RAG 配置；故事工具 → 上下文检索 | `GET/PUT /api/story/rag-settings`、`GET /api/story/rag/search` | 配置是全局行为设置，检索使用当前项目；无项目也可设置；空查询不请求；显示 provider 状态和来源路径/片段 |
| Durable jobs | 故事工具 → 任务队列 | `GET/POST /api/story/jobs`、`GET /{id}`、`GET /{id}/events`、`POST /{id}/run`、`cancel`、`retry` | 明确显示 queued/running/succeeded/failed/canceled/outcome_unknown；不伪造成功 |
| 审计与 findings | 故事工具 → 审阅与审计 | `POST /api/story/audits`、`GET /api/story/audits/{id}` | 必须绑定当前章节 revision；显示发现项和 stale 状态 |
| Finding 豁免 | 审阅与审计 → 说明并豁免 | `POST /api/story/findings/{id}/waive` | 原因必填；不改变正文 |
| 审阅提交 | 审阅与审计 → 创建 Story Commit | `POST /api/story/review/commit` | 需要 verified audit；幂等 key 自动生成并展示提交结果 |
| ZIP 备份 | 故事工具 → 备份与恢复 | `POST /api/story/backups` | 路径由用户填写但后端限制在项目根目录；显示 artifact 路径和项目 ID |
| ZIP 恢复 | 备份与恢复 → 恢复到新目录 | `POST /api/story/backups/restore` | target name 必须是新目录；恢复不会覆盖当前项目 |
| 事实/故事线 | 故事数据 | `GET/POST/PATCH /api/story/facts`、`GET/POST /api/story/threads` | 使用稳定 ID；对象必须先选择当前项目实体/章节 |
| Story 图谱/搜索 | 故事数据 | `GET /api/story/graph`、`GET /api/story/search` | 使用当前项目 query；不复用普通笔记图谱作为正典 |

## 5. 前端状态契约

所有新状态都挂在当前 Alpine `noteApp`，不创建第二个 SPA：

- `storyWorkspaceOpen`、`storyWorkspaceView`、`storyToolView`：中央工作区及工具面板可见性和当前面板；
- `storyPendingCreateAction`：项目创建前暂存“新建章节”意图，创建成功后回到章节表单；
- `storyModelSettings`、`storyModelDraft`、`storyModelTestResult`；
- `storyRagQuery`、`storyRagResults`、`storyRagStatus`；
- `storyJobs`、`storySelectedJob`、`storyJobEvents`、`storyJobDraft`；
- `storyAudits`、`storyActiveAudit`、`storyAuditDraft`、`storyWaiverDraft`、
  `storyReviewCommitDraft`；
- `storyBackupDraft`、`storyBackupResult`、`storyRestoreDraft`、`storyRestoreResult`；
- `storyFacts`、`storyThreads`、`storyGraph` 及对应创建表单。

请求失败时统一进入 `storyError`/toast；加载中使用控件级 loading；切换项目时所有上述
结果和选择都清空，避免把上一个项目的结果留在新项目界面。

## 6. 可访问性与响应式要求

- 每个工具面板有稳定 `id` 和 `aria-label`，按钮文本使用“动词 + 对象”。
- 无项目入口的主按钮在键盘焦点下可见；表单错误使用 `role=alert`。
- 桌面端右栏是摘要栏，中央工具面板可滚动；移动端继续使用现有 drawer 和单列布局。
- 不引入新的颜色系统，复用当前主题 token；状态颜色同时有文字，不仅依赖颜色。
- 遵循 `prefers-reduced-motion`，不增加页面加载编排动画。

## 7. 验收标准

### 项目入口

1. 新建空 vault 后 `GET /api/story/projects` 返回空列表，且不会写入 `projects` 行。
2. 打开前端时不出现 `Untitled Story`、设定、关系、章节或任务内容。
3. 点击“新建项目”出现中央创建表单；创建后项目成为当前项目并显示世界设定/章节入口。
4. 全局“新建”菜单同时呈现新建章节、新建项目、新建绘图和原有文档创建动作；新建项目
   与右栏兜底入口打开同一中央表单，活动项目右栏不重复出现项目创建表单。
5. 项目切换后旧项目的实体、章节、工具结果、任务和审阅结果不残留。

### 前端同步

1. AI 设置和连接测试可执行，密钥不出现在 DOM、toast 或响应文本中。
2. RAG 搜索可显示离线状态、结果路径、片段和分数。
3. Job 可创建、执行、刷新、查看事件、取消和重试；`outcome_unknown` 只能标记为需人工处理。
4. 审计可绑定当前章节 revision，发现项可查看，豁免原因必填，审阅提交受服务端门禁保护。
5. ZIP 备份可创建，恢复目标为新目录且结果明确；错误不会显示成功。
6. 事实、故事线、图谱和故事搜索至少有当前项目内的读取和基础创建/查看入口。
7. 原有中文章节、StoryLink、语义重构、编辑器保存和项目隔离回归通过。

## 8. 验证

```text
python -m pytest -q tests/test_project_entry.py tests/test_story_ui.py
python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
```

Docker、Tauri 和真实 Provider 仍按重建 Spec 记录环境证据，不因本轮前端入口完成而宣称
平台发布完成。
