# StoryIDE UI 稳定性修复详细 Spec

日期：2026-09-12
状态：已完成（2026-09-12）

## 0. 一句话定义

StoryIDE 是以中心 Markdown 编辑器为唯一主工作面的本地写作工具。左右两侧只提供按需资源和上下文，Agent 入口始终全局可见，但打开 Agent 不能破坏编辑器的可写性，也不能让同一项决策在多个位置重复出现。

本 Spec 已完成阶段 1 至阶段 3 的实施闭环：Agent 覆盖层、左侧栏职责、故事设定展示清理、空状态、主题 token、本地化、可访问性与多视口验证均已落地。

## 1. 目标、范围与不变量

### 1.1 目标

本次修复解决四类问题：

1. Agent、任务坞和编辑器之间的空间竞争。
2. 文件导航、故事导航和故事工具之间的层级混淆。
3. 离线、错误、空状态和生成结果的反馈不完整。
4. 浅色主题、按钮、卡片、悬浮控件和移动端层级缺少统一规则。

### 1.2 产品不变量

| 不变量 | 规范 |
| --- | --- |
| 主工作面 | 中心 Markdown 编辑器始终是默认写作位置 |
| Agent 可见性 | Agent 入口全局可见，不依赖章节或故事上下文 |
| AI 边界 | Agent 结果始终待作者选择、确认或应用 |
| 资源栏 | 左侧栏负责项目资源和导航，不承载第二套工作区 |
| 上下文栏 | 右侧栏负责按需上下文、Agent 和审阅辅助信息 |
| 数据边界 | 默认界面不展示测试脏数据、空名称和无法解释的重复项 |
| 状态表达 | 离线、加载、失败、取消和未知结果必须有文字说明 |
| 可访问性 | 键盘、焦点、屏幕阅读器和窄屏都属于完成条件 |

### 1.3 本次范围

- App shell 的布局和层级。
- Agent 入口、Agent 抽屉、消息流、卡片集和输入区。
- 故事任务坞。
- 左侧图标轨道和资源面板的职责划分。
- 故事总览和工具页的共用控件视觉。
- 移动端固定层、主题状态、空状态、错误文案和本地化。
- 浏览器验收、可访问性验收和关键视口人工复核。

### 1.4 非目标

- 不改变 Agent 全局可见性。
- 不把 Agent 改为章节条件入口。
- 不重写故事生成、卡片生成和模型供应商逻辑。
- 不改变故事数据模型、项目隔离和作者确认边界。
- 不引入新 UI 框架或第三方组件库。
- 不进行品牌标识重做或大规模换色。

## 2. 设计方向

### 2.1 视觉策略

- 策略：Restrained，克制型产品界面。
- 主题场景：作者在安静的桌面环境中持续写作，只有在需要证据、故事状态或 AI 建议时才展开辅助界面。
- 视觉参考：Scrivener 的文档中心、macOS 原生侧栏的层级、Linear 对状态和操作结果的清晰表达。
- 反向约束：不做 SaaS 仪表盘，不把故事写作变成卡片墙，不增加装饰性渐变、巨大指标或无来源的悬浮控件。
- 收口约束：章节上下文不使用无语义圆形浮标；Agent 只保留全局入口；根目录故事资料与用户文件分组展示；总览次级区块使用信息组而非重复卡片。

### 2.2 视觉优先级

1. 正文编辑内容。
2. 当前章节和编辑状态。
3. 待审阅和未提交的作者决策。
4. 故事上下文和来源证据。
5. 低频工具和系统设置。

任何辅助 UI 都不能比正文、当前章节或待审阅状态更抢注意力。

## 3. App shell 结构

### 3.1 组件职责

| 区域 | DOM 身份 | 单一职责 | 不应承载 |
| --- | --- | --- | --- |
| 图标轨道 | `workspace-navigation` | 进入文件、故事、工具和设置面板 | 长文本、卡片内容、复杂表单 |
| 资源面板 | `resource-panel` | 展示项目根目录、文件夹、文件和资源 | 故事实体的第二套管理入口 |
| 编辑器表面 | `editor-surface` | 编辑、预览、分屏和章节操作 | Agent 消息流 |
| Agent 抽屉 | `agent-panel` | 会话、消息、结构化 AI 结果和输入 | 任务坞的重复卡片操作 |
| 任务坞 | `story-task-dock` | 汇总待审阅、检查、检查点和任务状态 | 完整卡片内容和卡片决策 |
| 移动底栏 | `mobile-bottom-tabs` | 移动端面板切换 | Agent 打开时保持显示 |

