# StoryIDE 0.3.0 计划：Story Language Service 与语义编辑器

- 日期：2026-09-07；实施基线更新：2026-09-08
- 状态：0.3.0 实施中（alpha 协议层）；完整语义编辑器尚未完成
- 版本号：0.3.0
- 版本定位：编辑器和语义能力大改，不是 0.2.0 的小修补
- 前置路线：[`0.2.0 / 0.3.0 发布路线图`](./2026-09-07-release-roadmap-0.2.0-0.3.0.md)
- 前置计划：[`故事设定与关系智能闭环`](./2026-09-07-story-settings-relationship-intelligence-plan.md)
- UI 基线：[`Obsidian + IDE 工作台 UI 设计`](../specs/2026-09-07-obsidian-inspired-workspace-ui-design.md)

## 0.1 当前实现基线（2026-09-08）

当前 0.3.0 不从空白编辑器开始，而是建立在已验证的 0.2.0 工作区之上：

- `DocumentRef` 为章节、故事设定、图谱、诊断、Story Control、导演和实体保留
  独立标签身份；辅助菜单在左侧 MOC 资源树内，切换资源不会离开工作区。
- `EditorDocumentStore` 按文档保存独立 snapshot、committed snapshot、source
  revision、dirty/saving/error 和 selection/scroll；旧章节的保存回调不能清空
  新章节草稿。
- `createTextEditorAdapter` 负责 native `textarea` 的输入、选择、滚动、粘贴、
  composition/IME 和写入，后续 overlay 或其他内核只能通过这个边界接入。
- `story-language-service.js` 已实现第一版纯函数解析：输入真实 `/api/state`
  提供的项目实体目录和当前正文，识别 Markdown headings、显式
  `[[类型/对象]]`、`[[类型/stable-id|显示名]]`，输出
  `SemanticSnapshot`、references、tokens 和 diagnostics。plain text 同名词不
  自动绑定，跨项目对象不通过解析层泄露。

这只是 SLS-01/SLS-03 的 alpha 基础设施，不是完整 semantic editor：当前还没有
overlay token 渲染、gutter、跳到定义、反向引用、后端全局 Symbol Index、AI 候选
或 ChangeSet 重构应用。后续包仍必须以真实后端 revision 和作者确认边界为准。

## 1. 目标

StoryIDE 的正文不应只是一个普通 `textarea`。当故事规模变大后，人物、地点、派系、道具、事件、伏笔和世界规则在正文中的地位，类似代码中的函数、类、变量、类型和依赖：

- 作者可以看见它们是什么类型；
- 点击可以跳到定义；
- 可以查找全项目引用；
- 重命名和合并可以预览影响并安全应用；
- 关系、时间和知识边界可以在编辑时给出诊断；
- AI 只能提出候选和证据，不能把不确定的识别结果直接写进正典。

这个版本的目标不是“把小说涂成彩色代码”，而是建立一个 **Story Language Service**，再让编辑器以低干扰的方式消费它。

## 2. 与前一版本的依赖

下下版本不能绕过下一版本的基础工作：

1. 所有实体和关联统一使用稳定 ID，而不是名称字符串。
2. `EntityPicker` 已覆盖人物、派系、地点、道具、事件、伏笔、世界规则和其他动态对象。
3. 关系、事实、知识断言、章节 POV、证据和提案的对象引用完成字段审计。
4. 重命名、归档、恢复和跨项目切换已有明确的 stale 规则。
5. 关系词表、世界规则和 AI 分析结果有版本化来源。
6. 正文 revision、canon commit、项目 ID 和分析 fingerprint 可以被解析服务读取。

如果上述依赖没有完成，语义高亮只能制造漂亮但不可靠的假象，不进入实现。

## 2.1 与 AI 叙事协作工作区的边界

0.3.0 除了 Story Language Service，还承接叙事导演的工作区化，但不把正文语义编辑器和多 Agent 编排绑定成一个不可回退的大改动：

- 完整聊天、消息恢复、选中文本上下文和结构化快捷动作在中央 `director` 标签或可停靠工作区中提供；
- 聊天仍由单一 Story Director 驱动，方向、大纲、草稿和审计继续使用固定类型化阶段；
- 提供手动/自动卡片模式：手动模式由作者锁卡，自动模式由 Story Director 统一选卡并创建运行级 Card Contract；
- 聊天生成的结果只能成为候选、草稿或 proposal，不能直接写入正文或正典；
- 语义编辑器的批量修改、重命名和合并预览必须生成 Story Control ChangeSet，不能绕过版本历史直接覆盖工作区；
- 多 Agent 只在 0.4.0 作为独立的受控运行模式评估，不能成为语义编辑器的前置依赖。

