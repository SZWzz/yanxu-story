# StoryIDE Story Control / 版本控制路线

- 日期：2026-09-07
- 状态：提案，纳入 0.2.0 → 0.5.0 大版本规划
- 版本定位：面向故事事实、正文、AI 结果和正典的语义版本控制
- 总路线：[`0.2.0 / 0.3.0 发布路线图`](./2026-09-07-release-roadmap-0.2.0-0.3.0.md)
- AI 路线：[`AI 叙事协作与 Agent 编排路线`](./2026-09-07-ai-narrative-collaboration-roadmap.md)
- UI 基线：[`Obsidian + IDE 工作台 UI 设计`](../specs/2026-09-07-obsidian-inspired-workspace-ui-design.md)

## 1. 结论

StoryIDE 必须有类似 Git 的版本控制，而且它不是普通的备份功能。它负责让作者能够回答：

- 这次修改改变了哪些章节、人物、关系、事实和伏笔；
- 哪个 AI 运行产生了这份草稿；
- 当前内容和上一个正典版本有什么区别；
- 另一条剧情线是否值得合并回来；
- 出现问题后，能否恢复到一个完整且可解释的故事状态。

但 StoryIDE 不直接把 Git 仓库当作权威数据源，也不对 SQLite 文件做二进制 Git 合并：

> **Git 提供心智模型，Story Control 提供故事领域语义。SQLite 仍然是当前项目的权威状态，Markdown/JSON Git 包是导入、导出和外部协作适配层。**

当前代码已经有版本控制的基础：`canon_commits`、`checkpoints`、版本列表、diff、完整状态快照和恢复 API 都存在；还缺少正式的分支、三方合并、语义冲突解决、选择性应用和外部 Git 适配。

## 2. Git 概念与 StoryIDE 概念

| Git 概念 | StoryIDE 概念 | 规则 |
|---|---|---|
| Working tree | 当前草稿和未提交的领域变更 | 可编辑、可撤销，不等于正典 |
| File revision | Chapter revision / Entity revision | 保存正文或对象的一个版本 |
| Commit | Story Commit / 正典提交 | 不可变的故事状态快照，必须有作者动作 |
| Branch | Story Branch / 剧情分支 | 从某个 Story Commit 分叉的独立故事线 |
| Diff | Story Diff / ChangeSet | 同时显示正文差异和实体、关系、事实差异 |
| Merge | Story Merge | 基于共同祖先的语义三方合并，冲突必须显式解决 |
| Cherry-pick | Selective Apply | 从另一分支挑选一个 ChangeSet，先预览再应用 |
| Tag / Release | Story Milestone | 给卷完成、版本冻结或投稿包打里程碑标签 |
| Revert | Restore as New Commit | 恢复会产生新的提交，不删除历史 |
| Reflog | History / Recovery Log | 记录分支移动、恢复、丢弃和失败操作 |
| Blame | Provenance / 来源追踪 | 显示章节或设定变化来自作者、导入还是 AI proposal |

### 2.1 必须区分的几个对象

| 对象 | 作用 | 是否进入正典历史 |
|---|---|---|
| Draft revision | 自动保存和编辑器恢复 | 只作为修订历史，未必成为 Story Commit |
| Card Contract | 本次生成运行的卡片约束 | 随生成运行和最终 ChangeSet 追踪；不自动成为故事事实 |
| AI artifact | 方向、大纲、草稿、审计结果 | 作为候选/运行记录保存，不自动进入正典 |
| ChangeSet | 可审阅的修改集合 | 作者应用后才改变工作区状态 |
| Story Commit | 作者确认后的完整故事状态 | 是正式历史节点 |
| Checkpoint | 恢复前的安全留档 | 用于恢复保障，不替代叙事历史 |
| Backup | 可搬运的外部备份包 | 用于灾难恢复和迁移，不等于分支 |

不要每次输入、每次模型 token 或每次卡片抽取都创建正式 Story Commit。提交是作者可理解的里程碑动作；自动保存和 AI 运行可以有独立的细粒度历史。

## 3. 大版本拆分