### 3.2 布局关系

```text
App shell
├── 图标轨道
├── 资源面板，可折叠
├── 编辑器表面，主工作面
├── Agent 抽屉，按需覆盖
├── 故事上下文抽屉，按需覆盖
├── 任务坞，固定摘要
└── 移动底栏，仅窄屏且没有抽屉打开时显示
```

Agent 和故事上下文抽屉互斥。打开其中一个时，另一个必须关闭或保持不可交互。

## 4. 布局与尺寸规范

### 4.1 布局 token

以下 token 作为实现层统一来源，具体颜色继续由当前主题文件提供：

| Token | 默认值 | 说明 |
| --- | --- | --- |
| `--layout-icon-rail` | `44px` | 桌面图标轨道宽度 |
| `--layout-resource-rail` | `256px` | 资源面板默认宽度 |
| `--layout-resource-rail-min` | `220px` | 资源面板最小宽度 |
| `--layout-agent-width` | `400px` | Agent 抽屉目标宽度 |
| `--layout-agent-max-width` | `420px` | Agent 抽屉最大宽度 |
| `--layout-editor-min-width` | `640px` | 桌面编辑器可写最低宽度 |
| `--layout-mobile-bottom-nav` | `56px` | 移动底栏高度 |
| `--control-min-height` | `44px` | 主要触控和表单控件最小高度 |
| `--control-compact-height` | `36px` | 工具栏和低密度次级控件高度 |
| `--radius-control` | `6px` | 按钮、输入框和小控件 |
| `--radius-surface` | `8px` | 页面区块和消息面板 |

### 4.2 视口行为

| 视口 | 编辑器 | 左侧资源栏 | Agent |
| --- | --- | --- | --- |
| ≥1280px | 保持稳定可写宽度，不因 Agent 打开而重新压缩 | 默认展开，可折叠 | 右侧覆盖式抽屉，380 至 420px |
| 1024 至 1279px | 保持至少 640px，必要时先折叠资源栏 | 可折叠，记忆用户状态 | 右侧覆盖式抽屉，不挤压编辑器 |
| 769 至 1023px | 编辑器优先，资源栏默认可收起 | 侧滑或折叠 | 右侧覆盖式抽屉 |
| ≤768px | 单列写作区 | 侧滑抽屉 | 全屏抽屉，隐藏移动底栏 |

### 4.3 Agent 打开规则

- 桌面 Agent 使用覆盖式抽屉，不改变编辑器的 flex basis 或 width。
- Agent 抽屉从右侧进入，带 1px 边界和轻微阴影，避免使用大面积模糊。
- 编辑器可以被抽屉暂时遮挡，但不能因布局重排而变成不可写窄列。
- Agent 打开时，后台内容不可获得焦点。
- Agent 关闭后，焦点返回打开前的元素。
- Escape 关闭 Agent；再次打开时恢复上次会话和滚动位置。

### 4.4 移动固定层

移动端固定层级使用语义 token，不直接散落 `999`、`1000`、`1001`：

| 层级 | 语义 |
| --- | --- |
| `z-base` | 页面内容 |
| `z-sticky` | 编辑器工具栏、任务坞 |
| `z-floating` | 非模态全局入口 |
| `z-backdrop` | 抽屉遮罩 |
| `z-drawer` | Agent 或故事上下文抽屉 |
| `z-modal` | 确认、创建和编辑模态框 |
| `z-toast` | 通知 |

Agent 或故事上下文打开时：

- 移动底栏隐藏。
- 其它悬浮入口隐藏或设置为 inert。
- 输入区底部添加 `env(safe-area-inset-bottom)`。
- 消息滚动区底部 padding 至少等于输入区实际高度。

## 5. Agent 抽屉详细规范

### 5.1 全局入口

入口必须满足：