详细的 Card Contract、多轮聊天和多 Agent 方案见 [`AI 叙事协作与 Agent 编排路线`](./2026-09-07-ai-narrative-collaboration-roadmap.md)。

## 3. 当前编辑器基线与差距

当前 `frontend/index.html` 使用 `<textarea id="editor">` 作为正文编辑器，
`frontend/editor-session.js` 与 `frontend/editor-document.js` 共同管理
dirty/saving/flush、文档缓存和 view state。这保留了写作稳定性；alpha 解析层已
开始提供显式 StoryLink 结果，但目前仍没有：

- 可渲染到编辑器的语义 token、对象 span 和完整符号索引；
- 已确认引用与候选引用的区分；
- 跳到定义、查找引用和悬停定义卡；
- 关系/事实/知识边界的编辑器级诊断；
- 基于稳定 ID 的安全重命名；
- 解析结果与正文 revision 的绑定。

其中“解析结果与正文 revision 的绑定”已由 alpha `SemanticSnapshot` 开始实现；
alpha 解析结果中的 token 目前只作为协议输出和状态摘要，完整可渲染 token、对象
span 及其余能力仍按 SLS-02 到 SLS-06 推进。

因此实现顺序应是“协议和索引先行，编辑器内核后决定”，而不是直接把 `textarea` 替换成 Monaco/CodeMirror。

## 4. 完整语义对象目录

不是所有对象都应该用同一种高亮。先建立完整目录，再为每一类定义 token、定义位置、引用位置、可跳转动作和诊断规则。

### 4.1 文档结构对象

这些对象构成正文的结构树，类似 IDE 的文件、函数、代码块：

| 对象 | 作用 | 默认表现 |
|---|---|---|
| 项目 / Story Workspace | 所有数据的隔离边界 | 工作区上下文，不在正文中着色 |
| 卷 / 部 / Act | 大型叙事分组 | 大纲节点、面包屑、折叠边界 |
| 章节 | 可保存、审查和提交的正文单元 | 编辑器文档、标签、revision |
| 场景 | 章节内的时空/行动单元 | gutter 锚点、Outline 符号、Story Test 范围 |
| 段落 | 可定位的正文范围 | 诊断和证据的最小锚点 |
| beat / 节拍 | 场景内的叙事动作 | 大纲和剧情卡，不默认给每个词着色 |
| 章节契约 | 目标、禁止事项、POV 和状态约束 | 顶部契约条、诊断来源 |

### 4.2 正典实体

这些对象可以拥有定义文档、别名、属性、引用和关系：

| 对象 | 代码 IDE 类比 | 典型引用 |
|---|---|---|
| 人物 | 函数 / 类 / 符号 | 姓名、别名、身份、代词、人物卡 |
| 派系 / 组织 | 命名空间 / 模块 | 组织名、成员关系、职位、阵营 |
| 地点 | 资源 / 路径 | 地名、别名、空间层级、场景发生地 |
| 道具 / 物件 | 变量 / 资源 | 物件名、持有者、出现和转移 |
| 事件 | 调用 / 事件节点 | 事件名、发生描述、时间线节点 |
| 世界规则 | 类型定义 / 常量 | 魔法规则、制度、物理限制、禁忌 |
| 术语 / 概念 | 类型 / enum 值 | 专有名词、制度名、技术名、文化概念 |

### 4.3 叙事状态对象

这些对象通常不是普通“名字”，但仍然需要符号化和可定位：

| 对象 | 作用 | 编辑器动作 |
|---|---|---|
| 关系 | 人-人、人-派系、派系-派系等边 | 查看关系卡、时间线、证据和冲突 |
| 事实 / 断言 | `subject-predicate-object` 正典陈述 | 跳到来源、查看有效期和状态 |
| 知识断言 | 某人物在某时点知道/相信/否认什么 | 查看 POV 边界和知识来源 |
| 故事线 / 伏笔 | 尚未闭合或正在推进的叙事线程 | 查看推进、引用、测试和未决问题 |
| 线索 / 证据 | 支撑事实、关系或 Finding 的来源 | 跳到章节片段、查看 revision |
| 时间线节点 / 里程碑 | 叙事世界中的时间状态 | 查看前后约束和事件依赖 |
| 目标 / 冲突 / 主题 | 叙事动机和结构约束 | 大纲、场景卡和诊断上下文 |

### 4.4 工作流和工程对象