### 3.1 0.2.0：Story Control 基础和安全恢复

0.2.0 不新增复杂分支系统，先把当前已有能力收口成稳定的版本基础：

- Story Commit 使用完整故事状态快照，而不是只保存一章正文指针；
- 版本列表明确显示提交时间、作者、说明、父提交、章节范围和来源；
- Story Diff 同时支持正文差异和实体、关系、事实、伏笔、Card Contract 变化摘要；
- 恢复始终生成新的恢复提交，保留被恢复版本和恢复前 checkpoint；
- ChangeSet、AI proposal、审计结果和卡片契约能够回链到产生它们的 revision/fingerprint；
- 右侧或底部状态区显示当前 branch、dirty、stale、head commit；
- 继续完成损坏数据库、未知 schema、恢复失败和项目隔离验收。

0.2.0 不做：

- 多分支合并；
- Git 仓库直接写入；
- 任意文件级冲突自动覆盖；
- AI 自动提交 Story Commit。

**出口条件**：作者可以安全完成“编辑 → 查看 ChangeSet → 审查 → 提交 → 查看差异 → 恢复为新提交”，且恢复不丢失完整故事状态。

### 3.2 0.3.0：历史工作区和剧情分支

0.3.0 将 Story Control 做成 IDE 工作区的一等文档，并和语义编辑器、叙事导演结合：

- 中央 `version` 标签显示提交时间线、当前 head、分支和最近 AI 运行；
- 支持创建、切换、重命名和归档 Story Branch；
- 分支从 Story Commit 分叉，不复制成不可追踪的临时目录；
- 分支切换前检查 dirty 草稿和运行中任务，禁止把旧分支结果写入新分支；
- 语义编辑器的重命名、实体合并和正文批量替换先生成 ChangeSet；
- AI 叙事导演的方向、大纲和草稿可以绑定到当前分支或临时运行分支；
- 支持两个 Story Commit 的正文、设定、关系、证据和审计状态并排比较；
- 普通用户看到“版本”“剧情分支”“变更”，高级模式再显示 commit、head、revision 等术语。

0.3.0 的分支先支持安全创建和查看，不把复杂合并与编辑器内核替换绑定在同一个不可回退操作中。

**出口条件**：作者可以从一个稳定版本创建备用剧情线，在分支中写作和运行 AI，并能明确知道当前正文和正典属于哪个分支。

### 3.3 0.4.0：语义合并和多 Agent 运行分支

0.4.0 与受控多 Agent 同步建设，但两者职责分离：

- 多 Agent 运行可以在隔离的 `run branch` 或 sandbox branch 中生成卡组、方向、大纲和草稿；
- 手动卡片模式继承作者锁定的 Card Contract；自动卡片模式由 Supervisor 在该运行分支中选卡；
- Agent 不能直接把运行分支合并到主分支，合并必须产生可审阅 ChangeSet；
- 支持基于共同祖先的三方语义合并；
- 正文按段落/场景锚点显示冲突，实体、关系、事实和伏笔按稳定 ID 合并；
- revision、正典提交、卡片契约和分析 fingerprint 不一致时，明确标为冲突或 stale；
- AI 可以提出冲突解决方案，但不能自动接受、覆盖或提交；
- 合并前重新运行 Story Test、连续性审计和卡片覆盖检查。

**出口条件**：作者可以把一条 AI 剧情分支或手工备用剧情线合并回主线；所有冲突可定位、可修改、可取消，合并失败不破坏任一原分支。

### 3.4 0.5.0：选择性应用、里程碑和 Git 适配

只有 0.4.0 的分支和合并稳定后，才进入高级版本能力：

- Selective Apply：从其他分支选择单个 ChangeSet 或单个章节变更；
- 合并前后显示影响范围、依赖对象和可能冲突；
- Story Milestone：卷完成、版本冻结、投稿包和重要 AI 运行打标签；
- Provenance：查看某段正文、人物设定或关系来自哪个提交、作者动作、导入或 AI proposal；
- 支持版本历史搜索、按人物/章节/关系/卡片过滤；
- 提供确定性的 Markdown/JSON 导出包，可在外部 Git 中提交、比较和备份；
- GitBridge 初期只负责导出、导入预览和变更报告，不把外部 Git 直接当作 SQLite 的并发写入层；
- 评估是否支持从外部 Git 导入一个显式 ChangeSet，而不是直接覆盖当前项目。

