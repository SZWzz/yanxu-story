# StoryIDE AI 叙事协作与 Agent 编排路线

- 日期：2026-09-07
- 状态：提案，作为 0.2.0 之后的 AI 产品路线
- 适用版本：0.2.0 → 0.5.0
- 前置路线：[`0.2.0 / 0.3.0 发布路线图`](./2026-09-07-release-roadmap-0.2.0-0.3.0.md)
- 前置实现：[`AI 叙事导演`](./2026-09-05-ai-narrative-director.md)
- 版本控制：[`Story Control / 版本控制路线`](./2026-09-07-story-control-versioning-roadmap.md)
- 相关 UI：[`Obsidian + IDE 工作台 UI 设计`](../specs/2026-09-07-obsidian-inspired-workspace-ui-design.md)

## 1. 定案

StoryIDE 可以使用多 Agent 编排，但不应该一开始就把章节生成做成自由自治的 Agent 群。路线分四层推进：

| 版本 | AI 叙事能力 | 编排方式 | 明确不做 |
|---|---|---|---|
| 0.2.0 | 抽卡与章节生成正式结合；右侧提供紧凑 AI 协作入口 | Card Contract，手动模式为默认 | 持久聊天、多 Agent |
| 0.3.0 | 完整叙事导演工作区、多轮聊天和手动/自动模式 | 单一 Story Director + 固定阶段任务 | Agent 之间自主交接 |
| 0.4.0 | 受控的多 Agent 叙事运行 | Supervisor + 有限专业 Agent 并行/串行，遵守当前卡片模式 | Agent 直接修改正文、正典或绕过模式选卡 |
| 0.5.0 | 自适应团队、分支比较和自动模式增强 | 条件性扩展，可接图执行器 | 无边界 Agent swarm 或静默改正典 |

**外层 Harness 统一使用 StoryOS Native Narrative Harness。**它建立在现有的 `generation_sessions`、durable jobs、JobEvent、revision、fingerprint 和作者确认边界之上。多 Agent 是其中一种受控执行模式，不另起一套正典、任务和恢复系统。

## 1.1 卡片选择权与 Agent 执行权分离

抽卡和多 Agent 不矛盾，因为它们负责不同的层：

- **卡片系统负责选择叙事约束**：哪些意外入口、冲突、揭示、代价或意象进入本章；
- **Agent 系统负责在约束下探索和执行**：如何组合方向、节拍、场景、审查和草稿。

正式流程按模式分支：

```text
抽出候选卡
    ↓
选择卡片模式
    ├── manual：作者锁定 / 换卡 / 放弃
    └── auto：Supervisor 自动抽取 / 选择 / 锁定本次运行卡组
    ↓
生成 Card Contract
    ↓
一个或多个 Agent 读取同一份 Card Contract
    ↓
作者选择方向并审阅结果
```

正式提供两种卡片模式：

- **手动模式 `manual`（默认）**：作者抽卡并手动锁定、换卡或放弃。只有作者锁定的卡才成为本次运行的 `hard` 约束；Agent 只能推荐，不能代替作者锁卡。
- **自动模式 `auto`**：作者明确选择“自动模式”后，Supervisor/Agent 可以根据章节契约、作者目标和卡牌库自动抽取、选择并锁定本次运行的卡组。作者不必逐张手动选择，但生成前必须能看到卡组、选择理由和重新抽取入口。

自动模式产生的是**运行级 Card Contract**，不是正典事实。它必须记录 `selection_mode=auto`、`selection_actor=supervisor`、选择理由和 fingerprint；章节、契约或正典变化后仍然 stale。草稿应用和正典提交依然需要作者审阅，不能因为自动选卡而绕过 ChangeSet 和 commit gate。

多 Agent 的行为取决于当前模式：

- 手动模式：所有 Agent 读取作者锁定的卡组，不能调用锁卡操作；
- 自动模式：由 Supervisor 统一负责选卡和锁定，其他专业 Agent 不得各自改卡；
- 两种模式都允许 Agent 推荐替代卡组或进行沙盒比较，但候选结果必须回到对应模式的控制入口，不能静默改变正式 Card Contract。

因此，多 Agent 不等于自动选卡；只有用户明确进入自动模式时，Supervisor 才拥有本次运行的选卡权。