这些对象用于 IDE 工程闭环，但不应该伪装成正文实体：

- chapter revision、canon commit、checkpoint；
- proposal、ChangeSet、Finding、waiver；
- Story Test、Story Run、AI job、analysis snapshot；
- provider、model、输入 fingerprint、外部来源。

它们在编辑器中显示为徽标、gutter 标记、悬浮详情和底部面板链接，不给正文中的普通词语加实体颜色。

## 5. 语义解析与高亮规则

### 5.1 三种解析状态

#### A. 已确认引用

来源包括作者明确建立的 StoryLink、已确认的对象 span 或结构化设定引用。它们可以：

- 跳到定义；
- 查找引用；
- 显示悬停卡；
- 参与重命名预览；
- 作为关系/事实/知识分析的可靠输入。

#### B. 候选引用

解析器根据名称、别名、上下文和实体类型发现的可能对象。候选引用只能使用低对比度或点划线：

- 必须显示“待确认”；
- 可以一键选择正确对象或创建新对象；
- 不能自动写入正文链接；
- 不能自动进入正典、关系或 AI 分析的确定输入。

#### C. 歧义、失效和冲突引用

包括同名多对象、归档对象、跨项目对象、revision 不匹配、类型不兼容和已删除对象。显示诊断标记，并提供：

- 选择正确对象；
- 查看候选对象差异；
- 解除引用；
- 创建显式迁移 ChangeSet；
- 查看证据和失效原因。

### 5.2 不采用纯字符串替换

不能把正文里出现“顾宁”三个字的地方全部染成人物色。解析必须结合：

- `project_id` 和当前 Story Workspace；
- 稳定 entity ID、别名和类型；
- 当前章节、场景、POV 和附近上下文；
- 作者已确认的 span；
- revision、canon commit 和归档状态；
- 关系、知识断言和来源证据。

同名对象必须允许并存。没有足够证据时，宁可显示候选或歧义，也不要自动绑定错误人物。

### 5.3 视觉 token 体系

默认使用低饱和色和细下划线，不让正文变成彩色代码墙：

| token | 默认色相 | 表现 |
|---|---|---|
| `story.character` | 紫色 | 人物名称细下划线/悬停卡 |
| `story.faction` | 蓝色 | 派系/组织低饱和标记 |
| `story.location` | 绿色 | 地点和空间路径标记 |
| `story.item` | 琥珀色 | 道具和物件细标记 |
| `story.event` | 橙色 | 事件/时间线徽标 |
| `story.thread` | 粉紫色 | 伏笔/故事线状态标记 |
| `story.rule` | 青绿色 | 世界规则/术语引用 |
| `story.relation` | 不单独染正文 | 关系词、对象间连接、gutter 标记 |
| `story.evidence` | 灰橙色 | 来源徽标和证据入口 |
| `story.candidate` | 低对比度点划线 | 未确认候选 |
| `story.error/warning/stale` | 诊断 token | 与对象类型颜色分离，不能只依赖颜色 |

专注模式可以关闭全部语义颜色，只保留诊断和当前对象；高对比度模式必须使用图标、边框或文字标签补充颜色含义。

### 5.4 关系的编辑器表现

关系不是一条需要把整句话涂色的“边”。例如：

```text
顾宁是沈遥的妻子，但在第三章两人已经分居。
```

建议表现为：

- `顾宁`、`沈遥` 各自成为可跳转人物引用；
- “妻子”是关系候选/已确认关系类型，悬停可查看关系 ID、有效期和证据；
- “第三章”提供时间范围入口；
- gutter 显示关系冲突或证据不足标记；
- 关系面板显示 `spouse` 与 `separated` 的时间区间，而不是把两者压成一个当前值。

恋爱、夫妻、订婚、前任、秘密关系等可以在不同时间区间并存；默认不硬编码现实世界的单偶规则，规则由故事设定决定，分析结果标注为“与世界规则一致/冲突/证据不足/无法判断”。

## 6. Story Language Service 架构

### 6.1 子系统

```text
正文 revision / 设定 revision / canon commit
                │
                ▼
        Incremental Parser
   Markdown · 场景 · 段落 · 显式 StoryLink
                │
                ▼
          Symbol Resolver
  ID · 别名 · 类型 · 上下文 · POV · revision
                │
        ┌───────┴────────┐
        ▼                ▼
 Semantic Token Index   Diagnostic Engine
        │                │
        ▼                ▼
 Editor Adapter      Problems / Story Test
        │                │
        └───────┬────────┘
                ▼
       Hover / Definition / References / Refactor
```