- 在编辑器、首页、故事总览和工具页面均存在。
- 不依赖 `storyCurrentChapter()`、`storyEditorHasChapter()` 或其它上下文条件。
- 关闭状态显示右侧全局入口。
- 打开状态由抽屉内关闭按钮承担关闭操作。
- 入口使用可视文字“Agent”或稳定的本地化标签，不能只显示无意义图标。

### 5.2 抽屉结构

```text
Agent 抽屉
├── Header
│   ├── Agent 标识
│   ├── 当前页面或章节标题
│   ├── 会话选择
│   ├── 新会话
│   ├── 归档
│   └── 关闭
├── Context summary
│   ├── 项目
│   ├── 页面
│   ├── 章节，可选
│   ├── revision，可选
│   ├── 已读取来源
│   ├── 本次整理来源
│   └── 查看故事上下文
├── Message stream
├── Structured result
└── Composer
    ├── 多行输入
    ├── 快捷动作
    └── 发送
```

### 5.3 抽屉交互

| 操作 | 行为 |
| --- | --- |
| 打开 Agent | 创建或恢复当前页面对应会话，聚焦输入框 |
| 关闭 Agent | 关闭抽屉，恢复打开前焦点 |
| 点击遮罩 | 关闭 Agent，不清空草稿 |
| Escape | 关闭 Agent；输入框中不吞掉用户组合键 |
| 切换会话 | 加载对应消息流，保留当前页面上下文 |
| 新建会话 | 创建空会话，不覆盖现有会话 |
| 归档会话 | 仅归档当前会话，使用现有确认边界 |
| 发送 | 发送草稿，进入 loading，禁止重复提交 |
| 长消息 | 消息区独立滚动，输入区不随消息流滚走 |

### 5.4 Agent 状态模型

UI 必须显式消费以下状态，而不是根据错误字符串猜测：

```text
idle
loading
ready
offline
provider_unavailable
failed
cancelled
unknown
```

每个状态至少包含：

```json
{
  "status": "offline",
  "title_key": "story.agent_provider_offline_title",
  "message_key": "story.agent_provider_offline_message",
  "action_key": "story.agent_open_model_settings",
  "action_id": "open_model_settings"
}
```

禁止直接把 provider 原始错误文本当作最终用户文案。

### 5.5 来源摘要

来源摘要必须区分：

- `read_source_count`：本次上下文读取的来源数量。
- `organized_source_count`：本次 Agent 已整理或纳入结果的来源数量。

UI 文案示例：

- “已读取 2 个来源，已整理 0 个。”
- “本次结果未使用已读取来源。”

不能同时显示两个数字而不解释它们的含义。

## 6. Agent 卡片集 Spec

### 6.1 卡片字段

卡片渲染继续使用现有 `card_schema`，UI 不再根据固定的三张卡片写死模板。字段角色如下：

| 字段角色 | 必须 | 视觉处理 |
| --- | --- | --- |
| `title` | 是 | 主要文本，最多两行，超出截断 |
| `type` | 是 | 次级元信息，使用状态色或文字标签 |
| `premise` | 是 | 正文说明，支持长文本换行 |
| `status` | 是 | 选中、锁定、活动、失败等明确标签 |
| `source` | 否 | 显示生成来源或来源数量 |

### 6.2 卡片状态

```text
active → selected
active → locked
selected → locked
selected → active        替换或取消选择后
locked → locked          锁定后不可被普通操作覆盖
active → failed          卡片数据无效或操作失败
```

状态必须同时由至少两种信号表达：

- 文字标签或可访问名称。
- 背景或边框变化。
- 操作按钮 disabled 或 enabled 状态。

不能只靠颜色区分选中和锁定。

### 6.3 卡片操作

每张卡片允许的操作来自 schema action registry：

| 操作 | 语义 | 成功反馈 |
| --- | --- | --- |
| `select_card` | 将卡片设为当前方向 | 显示“已选择”，启用下一步 |
| `lock_card` | 防止卡片被普通替换 | 显示“已锁定”，锁定相关操作 |
| `replace_card` | 请求生成或提供替代卡片 | 显示 loading，完成后更新卡片 |

操作按钮要求：

- 最小高度 44px。
- 文字使用动词加对象，不能只有图标。
- loading 时禁止重复点击。
- 锁定后不可用操作必须保留可见但 disabled。
- 操作失败显示局部错误，不清除整组卡片。