0.5.0 仍不做多人实时协作，也不要求作者安装 Git 才能使用 Story Control。

## 4. 数据契约

### 4.1 Story Commit

```json
{
  "id": "commit-...",
  "project_id": "project-...",
  "branch_id": "branch-main",
  "parent_commit_ids": ["commit-parent-..."],
  "kind": "author_commit",
  "message": "完成第一章冲突修订",
  "state_snapshot_hash": "sha256:...",
  "chapter_revision_ids": ["chapter-revision-..."],
  "source_changeset_ids": ["changeset-..."],
  "generation_run_ids": ["generation-..."],
  "created_by": "author",
  "created_at": "..."
}
```

0.4.0 支持合并提交后，`parent_commit_ids` 可以包含两个或多个父提交。已有单一 `parent_commit_id` 数据需要通过迁移兼容，不能用字符串拼接伪造多个父节点。

### 4.2 Story Branch

```json
{
  "id": "branch-...",
  "project_id": "project-...",
  "name": "顾宁改走旧档案室",
  "kind": "story|run|sandbox",
  "base_commit_id": "commit-...",
  "head_commit_id": "commit-...",
  "status": "active|merged|abandoned|archived",
  "created_by": "author|system|supervisor",
  "created_at": "..."
}
```

`run` 和 `sandbox` 分支可以由系统创建，但必须有过期、清理和恢复策略；不能让大量失败的 AI 运行无限制造孤立项目副本。

### 4.3 ChangeSet

```json
{
  "id": "changeset-...",
  "project_id": "project-...",
  "source_branch_id": "branch-run-...",
  "target_branch_id": "branch-main",
  "base_commit_id": "commit-common-...",
  "changes": [
    {
      "kind": "chapter|entity|relation|fact|thread|card_contract",
      "object_id": "...",
      "operation": "add|update|delete|apply",
      "before_hash": "sha256:...",
      "after_hash": "sha256:..."
    }
  ],
  "status": "draft|review|conflicted|applied|rejected|stale",
  "created_by": "author|agent|system"
}
```

所有 ChangeSet 必须绑定 `project_id`、来源 revision、目标 branch、共同祖先和 fingerprint。名称不能替代稳定对象 ID。

## 5. 与 AI 和卡片模式的关系

### 手动卡片模式

```text
作者锁定卡片
    ↓
AI 运行读取 Card Contract
    ↓
生成结果写入 run branch / staged artifact
    ↓
作者选择 ChangeSet
    ↓
应用到工作分支
    ↓
审计后创建 Story Commit
```

### 自动卡片模式

```text
作者选择 auto
    ↓
Supervisor 在 run branch 生成并锁定运行级 Card Contract
    ↓
多 Agent 使用同一份 Card Contract
    ↓
生成结果和卡片选择理由写入 run trace
    ↓
作者审阅卡组、方向和 ChangeSet
    ↓
选择应用或放弃
```

自动模式可以自动选卡，但不能自动合并、自动提交正典或删除原分支。卡片选择、生成结果和最终故事事实分别保留来源，不把 Agent 选卡伪装成作者正典。

## 6. UI 规划

Story Control 作为 Ribbon 一级入口和中央工作区，不把所有版本操作塞在右侧栏：

- **左侧**：当前分支、分支树、里程碑和恢复点；
- **中央**：历史时间线、提交详情、双栏 diff、ChangeSet 和合并预览；
- **右侧**：当前版本上下文、来源、AI 运行、卡片契约和冲突摘要；
- **底部**：`branch / dirty / stale / head / task` 状态；
- **叙事导演**：显示“运行到哪个分支”“卡片从哪里来”“草稿将应用到哪里”；
- **正文编辑器**：批量修改先显示 staged diff，不因为切换分支自动丢失输入。

主要操作：