### 6.2 结果必须带版本指纹

每次解析、诊断和 AI 候选都要记录：

```ts
type SemanticSnapshot = {
  projectId: string;
  documentId: string;
  documentRevision: string;
  canonCommitId: string;
  symbolIndexVersion: string;
  rulesVersion: string;
  inputFingerprint: string;
};
```

正文、设定或正典变化后，旧 token/诊断/候选必须显示 `stale`，不能继续作为重命名或提交依据。

### 6.3 建议 API 协议

```text
GET /api/v1/symbols?project_id=&document_id=&revision=
GET /api/v1/semantic-tokens?document_id=&revision=
GET /api/v1/diagnostics?document_id=&revision=
GET /api/v1/references/{entity_id}?project_id=&revision=
POST /api/v1/resolve-mention
POST /api/v1/refactors/preview
POST /api/v1/refactors/apply
```

API 只返回当前项目可见对象；任何 `apply` 都生成 ChangeSet，并要求 base revision、预期工作区 revision 和幂等键。

## 7. AI 在语义编辑器中的边界

AI 可以帮助：

- 从正文中提出可能的人物/地点/事件/关系候选；
- 解决别名和代词的候选指代；
- 提出“这句话可能与某条世界规则冲突”；
- 生成关系证据摘要；
- 建议把一段正文绑定到某个故事线。

AI 不可以：

- 自动把每个匹配词变成正典实体；
- 自动创建人物关系或修改夫妻/恋爱状态；
- 用模型判断替代作者确认和来源证据；
- 在编辑器输入时偷偷改写正文；
- 把“无法判断”渲染成红色错误；
- 在 stale 输入上直接应用重构。

所有 AI 结果都进入候选、Finding 或 proposal，并显示模型、输入 revision、证据范围和不确定性。

## 8. 实施阶段

### SLS-00：语义对象与语料审计

- 盘点所有实体、结构对象、关系、事实、证据和工作流对象。
- 建立“定义位置 / 引用位置 / 可跳转动作 / 可重命名 / 诊断规则”矩阵。
- 收集中文人名、别名、同名、代词、派系名、地点名、术语和关系表达语料。
- 明确 Markdown/正文中显式链接的兼容格式和内部稳定 ID 表示。
- 设计大文档、中文输入法、撤销、粘贴、导入和外部修改场景。

出口：没有未分类的可关联对象；同名、别名、关系表达和未知对象都有处理策略。

### SLS-01：Symbol Model 与解析协议（进行中）

- 定义 `Symbol`、`ReferenceSpan`、`SemanticToken`、`Diagnostic`、`SemanticSnapshot`。
- 建立实体定义、正文引用、关系边、证据范围和 revision 的统一坐标系统。
- 解析器先支持标题、场景锚点、显式 StoryLink 和已确认 span；不先做不可控的全自动 NLP。
- 为范围漂移、Unicode、中文标点和多字节光标建立测试。
- 当前已落地 `story-language-service.js` 的 heading/StoryLink 坐标、stable ID、
  类型前缀、项目过滤、同名歧义、归档 stale 和 input fingerprint 测试；下一步
  冻结后端 symbol payload 与共享坐标契约。

### SLS-02：Symbol Index 与 Resolver

- 增量索引章节、场景、段落、实体定义、关系和来源。
- 按 ID、别名、类型、上下文和 POV 解析引用。
- 提供同名候选、类型不兼容、归档和跨项目诊断。
- 结果按 document revision 和 canon commit 缓存，变化后 stale。

### SLS-03：Editor Adapter 与低干扰高亮（基础已开始）

- 在现有 `textarea` 周围先实现可验证的 overlay/adapter 原型。
- 验证输入、滚动、选择、撤销、IME、粘贴和大文本性能。
- 实现 token、hover、gutter、折叠/场景锚点和专注模式。
- 只有 adapter 满足性能和可访问性验收，才评估更换编辑器内核。
- 当前已完成 `EditorDocumentStore` + native text adapter 的输入/保存/selection/
  scroll/IME 边界；overlay、gutter 和 hover 仍必须先做性能 fixture 再进入 UI。

### SLS-04：IDE 导航与安全重构

- 跳到定义、查找引用、悬停卡片、符号大纲。
- 人物/地点/派系/道具/术语重命名预览。
- 关系端点修复、合并实体、迁移别名和批量引用更新。
- 所有修改通过 ChangeSet、作者确认和事务应用。

### SLS-05：诊断、Story Test 与 AI 候选

