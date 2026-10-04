# 剩余故事资料类型专属模型设计

## 背景与目标

当前故事资料详情共用同一外壳和名称/简介编辑器。人物与世界规则已经分别有结构化档案；其余资料仍主要依赖通用简介、关系、章节、事实、时点和知情区块，导致世界、组织、势力、地点、术语和物件没有体现各自的写作任务。后端持久类型有 13 个 ID，其中地点/位置、物件/道具语义重复；事件、故事线、事实已经有各自的专用记录模型。

本设计为尚未专门改造的资料类型建立有边界的作者档案，同时收敛新建入口的重复类型。名称与简介仍是通用实体字段；只有确有领域含义的设定进入该类型专属 profile。详情页保留共同壳层，领域字段、校验、持久化、Markdown 映射和编辑交互由各自模块负责。

## 类型逐项决策

| 当前 kind | 处理 | 作者看到的专属内容 | 与其他资料/记录的边界 |
| --- | --- | --- | --- |
| world | 新增世界档案 | 时代背景、地理格局、文明与社会 | summary 仍是总体简介；规则正文和所属世界绑定继续由 world_rule 维护。世界档案使用独立 `世界资料.md` 文档模块；现有 `世界.md` 保留给 world_rule 及原世界规则同步 |
| character | 跳过 | 已有六项人物档案 | 本计划不改人物字段、校验或布局 |
| organization | 新增组织档案 | 宗旨、组织结构、运作方式 | 正式层级放在组织档案；成员、总部和隶属仍用资料关系，不复制 ID 列表 |
| faction | 新增势力档案 | 立场与主张、目标、影响范围、行动方式 | 势力可松散或非正式，不要求有组织层级；盟友/对手和成员关系用关系记录 |
| place | 新增地点档案，作为唯一新建地点类型 | 地点类别、环境、显著特征、进入限制 | 所属世界/上级地点以现有语义关系表达，不增第二套归属系统 |
| location | 兼容别名 | 既有记录复用 place 档案编辑器 | 保留原 kind、ID、链接与关系；新建选择器不再提供 location，不自动重分类 |
| term | 新增术语档案 | 术语别名、所属领域、用法说明/易混淆概念 | summary 表示词条释义；“术语别名”与实体通用别名字段分开；首次出现引用已有时点/章节，不另存一条手写时间线 |
| world_rule | 跳过 | 已有简介、规则设定和所属世界专用模块 | 本计划不改规则字段、归属和页面适用区块 |
| object | 新增物件档案，作为唯一新建物件类型 | 类别、外观与材质、作用、限制与代价 | 持有人、转移、损坏和出现位置由关系、事件和证据记录 |
| item | 兼容别名 | 既有记录复用 object 档案编辑器 | 保留旧 kind 与身份；新建选择器不再提供 item，不自动重分类 |
| event | 转到专用事件记录 | 继续使用 story_events 的事件标题、简介、故事位置、计划/已发生、证据和 Story Commit | 新事件只从现有 StoryEventsPanel 创建；旧 event 实体保留可读，不按名称自动匹配或迁移 |
| thread | 专用故事线记录的旧兼容 kind | 新建和编辑走既有 story thread/节点工作流 | 新实体选择器隐藏 thread；旧实体保留可读和原 ID，不与同名故事线自动合并 |
| fact | 专用事实记录的旧兼容 kind | 新建和编辑走既有 story fact 工作流 | 新实体选择器隐藏 fact；旧实体保留可读和原 ID，不与同名事实自动合并 |

因此 13 个存储 kind 仍全部可识别；character/world_rule 维持既有专用体验；location/place 与 item/object 各自归并到一个新建入口；event/thread/fact 回到既有专用记录入口。需要 profile 的新实体类型为 world、organization、faction、place、term、object 六种。

## 档案字段与编辑体验

event/thread/fact 的旧实体详情显示兼容提示，继续保留名称与 summary 的既有读写；不提供其专用结构字段，也不把旧值写入专用记录。它们仍可被作者显式删除。

- 六种 profile 的字段均为可空；每个多行文本字段最多 2,000 个字符。缺省 profile 不创建空行，全部清空后删除 profile 行。术语别名最多 50 条、每条最多 160 个字符；保存时去除首尾空白并按大小写折叠去重，Markdown 使用独立“术语别名”标签，与实体字段“别名”保持区分；验证失败要指出对应字段。
- 名称和 summary 沿用当前实体字段及其既有编辑/修订行为。summary 不复制到 profile 的“简介”字段；profile 不反向拼接 summary。
- 新建仍保持轻量，只要求类型、名称和可选简介。保存实体后，在详情页按 kind 呈现对应档案编辑器；不把六种表单塞进 EntityCreatePanel。
- 共用壳层只负责标题、简介、保存状态、来源和返回操作。profile 编辑器拥有自己的加载、草稿、保存、冲突、未知结果核对和空状态。
- 通用草稿 helper、profile HTTP transport 和纯表单状态机只处理字段映射/请求/交互机制；各领域目录仍拥有独立字段和 endpoint adapter，共用层不得根据 kind 混合资料语义。
- 类型选择器只列可新建的规范类型；对事件、故事线和事实给出专用入口提示。地点、物件的旧别名不再重复显示。关系类型管理只允许作者给规范类型设端点限制，但既有别名端点和关系仍可读取。
- 按内容相关性配置详情区块：world、organization、faction、place 和 object 显示关系、事实、事件和依据；term 聚焦释义、别名及来源引用。人物认知不作为关联资料的通用默认区块；place 保留专属的“人物对地点的认知”摘要，因为它记录角色知道某地点什么，不代表地点拥有 POV。具体可见性由只读的类型展示策略决定，不在 EntityDetailPanel 内写分散的 kind 条件。