## 2. 先把抽卡变成生成契约

当前代码已经能把卡组传给方向生成器，但卡片还没有贯穿大纲、草稿和审计的完整语义。0.2.0 先完成 `Card Contract`，再做聊天和多 Agent。

### 2.1 Card Contract

一次生成运行固定一份卡片快照：

```json
{
  "card_set_id": "card-set-...",
  "selection_mode": "manual",
  "selection_actor": "author",
  "contract_revision": 1,
  "chapter_revision_id": "chapter-revision-...",
  "selected_card_ids": ["card-...", "card-..."],
  "cards": [
    {
      "card_id": "card-...",
      "type": "conflict",
      "instruction": "让角色付出一项关系代价",
      "mode": "hard",
      "status": "active"
    }
  ],
  "fingerprint": "sha256:..."
}
```

卡片状态和含义：

- `hard`：锁定卡，本章必须得到可检查的兑现；
- `soft`：未锁定卡，只提供灵感，不满足不算错误；
- `replaced`：已换卡，本次运行不再使用；
- `stale`：章节、契约、正典或卡组变化后失效。

卡组不能只存在于方向请求。方向、大纲、草稿和审计都要携带同一个 `card_set_id + contract_revision + fingerprint`。

### 2.2 方向输出增加卡片覆盖

每个方向必须说明卡片如何进入故事：

```json
{
  "card_coverage": [
    {
      "card_id": "card-...",
      "covered_by_beats": [1, 3],
      "interpretation": "代价表现为顾宁失去档案线索",
      "risk": "如果第三节删掉，卡片没有兑现"
    }
  ]
}
```

大纲、草稿和审计沿用这个覆盖关系。审计至少区分：已兑现、部分兑现、未兑现、与正典冲突和无法判断。卡片检查不能只依赖模型自报，能确定的部分由规则检查完成。

## 3. 版本拆分

### 3.1 0.2.0：Card Contract 与生成闭环

**目标**：让抽卡不再是生成前的一次性装饰，而成为可追踪的章节约束。

交付：

- 锁卡、换卡、放弃卡的明确语义；
- `Card Contract`、稳定 fingerprint 和 stale 规则；
- 方向、大纲、草稿、审计携带同一份卡片契约；
- 方向结果返回 `card_coverage`；
- 确定性检查卡片是否被兑现，并把结果接入 Problems；
- 右侧增加“AI 协作”紧凑入口：显示当前阶段、卡片模式、卡组和 revision；
- 提供“用这组卡生成方向”“解释这张卡”“换一张卡”等快捷操作；
- 所有快捷操作仍调用现有 durable narrative job，不直接写正文。

0.2.0 不交付：

- 完整聊天记录；
- 自动模式的多 Agent 选卡；
- 任意消息直接生成并覆盖正文；
- 多 Agent、Agent handoff 和动态任务图；
- 把未锁定卡误当成硬约束；
- 让卡片绕过审计、ChangeSet 和正典提交。

**出口条件**：作者可以完成“抽卡 → 锁卡/换卡 → 生成方向 → 选方向 → 生成大纲/草稿 → 检查卡片兑现 → 审阅并应用”的闭环；改章节或卡组后旧结果明确变为 stale。

### 3.2 0.3.0：叙事导演工作区与多轮聊天

**目标**：把自然语言协作接入现有固定流水线，而不是另造一个聊天式写作入口。

交付：

- 将当前 `#director-workspace` 从 dialog 迁移为中央 `director` 文档标签或可停靠工作区；
- 持久化 `ai_thread`、`ai_message`、`chat_run` 和消息来源；
- 每条消息绑定 `project_id`、章节、chapter revision、Card Contract 和 generation session；
- 支持选中文本发送给 AI，并显示使用的 revision 和来源；
- 支持“解释卡片”“修改卡片解释”“重新生成方向”“把方向拆成大纲”等结构化快捷动作；
- 支持显式切换手动/自动卡片模式；自动模式由单一 Story Director 统一抽取并锁定本次运行卡组，作者可查看理由、重抽或中止；
- AI 回复可以包含文本、候选方向、Card Contract 修改建议、proposal 引用和下一步动作；
- 长任务使用 durable job 和事件回放，短回复也要记录输入 fingerprint；
- 聊天可以提出动作，但真正的生成、应用、保存和提交仍由明确按钮完成。