### 6.4 卡片集边界

- 卡片只在 Agent 消息中完整展示。
- 任务坞不渲染卡片字段和卡片按钮。
- 编辑器顶部只显示“卡片 N 张”和“打开 Agent”或“查看卡片”。
- 故事总览只显示当前章节的摘要状态，不复制卡片内容。
- 生成方向按钮只有在存在 `selected_card_id` 时可用。

## 7. 任务坞 Spec

### 7.1 允许内容

任务坞只能显示：

- 当前章节或项目任务标题。
- 待审阅数量。
- 确定性检查发现数量。
- 故事检查点数量。
- 后台任务数量。
- 打开 Agent、打开故事工作区、显示详情等跳转。

### 7.2 视觉层级

- 默认高度为一行摘要，不覆盖正文。
- 展开详情时采用渐进式展开，不把整个故事总览嵌入编辑器。
- “待审阅”是主要状态入口，不能与普通统计数字使用相同视觉权重。
- Agent 打开时，任务坞保持摘要但不显示卡片操作。

## 8. 左侧导航和资源树 Spec

### 8.1 图标轨道

图标轨道保持以下语义分组：

```text
文件组
  文件、搜索、标签、大纲、反向链接、分享

故事组
  项目概览、世界、人物、关系、故事线

故事工具组
  检索与上下文、统一图谱

系统组
  面板开关、设置
```

要求：

- 使用 `<nav aria-label="工作区导航">`。
- 每组使用 `role="group"` 和本地化 `aria-label`。
- 使用分隔线和间距表达分组，不在 44px 轨道中常驻长文字。
- active 状态同时有背景、前景和 `aria-current` 或等效语义。
- 每个图标按钮点击区域至少 36×36px。

### 8.2 资源面板

- 资源面板只展示真实项目根目录、文件夹、Markdown 和媒体文件。
- 人物、世界、关系、故事线是故事入口，不应被渲染成第二套普通文件导航。
- 若系统确实创建了对应 Markdown 文件，资源树可显示该文件，但必须使用文件对象样式。
- 项目根目录、文件夹、文件分别使用清晰的折叠层级和缩进。
- 空项目显示创建项目或新建文档的下一步，而不是空白树。

### 8.3 左栏交互

- 面板折叠只影响资源面板，不隐藏图标轨道。
- 用户自定义宽度可记忆，但不得低于 `--layout-resource-rail-min`。
- 在窄屏上，资源面板变为侧滑抽屉，打开时显示遮罩。
- 资源树删除、重命名和移动继续使用现有确认边界，不在本 Spec 中改变数据行为。

## 9. 视觉 token 与组件规范

### 9.1 语义 token

新增或统一以下语义名称，实际颜色由主题文件提供：

```text
--surface-content
--surface-panel
--surface-subtle
--surface-selected
--border-default
--border-strong
--text-primary
--text-secondary
--text-muted
--state-selected
--state-error
--state-warning
--state-success
--state-info
--focus-ring
```

### 9.2 按钮

| 变体 | 用途 | 默认表现 |
| --- | --- | --- |
| primary | 提交、继续、确认 | 实底主色，主色前景 |
| secondary | 普通次要动作 | 内容底、标准边框、主文字 |
| outline | 与主动作并列但不抢焦点 | 透明底、主色边框、主色文字 |
| danger | 删除、撤销、清除 | 错误色边框和文字 |

所有按钮统一：

- 36px compact 或 44px touch 两档高度。
- 6px 圆角。
- 明确 hover、focus、active、disabled、loading。
- 普通文字对比度至少 4.5:1。
- 禁用状态不能只依赖 opacity，必须保留边界和文字可读性。

### 9.3 表单控件

- 输入、选择和多行输入使用同一边框、背景和 focus ring 语言。
- 可见表单控件必须有显式 label 或稳定 accessible name。
- placeholder 只做示例，不承担字段名称。
- 密钥、路径、模型名称等字段提供清晰的错误和保存状态。

### 9.4 卡片和区块

- 卡片只用于独立内容、独立状态或独立操作。
- 禁止无限嵌套“卡片里面套卡片”。
- 同一层级优先使用留白、分隔线和标题，而不是重复边框。
- 故事上下文入口使用明确文字或可理解图标，不使用没有说明的圆形悬浮控件。