## 领域与模块边界

| Owner | 唯一职责 | 允许的连接方式 |
| --- | --- | --- |
| story_entity_kind_catalog | 说明持久 kind、中文名、规范 kind、是否允许通用新建及专用入口 | 不拥有实体 CRUD；Story API 与前端类型选择器消费其投影 |
| 每个 kind 的 profile rules | 本 kind 字段名、形状、长度和别名规范化 | 纯验证，不读 SQLite、不处理 HTTP/Markdown |
| 每个 kind 的 profile repository | 本 kind profile 的项目隔离读写、事务和实体 revision CAS | 不处理请求/响应、Markdown 文本或 React 状态 |
| 每个 kind 的 Markdown mapper/sync | 本 kind 稳定字段名、解析/格式化和 linked-source CAS | mapper 纯映射；sync 协调来源指纹、写入回执和结果未知核对 |
| story schema 扩展入口 | 只注册幂等 DDL、约束和版本升级 | 不承担领域 CRUD 或字段校验 |
| Story HTTP profile router | DTO 校验、当前 project_id、领域服务委托和错误码映射 | 不放 SQL、Markdown 解析或资料类型业务规则 |
| 各 kind 前端 profile editor/service | 单 kind API、编辑状态、字段控件和错误/冲突反馈 | 每类资料一个 feature 与 service owner；不将多种 schema 合并到通用大表单 |
| entity presentation policy | 详情中哪些共用区块对哪些 kind 有意义 | 纯展示策略；不持有 profile 数据或写入能力 |
| EntityDetailPanel / StoryPanel | 按策略挂载独立区块、转交回调和导航 | 不含字段定义、领域校验、序列化、持久化或 API 规则 |

profile 不使用 metadata 充当领域数据库，也不建立一个包含六种条件分支的万能 repository。可共享的仅限低层项目上下文、CAS helper、通用文本控件和详情页布局。

### 世界与世界规则的文档边界

现有 `世界.md` 的解析/同步将其条目解释为 `world_rule`，因此 `world` 档案不得复用该同步模块或在同一模块加入世界专属字段。新增独立文档模块 `world_profiles`（文件 `世界资料.md`、独立解析/同步入口）；`world_rule` 继续使用既有 `world` 文档模块和 `世界.md`。通用记录同步只能按实体 kind 委托到对应领域 mapper/sync，不负责解释双方字段。既有 `世界.md` 内容与同步语义保持不变。

## 数据兼容与安全约束

1. 所有新表增量、幂等升级；表以 project_id 和 entity_id 隔离，并绑定到对应规范 kind 或经明确批准的 location/item 兼容 alias。
2. 不更改旧 entity ID、kind、关系 ID、Markdown 原文或同名记录；不根据名称猜测 event/fact/thread 的 canonical ID。
3. location 继续读取/编辑其旧实体；该实体的 place profile 以原 entity ID 保存。item 同理映射 object profile。迁移为新 kind 不在本次范围。
4. story_events、facts 和 threads 是 event/fact/thread 的专用记录来源。旧实体不从专用记录自动导入，也不反向迁移；通用 HTTP 新建须拒绝这些 kind，现有读路径继续可用。
5. 每次 profile 写入校验服务端项目、实体 kind 和 expected revision；并发冲突明确返回，传输后结果未知时先读取核对，不自动重试。
6. Markdown mapper 只增删本类型受管字段，不覆盖 summary、未知键和作者手写段落；无链接来源时不伪造同步成功。新数据均保持作者明确保存。
7. 章节正文、已有关系/事实/事件和媒体资源不因 profile 清理或 alias 归并而删除；实体 tombstone 必须快照并恢复对应 profile 行，即便恢复用的旧 Markdown 未包含 profile 字段。

## 不在本期范围

- 修改 character、world_rule 或关系类型目录功能。
- 自动把 location 改成 place、item 改成 object，或把旧 event/thread/fact 转成专用记录。
- 新增世界/地点树、库存实例系统、组织成员/职位子系统、自动抽取、AI 填写或自动确认。
- 重做整页视觉样式、实体删除策略、故事时点语义或 Markdown 全量格式。

## 验收条件

1. 类型目录准确表达 13 个持久 kind、6 个 profile owner、两个 alias 和三个专用记录入口；新建 API 与前端选项一致，规范类型显示中文名。
2. 六种 profile 各有独立字段、rules/repository/Markdown sync/frontend editor owner；跨类型字段不能写入，跨项目访问拒绝。
3. 每种表单可加载、编辑、保存、刷新恢复、清空；超长输入、错误实体种类、陈旧 revision、Markdown 源冲突和未知写入结果均有可理解处理。
4. alias 的旧实体可读写自己的对应档案；不修改 kind/ID；创建流程只显示 place/object。
5. event/thread/fact 的专用入口仍可用；generic API 拒绝新建这三种 kind；历史实体的 ID、内容、引用保持可读且不自动合并。
6. 展示策略对每个 kind 均有测试，避免把世界规则现有专属行为改回通用模板；人物和世界规则的既有体验与 API 不回退。
7. 窄屏与宽屏详情无横向溢出；键盘操作、可见标签、加载/保存/失败/冲突状态完整。
8. 相关后端/前端聚焦测试、typecheck、production build 通过；仓库规定的测试若遇环境阻塞，记录精确命令和错误，不宣称通过。