0.3.0 的 Agent 形态：

- 一个 `Story Director`；
- `manual` 模式由作者选卡，`auto` 模式由 Story Director 选卡；模式切换会创建新的 Card Contract revision；
- 方向、出纲、草稿、审计仍是固定的类型化阶段；
- 阶段之间通过 StoryOS 状态传递，不由模型自由决定下一步；
- 聊天 Agent 只使用项目内、当前 revision 可见的只读工具；
- 不做 Agent 对 Agent 自主交接。

**出口条件**：刷新或重启后聊天、任务和阶段状态可恢复；消息不会跨项目或跨 revision 使用；聊天产生的结果只能进入候选、草稿或 proposal。

### 3.3 0.4.0：受控多 Agent 叙事运行

**目标**：在 0.3.0 的单 Agent 基线上，用多个专业视角提高复杂章节的规划和审查质量。

推荐的最小团队：

1. **Supervisor / Producer**：在手动模式读取作者 Card Contract；在自动模式负责抽卡、选卡和锁定 Card Contract，然后把作者目标、卡片和章节契约拆成执行计划；不写正文；
2. **Plot Planner**：提出方向、节拍、冲突和下一钩子；
3. **Canon & Continuity Critic**：检查人物状态、时间、知识边界、关系和伏笔；
4. **Scene/Draft Agent**：根据已确认方向和大纲生成场景或草稿；
5. **Thread Critic**：检查伏笔推进、角色弧和章节出口状态。

第一版不让五个 Agent 自由聊天，采用固定图：

```text
Context Builder
    ↓
Supervisor 生成 RunPlan
    ↓
Plot Planner ───────┐
Canon Critic ───────┼─ 并行只读分析
Thread Critic ──────┘
    ↓
Supervisor 汇总冲突和候选方向
    ↓ 作者选择
Scene/Draft Agent
    ↓
确定性审计 + Canon Critic 复核
    ↓ 作者审阅 / Apply / Commit
```

多 Agent 的硬约束：

- 每个 Agent 读取同一个 `project_id + revision snapshot`；
- 所有 handoff 使用类型化 JSON，不传无边界的隐式上下文；
- Agent 工具默认只读，写入只能产生 artifact、Finding 或 pending proposal；
- 手动模式下 Supervisor 不能选卡或锁卡；自动模式下 Supervisor 只能在本次运行的 Card Contract 内选卡，不能修改作者正典卡库；
- Supervisor 不能跳过自动模式的卡组展示、审计和 ChangeSet；
- 每个 Agent 有独立超时、token/费用预算和最大重试次数；
- 某个 Agent 失败、超时或结果未知时，运行要显示部分结果并允许退回 0.3.0 单 Agent 路径；
- 同一个输入必须能通过 fingerprint 找到完整 trace，包含上下文、角色、模型、工具调用和输出；
- 不能为了“并行”把整本书全文复制给每个 Agent。

**出口条件**：在固定中文长篇 fixture 上，多 Agent 相比 0.3.0 单 Agent 基线至少在一个明确指标上有稳定收益，同时没有增加不可接受的错误、成本、延迟和恢复复杂度。没有评测收益时，保留单 Agent 默认路径。

### 3.4 0.5.0：条件性自适应团队

只有 0.4.0 的评测和作者试用证明受控团队有价值，才进入这一版：

- 根据任务类型选择少量专业 Agent，而不是固定启用全部角色；
- 支持重新规划、分支比较和部分结果重跑；
- 支持 Agent 推荐候选卡组并进行沙盒比较；正式卡组是否由作者或 Supervisor 选择，必须遵守当前 `manual`/`auto` 模式；
- 支持不同角色使用不同模型，但仍受项目设置和预算约束；
- 支持更长时间的暂停、恢复和人工插入；
- 可评估把图执行器作为 StoryOS Harness 的适配层接入，但 SQLite 项目状态、revision、正典和恢复点仍由 StoryOS 掌握；
- 允许关闭多 Agent，关闭后必须完整回退到 0.3.0 单 Agent 流程。