```text
提交版本
创建剧情分支
切换分支
比较版本
查看 ChangeSet
预览合并
解决冲突
选择性应用
恢复为新版本
创建里程碑
导出 Git 包
```

## 7. 实施包

### SC00 — 版本语义和边界审计

- 冻结 Draft revision、Story Commit、Checkpoint、Backup、Branch 和 ChangeSet 的定义；
- 盘点当前 `canon_commits`、`checkpoints`、版本 API 和恢复行为；
- 明确哪些状态进入故事快照，哪些状态恢复后重建；
- 为 Card Contract、AI run 和 proposal 增加来源引用。

### SC01 — Story Commit / Diff / Restore 收口

- 完整状态快照、正文 diff、领域对象变更摘要；
- 提交说明、来源和作者身份；
- 恢复生成新提交；
- 迁移、损坏、unknown outcome 和项目隔离测试。

### SC02 — Story Branch

- 分支创建、切换、归档和过期清理；
- 分支与工作区标签、任务、AI run 的绑定；
- dirty 草稿、运行中任务和 stale 结果保护；
- 分支历史和当前 head 查询 API。

### SC03 — Semantic Merge

- 共同祖先计算；
- 正文场景/段落级三方 diff；
- 实体、关系、事实、伏笔按稳定 ID 合并；
- 冲突对象、AI 建议、作者解决和取消；
- 合并后的 Story Test 和审计门槛。

### SC04 — AI Run Branch Integration

- 自动卡片模式在 run branch 内运行；
- 多 Agent 输出形成 artifact 和 ChangeSet；
- Agent 不能直接 merge、commit 或覆盖主分支；
- 单 Agent、离线和 provider unavailable 回退；
- 运行分支过期和清理。

### SC05 — Selective Apply / Provenance / GitBridge

- 单个 ChangeSet 选择性应用；
- 章节、实体和关系来源追踪；
- 确定性 Markdown/JSON 导出；
- 外部 Git 导入预览和冲突报告；
- 不把 Git 操作失败伪装成项目提交成功。

## 8. 完成定义

### 0.2.0

- [ ] Story Commit 是完整故事状态，而不是单章指针；
- [ ] 版本 diff 能同时显示正文和领域状态变化；
- [ ] 恢复始终保留历史并生成新恢复提交；
- [ ] AI proposal、Card Contract 和 ChangeSet 可追溯到输入 revision；
- [ ] 版本、备份、checkpoint 的含义在 UI 中不混淆。

### 0.3.0

- [ ] 作者可以创建、切换和归档剧情分支；
- [ ] 分支切换不会串入旧章节、旧任务或旧 AI 结果；
- [ ] 历史、diff、语义编辑器 ChangeSet 和叙事导演使用同一 branch/head；
- [ ] 普通用户不需要理解 Git 才能完成版本操作。

### 0.4.0

- [ ] 多 Agent 运行可以进入隔离分支；
- [ ] 手动/自动卡片模式的选卡责任和运行分支可追溯；
- [ ] 三方语义合并覆盖正文、实体、关系、事实和伏笔；
- [ ] 冲突解决、审计、ChangeSet 和作者确认不可绕过；
- [ ] 合并失败不会修改源分支或目标分支。

### 0.5.0

- [ ] 选择性应用能列出依赖、影响和冲突；
- [ ] 里程碑和来源追踪可查询；
- [ ] GitBridge 导出包可确定性重建并通过校验；
- [ ] 外部 Git 只通过显式导入/导出边界影响项目；
- [ ] 关闭高级版本功能后，基础 Story Commit、恢复和单 Agent 流程仍可用。

## 9. 非目标

- 不把 SQLite 数据库文件直接交给 Git 做二进制合并；
- 不要求用户在本机安装 Git；
- 不默认把每次自动保存或每次模型调用做成作者可见提交；
- 不让 Agent 自动合并分支、自动提交正典或删除历史；
- 不把备份、恢复点和 Story Branch 混为一谈；
- 不在没有语义冲突报告的情况下提供“强制覆盖合并”；
- 不把 Story Control 扩展成多人实时协作和云端同步系统。