- 将解析错误、类型不匹配、关系冲突、知识越界和时间矛盾接入 Problems。
- Story Test 可以按章节、场景、人物、关系和故事线运行。
- AI 只生成候选引用、证据摘要和待确认 Finding。
- provider unavailable、失败、取消、unknown outcome 和 stale 全部可见。

### SLS-06：全端验收与主题可访问性

- 浏览器、Tauri 和窄窗口保持语义结果一致。
- 浅色、深色、高对比度、色盲安全和专注模式验收。
- 中文长篇、同名实体、复杂关系、跨时间关系和大章节性能验收。
- 记录是否需要迁移到 Monaco/CodeMirror；没有性能理由不更换内核。

## 9. 优先级

### P0：可理解、可跳转、可诊断

- 已确认实体引用的低干扰语义高亮；
- 符号大纲、跳到定义、查找引用、悬停卡片；
- 未解析、歧义、类型不匹配和 stale 诊断；
- 人物、派系、地点、道具、事件、伏笔、世界规则的统一 token；
- revision/project 隔离和刷新恢复。

### P1：可安全重构和运行

- 全局重命名和合并实体预览；
- 关系边、事实和知识断言的上下文装饰；
- Story Test 与语义诊断联动；
- AI 候选引用和证据审阅；
- 编辑器分屏、Peek 和符号引用面板。

### P2：智能增强

- 代词和隐式提及候选；
- 关系表达抽取和时间线推断；
- 跨章节语义导航和主题/动机分析；
- 可选的插件/扩展协议；
- 大型项目的后台索引和分层缓存优化。

## 10. 验收标准

### 10.1 符号与高亮

- [ ] 已确认的人物、派系、地点、道具、事件、伏笔、世界规则和术语引用能区分类型并跳到定义。
- [ ] 关系不把整段正文染色；关系词、对象端点和 gutter 能显示关系状态与证据入口。
- [ ] 候选引用、已确认引用、歧义引用和失效引用视觉不同。
- [ ] 同名实体可以通过类型、别名、上下文和 ID 正确区分。
- [ ] 专注模式可以关闭实体高亮但保留必要诊断；高对比度模式不依赖颜色表达。

### 10.2 导航与重构

- [ ] 查找某人物时能列出正文、关系、事实、知识、伏笔、报告和提案引用。
- [ ] 重命名预览能列出所有受影响范围；作者取消不会改变正文或正典。
- [ ] 重命名应用后稳定 ID 不变，关系、证据和历史仍指向原对象。
- [ ] stale、跨项目、归档和悬空引用不会静默解析成同名对象。

### 10.3 版本、AI 与工程边界

- [ ] token、诊断、候选和重构预览绑定 document revision、canon commit 和 input fingerprint。
- [ ] 正文修改后旧语义结果变成 stale，不允许直接应用。
- [ ] AI 候选必须有来源、范围、模型、置信/不确定性和作者确认入口。
- [ ] provider unavailable、失败、取消和 unknown outcome 有明确状态。
- [ ] 任何语义高亮或 AI 分析都不能自动创建正典实体、关系或事实。

### 10.4 编辑器可靠性

- [ ] 中文输入法、撤销/重做、粘贴、滚动、选择和保存不被 overlay 破坏。
- [ ] 大章节增量解析不会在输入时阻塞正文；解析失败不影响继续写作。
- [ ] 浏览器/Tauri 同一 revision 得到一致的 token、诊断和跳转结果。
- [ ] 单元、API、浏览器和长篇 fixture 覆盖人-人、人-派系、派系-派系及其他实体类型。

## 11. 非目标

- 不把小说正文变成通用编程语言；
- 不要求作者给每个自然语言提及手写标记；
- 不在第一阶段实现完整自然语言理解或自动构建全书知识图谱；
- 不把 AI 置信度当作正典事实；
- 不因为“像 IDE”就强行引入终端、编译器、插件市场或代码调试器；
- 不在没有稳定对象 ID 和字段审计前直接替换编辑器内核。

## 12. 完成定义

下下版本只有同时满足以下条件才算完成：

1. 语义对象目录、ID、引用和关系契约已冻结；
2. 解析服务能在当前 revision 上稳定返回符号、引用、token 和诊断；
3. 作者可以从正文跳到定义、查引用和预览重命名；
4. 所有自动识别都可审阅、撤销和追溯；
5. 大文本、中文输入法、窄窗口、主题和专注模式通过验收；
6. 没有任何静默写入正典或跨项目引用；
7. 是否替换 `textarea` 由性能和可靠性证据决定，而不是由视觉偏好决定。