0.5.0 仍不做无边界的“Agent swarm”、自动连写整本书或无人工门槛的正典提交。自动模式只自动选择本次运行卡片，不自动提交正文或正典。

## 4. Harness 选择

### 4.1 选择结果

选择 **StoryOS Native Narrative Harness**，而不是把 OpenAI Agents SDK 或 LangGraph 作为核心运行时。

这里的 Harness 指：

```text
运行状态 + 任务恢复 + 工具权限 + 上下文构建
+ handoff 契约 + 预算 + 事件 trace + 作者审批
```

它不是 Provider，也不是某个模型 SDK。

### 4.2 实施方式

沿用并扩展现有边界：

| Harness 部分 | StoryOS 实现 |
|---|---|
| Run | `generation_sessions` / 后续 `agent_runs` |
| Step | durable job + `agent_steps` |
| Context | revision-aware Context Builder + Card Contract |
| Tool policy | 项目隔离的只读工具注册表 |
| Handoff | Pydantic/JSON 类型化 artifact |
| Recovery | Job lease、事件回放、重试、unknown outcome |
| Human gate | 方向选择、草稿审阅、ChangeSet、正典提交 |
| Trace | model call、工具、输入 fingerprint、输出 fingerprint |

0.2.0 和 0.3.0 只需要顺序状态机。0.4.0 在同一 Harness 内增加有限的并行 step 和汇总 step，不改变权威数据源。

### 4.3 外部框架的位置

- **LangGraph**：如果 0.4/0.5 的分支、暂停恢复和并行图维护成本明显超过原生实现，可作为执行图适配器评估；不能接管 StoryOS 的项目状态和正典事务。
- **OpenAI Agents SDK**：可作为某个 Provider/实验 Agent 的调用实现评估，但不作为 StoryIDE 的核心会话、权限和恢复层。
- **LangChain**：不作为基础依赖；当前项目已有 Provider、检索、任务和结构化输出边界，引入其抽象会增加重复层。

## 5. 实施顺序

### C20 — Card Contract

- [ ] 锁定、换卡、放弃卡有稳定状态和测试。
- [ ] 方向、大纲、草稿、审计使用同一卡组 fingerprint。
- [ ] 方向返回卡片覆盖关系。
- [ ] 卡片未兑现、冲突、stale 和无法判断有不同状态。
- [ ] 修改章节、契约、正典或卡组后下游结果失效。

### C30 — AI 协作工作区

- [ ] 右侧只有紧凑入口，完整聊天进入中央 director 标签。
- [ ] 消息、任务、artifact 和 proposal 可恢复、可追溯。
- [ ] 选中文本、当前章节、卡组和 revision 显式展示。
- [ ] 聊天动作不会绕过 durable job、审计和作者确认。

### C40 — 受控多 Agent

- [ ] `AgentRun`、`AgentStep`、角色、handoff 和 trace 有数据契约。
- [ ] Supervisor、规划、正典审查和线程审查可以在同一快照上运行。
- [ ] 手动模式读取作者锁定的 Card Contract；自动模式由 Supervisor 生成运行级 Card Contract，模式和选卡责任可追溯。
- [ ] 推荐卡组和沙盒卡组不能在未经过当前模式控制入口时改变正式 Card Contract。
- [ ] 失败、超时、取消、unknown outcome 和部分结果可恢复。
- [ ] Scene/Draft Agent 只能生成 staged artifact，不能直接保存正文。
- [ ] 单 Agent 回退路径始终可用。

### C50 — 质量门槛

- [ ] 使用小型、中型和长篇中文 fixture 对比单 Agent / 多 Agent。
- [ ] 记录质量、硬错误、成本、延迟、重试率和作者修改量。
- [ ] 没有可重复收益时，不默认启用多 Agent。

## 6. 非目标

- 不做多 Agent 自由群聊；
- 不让模型决定是否提交正典；
- 不为每条聊天消息自动触发完整章节生成；
- 不把聊天历史当成未经筛选的正典记忆；
- 不让 Agent 直接执行任意 SQL、文件写入或跨项目查询；
- 不用 Agent 数量替代上下文质量、Card Contract、Story Test 和证据链；
- 不因为采用多 Agent 就取消单 Agent、离线和 Provider unavailable 回退路径。