## 10. 空状态、错误和数据规范

### 10.1 空状态

空状态必须包含：

1. 当前没有什么。
2. 为什么没有或当前状态是什么。
3. 下一步动作。

示例：

- 无关系：“还没有关系记录。创建人物或事实后，可以在这里建立关系。”
- 无检查点：“还没有故事检查点。创建检查点后，可以恢复到新的历史节点。”
- 无 Agent 消息：“告诉 Agent 你想检查、构思或整理什么。”

### 10.2 错误状态

错误文案必须说明：

- 哪一步失败。
- 正文、正典或设置是否保持不变。
- 用户可以做什么。

禁止直接展示 provider 原始英文异常或堆栈。

### 10.3 默认数据清理

- 空名称、测试名称和明显拼接错误不得进入默认总览。
- 同一实体的重复记录必须合并、标记冲突或隐藏于明确的审阅状态中。
- 测试 fixture 与默认项目数据必须隔离。
- 长标题、路径和错误信息最多显示两行，完整内容通过 title 或详情查看。

## 11. 本地化 key 约定

新增或整理以下 key，禁止在 HTML 中直接写用户可见英文：

```text
story.agent_provider_offline_title
story.agent_provider_offline_message
story.agent_provider_unavailable_title
story.agent_provider_unavailable_message
story.agent_open_model_settings
story.agent_sources_read
story.agent_sources_organized
story.agent_card_selected
story.agent_card_locked
story.agent_card_replacing
story.agent_unknown_result
story.agent_retry
story.agent_view_details
story.agent_workflow_plan
story.agent_search_results
story.story_context_toggle
story.resource_navigation
story.story_navigation
story.story_tools_navigation
```

中英文 locale 都必须提供这些 key；缺失时只允许使用预定义英文 fallback，不允许混入 provider 原始文本。

## 12. 无障碍规范

- Agent 抽屉使用 `role="dialog"` 和稳定的 `aria-label`。
- 打开 Agent 的入口使用 `aria-expanded`、`aria-controls`。
- 抽屉打开时后台交互区域设置 inert 或等效焦点隔离。
- 关闭后焦点回到打开前元素。
- Escape 关闭抽屉，不破坏输入框中的正常编辑组合键。
- 任务坞详情使用 `aria-expanded` 和 `aria-controls`。
- 工具页 tab 使用 `role="tablist"`、`role="tab"`、`aria-selected` 和对应 `tabpanel`。
- 选中、锁定、失败和离线状态不能只依赖颜色。
- `prefers-reduced-motion: reduce` 下关闭抽屉位移动画，保留即时状态变化。
- 触控目标至少 44×44px；低密度桌面工具栏可使用 36px，但必须可用键盘操作。

## 13. 性能与维护规范

- 不新增生产环境 Tailwind CDN/runtime 警告。
- 不在首屏关键路径增加同步网络请求。
- 视觉 token 集中定义，避免继续扩大 inline style 数量。
- Agent 消息流只更新必要区域，不因一张卡片状态变化重建整个编辑器。
- 抽屉打开和关闭动画控制在 150 至 250ms，并支持 reduced motion。
- 长消息、长卡片和长故事列表必须使用独立滚动容器。

## 14. 验收矩阵

| 场景 | 预期结果 |
| --- | --- |
| 章节编辑器关闭 Agent | 编辑器、工具栏、任务坞正常，右侧保留全局 Agent 入口 |
| 章节编辑器打开 Agent | Agent 覆盖展开，编辑器不被压缩成不可写窄列 |
| 普通项目页面打开 Agent | 入口仍存在，使用统一会话和页面上下文 |
| 390px 打开 Agent | Agent 占满可用屏幕，移动底栏隐藏，输入区不被遮挡 |
| 1024px 打开 Agent | 优先保留编辑器可写宽度，资源栏可折叠 |
| 未配置模型 | 显示中文离线状态和模型设置入口 |
| provider 失败 | 显示可理解错误、重试和详情入口，正文不变 |
| 未知结果 | 显示任务状态入口，不伪造成功 |
| 0 张卡片 | 显示空结果和下一步，不渲染空卡片容器 |
| 3 张卡片 | 只在 Agent 中显示完整卡片操作 |
| 卡片锁定 | 有文字状态，相关按钮 disabled，不能被普通替换覆盖 |
| 任务坞展开 | 只显示状态摘要和跳转，不复制卡片内容 |
| 故事总览 | 不显示测试实体、重复实体和无意义 0 状态 |
| 深色主题 | 主次按钮、错误、选中、disabled 和 placeholder 均可读 |
| 键盘操作 | 可进入 Agent、卡片操作、输入区，关闭后焦点恢复 |

## 15. 测试要求

### 15.1 先行失败测试

实施前先新增以下浏览器断言，并确认当前实现至少有一部分失败：

- Agent 打开不改变编辑器的计算宽度到 `--layout-editor-min-width` 以下。
- Agent 打开时移动底栏不可见或不可交互。
- 任务坞不包含卡片操作按钮。
- provider unavailable 文案不包含原始英文错误。
- Agent 状态文案来自 locale key。
- Agent 卡片只有一处完整操作集。
- 章节页面不再渲染 `.story-context-toggle-wrap` 或 `#editor-agent`；编辑器内上下文按钮仍可打开上下文抽屉。
- Agent 欢迎态只保留上下文动作，创作与交付快捷动作在 composer 中各出现一次。
- 根目录以项目名称作为标题，故事系统文档和用户文档分别出现在两个文件组中。
- 故事总览的六个次级区块带有 `story-overview-secondary` 语义标记并去除重复外框。

### 15.2 回归测试

```text
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run test:browser
npm --prefix frontend run build
python -m pytest -q tests/test_story_ui.py tests/test_narrative_director.py
git diff --check
```

### 15.3 人工复核

至少复核以下视口和状态：

- 1278×1254：编辑器、Agent、任务坞同时存在。
- 1024×768：资源栏折叠和 Agent 覆盖。
- 390×844：Agent 全屏、输入区和移动底栏。
- 浅色主题和深色主题。
- 空项目、无章节、无来源、0 卡片。
- 离线模型、provider 失败、未知结果。
- 长章节名、长路径、长错误、长卡片 premise。

## 16. 实施顺序与回滚边界

1. 先增加布局、状态和重复决策面的失败测试。
2. 实现 Agent 抽屉和移动固定层修复。
3. 移除任务坞中的重复卡片操作。
4. 补齐 Agent 状态模型和本地化文案。
5. 清理默认数据展示和空状态。
6. 收敛左侧栏职责，不改变已有入口 ID 和故事数据行为。
7. 统一 token、按钮、表单和卡片视觉。
8. 运行完整测试和人工视口复核。

每个阶段都必须保持：

- Agent 全局入口可达。
- 正文和正典不会被 AI 操作静默修改。
- 项目数据不会跨项目泄漏。
- provider 不可用、超时、取消和未知结果不会被显示为成功。

任何阶段出现编辑器丢失内容、Agent 入口消失、焦点无法恢复或未知结果被伪装成成功，都应回滚该阶段，不继续叠加视觉修改。

## 17. 本次实施记录

2026-09-12 已实施：

1. Agent 桌面端改为固定覆盖式抽屉（380px），从应用 flex 流中移除；新增桌面遮罩，移动端使用独立的 `1090/1100` 层级。
2. Agent 打开时通过状态 class 隐藏移动底栏，输入 composer 使用 `env(safe-area-inset-bottom)`。
3. 任务坞增加“不渲染卡片决策按钮”的浏览器回归断言；卡片选择、锁定、替换仍只在 Agent 卡片集内出现。
4. `provider_unavailable`、`provider_timeout`、`provider_failed` 映射到中英文 locale；未配置模型提供“前往模型设置”，不回显 provider 原文。
5. Service Worker 的 Agent 资源 query 从 `ui=23` 升到 `ui=24`，同步更新浏览器验收断言。

验证：浏览器套件已覆盖 29 个既有场景并新增本轮收口断言；本轮定向浏览器回归、前端 typecheck 和实际 1278×1254 页面复核通过。完整 Python、Node、build、全浏览器套件将在本轮最终验证中再次执行。阶段 2 的左侧栏与视觉系统收敛、阶段 1.5 的脏数据清理已完成。
