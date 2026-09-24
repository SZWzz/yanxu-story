# StoryIDE 后端完善计划：0.4.0–0.5.0

> 2026-09-21 排期：下一阶段执行 [0.6.0 Python pi-agent-core 重写计划](2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md)，取消旧 0.7.0 Node sidecar 方案。当时允许「B04/B05 照常实施」。
>
> **2026-09-22 作者裁定（覆盖上一行）**：B04-01…09 已由 0.4.0 的 T01–T20 全部吸收并入库（`fb2e21e`）；**B05-01…05 延后、暂不实施**，0.6.0 直接开工。本文件 §5 的 B05 五条保留为待排期设计稿，不是当前任务，不得在 0.6.0 期间夹带实施；§1「当前实施者现在需要做什么」中供 0.6.0 消费的六列交付信息改由 [P01 宿主审计](../../implementation/v0.6.0-p01-host-audit.md) 一次性补齐。

日期：2026-09-20。状态（2026-09-22）：B04 已由 T 任务吸收，B05 延后；以下原基线与首次开工提示词仅作历史参考。执行者：作者后续指定的 Qwen3.8 Flash。
基线：`7f41eff`；后端 `backend.main:app`，旧 frontend 已删除。  
依据：[实测审计记录](../../implementation/backend-0.4.0-0.5.0-audit.md)、[0.4.0 产品与前后端主计划](2026-09-20-storyide-0.4.0-agent-workspace-plan.md)。

## 1. 版本目标与优先级

**0.4.0：让 Agent 主工作区能够安全地读写一本小说。** 修复启动、文件/章节一致性、项目备份隔离、流事件缺口；交付前端所需的基础任务管理、完整文稿管理后端与最小成果应用闭环。

**0.5.0：让同一个后端支持持续创作和更大的项目。** 完善长历史、任务上下文、成果比较、小说检索语义、运行观测、资源治理与升级运维。

0.4.0 是 0.5.0 的前置。备份跨项目、目录外文件进入备份、丢正文、未授权写入、SSE 漏事件与恢复副本自动运行风险不能推迟到 0.5.0。新前端必须依赖的 artifact 最小接口也在 0.4.0；0.5.0 扩展能力不能变成 0.4.0 发布的隐含依赖。

本计划细化并约束主计划的后端部分；布局与前端组件仍以主计划为准。与原 Qwen T01–T20 的关系见 §10，实施者不得另跑一遍同名能力。

## 2. 现状结论

核心领域与 Agent 选定回归 **91 passed**；全量 `--collect-only` 为 **237 collected / 12 errors**，因静态 frontend 缺失。已用临时数据复现以下关键问题，详细证据在审计记录：

| 优先级 | 当前问题 | 0.4.0 处理目标 |
| --- | --- | --- |
| 发布阻塞 | main 导入依赖 frontend 目录存在 | API 生命周期独立于 Web 构建资源 |
| 发布阻塞 | alpha 项目 ZIP 包含 beta DB 记录；符号链接可带入目录外文本 | 只导出当前项目和受验证的项目文件 |
| 发布阻塞 | 普通文件无版本覆盖；章节 adapter 冲突回滚可覆盖并发新稿 | 所有写入入口共用持久化条件写与恢复协议 |
| 发布阻塞 | 移动章节文件后 chapter.note_path 仍为旧值 | 稳定文档身份与原子可恢复的关联更新 |
| 发布阻塞 | SSE 1–500 后直接发 601，遗漏 501–600 | 从 durable log 按连续游标补齐后再推进 |
| 发布阻塞 | 备份恢复保留 Agent queued 可领取工作 | 恢复副本默认停止执行，作者显式恢复 |
| 新产品必需 | 文件管理无软删除/恢复、任务列表无完整 metadata/cursor、无持久成果对象 | 补齐最小可用契约与集成测试 |
| 质量缺口 | uncertain 事实进入该上下文路径后丢失 confidence | 0.4 保留事实状态，0.5 扩展小说时序/视角语义 |

不重建已有 PydanticAI harness、AgentStore、授权分类、项目数据库、故事正典和 provider secrets 存储。

## 3. 必须保持的架构边界

1. 唯一模型工具循环仍是 PydanticAI harness。旧 story_jobs/provider 路径作为兼容调用审计和收敛，新前端不同时接两套执行入口。
2. 新增 `create_app(settings, services)` 便于测试和生命周期管理，公开入口仍为 `backend.main:app`；不引入第二个服务、数据库或消息队列。
3. `project_id` 经服务器显式解析；新接口缺项目直接拒绝，未知/已删项目不得隐式重建。旧默认项目仅留在命名清楚的兼容适配层。
4. 领域函数、Agent 工具、HTTP、MCP 复用相同应用服务；HTTP 不接收模型工具名来直接执行。受控“应用成果”是作者业务动作，也必须走服务端授权和 operation。
5. Markdown 是正文/资料来源，SQLite 保存身份、版本、任务、正典、审计及索引元数据；未来向量索引仅为派生数据。
6. 新增模块依赖优先标准库；不为本轮引入 Redis/Celery、另一 ORM、另一 Agent 框架或全新向量数据库。
7. 文档操作 journal 是持久副作用记录，不是新任务调度器。Agent operation 可关联 document operation ID，任一动作只有一个实际文件写入 owner。
8. 凭据不进项目数据库、备份、工具/事件/日志；浏览器不接收原始模型 history 或隐藏推理。源文档被视为资料，不能赋予其绕过授权的能力。

## 4. 0.4.0 任务分解

以下每项：先写可判别的失败测试并确认失败原因，再实现，再运行相关回归。测试文件中带“新增”的名字是拟产物，不代表当前存在。

### B04-01 启动、资源与测试基线

**范围**：`backend/main.py`、拟新增 `backend/app.py`/`runtime.py` 的最小必要部分、启动测试。不要在第一步移动所有路由。

- 消除缺静态目录导致的导入异常；API 可以启动，Web 未构建时 `/` 明确返回 `503 ui_not_built`，不是虚假成功页面。
- 明确静态构建路径、登录/分享等页面在资源缺失时的行为；health 分离 alive/ready/UI 状态，不将 UI 缺失映射成数据库失败。
- 配置读取与验证可注入；将创建目录/加载插件/startup hook 移到生命周期，测试可以使用临时 vault；不自动把已移走的数据路径替换为空项目。
- 先恢复 Python collection，再记录新的基线；引用已删前端内容的旧 UI/branding 测试进入显式迁移台账，不直接删掉。

**RED/退出**：新增 `tests/test_backend_bootstrap.py` 覆盖无 UI、有构建资源、重复初始化、未知 vault、关闭资源。`pytest --collect-only -q` 无导入错误；不宣称全量已绿。

### B04-02 项目备份隔离与文件边界（立即处理）

**范围**：`story_backup.py`、`story_state.py:backup_to` 的调用边界、备份测试。整 vault 内部灾备与单项目导出语义分开，不把内部 raw backup 直接交给项目导出 API。

- 单项目 ZIP 的 DB 只含该项目允许的数据、必要 schema 和公开元数据；排除其他项目、vault 全局配置、provider secrets。
- 用干净目标 DB 逻辑复制允许的表/行，或等效可证明的隔离方案；不能“整库复制后只 DELETE”就交付，因为空闲页可能保留其他项目文本。
- 每个表记录 export/restore/delete 规则；新增 project-scoped 表未登记时测试失败。现有动态删除扫描继续复用。
- 文档遍历拒绝 symlink、非普通文件及解析后越界；读取时核对实际打开文件，不能只扫描时校验一次。当前回收/内部文件通过受控 manifest 单独纳入，不能笼统打包 `.storyide`。
- ZIP restore 在写盘前限制成员数、单成员/总解压大小、重复成员、路径长度与压缩比，流式复制执行实际字节上限；拒绝危险路径及符号链接属性。

**RED/退出**：将 F02/F03 转为测试；alpha/beta 特征字符串不仅查询不到，也不能出现在导出 DB 的原始字节中；合法项目可 round-trip；恶意 ZIP 无越界与超限落盘。

### B04-03 统一条件写与文件恢复协议

**范围**：`utils.py`、`story_documents.py`、`agent_tools.py` 文件/章节 handlers、notes/chapters HTTP、MCP 写入适配；拟新增 `document_service.py` 与最小 journal 存储。

- 先用现有章节 ID 和路径搭建统一写服务，再由 B04-04 引入普通文档稳定 ID；此阶段不能因等 ID 全部完工而延迟防覆盖。
- 普通文档更新强制基准 fingerprint；章节强制 revision 与磁盘基准一致；新建用 create-only 条件。人工保存、Agent write_file/apply_patch/write_chapter、append、tags 和规则文档同步均纳入。
- 新写接口缺版本返回 `428 precondition_required`。旧读 API 保持；旧写 API 仅允许明确的新建条件，覆盖更新必须带基准。同步更新 MCP 客户端，不用不安全 fallback 假装兼容。
- 不复用请求到达时读取的最新版来替作者补 expected_version，否则 CAS 失去意义。输入不能决定 author/权限，服务端从调用渠道确定。
- 依靠数据库 CAS/lease 防止两个应用写者同时进入发布窗口；文件同目录临时写、flush/fsync、原子替换，记录 durable before/after hash、operation_id、目标身份、lease/fence。
- journal 阶段可采用 prepared → file_published → metadata_committed → done；数据库终态、revision、commit 与完成事件同事务。文件系统与 SQLite 的一致性依靠恢复协议，不声称跨两者天然原子。
- 回滚先证明目标仍为本 operation 的结果；有新版本则保留新稿、保留恢复副本并进入 unknown，禁止无条件 `_restore_content(old)`。
- 正常无副作用的 queued 可重领；有副作用的 running 超时不盲重试。Agent operation 与文件 operation 双向记录，不生成重复 Story Commit。

**RED/退出**：新增 `tests/test_document_writes.py`；F05 故障注入正式化，再加双 store/双进程竞争、写入中断、磁盘错误、重复 request、崩溃切点、人工/Agent/MCP 交叉写入。不丢稿、不覆盖新稿、无旁路章节写入。

### B04-04 文档身份、路径操作、回收与导入

**范围**：拟新增 `document_store.py`、统一文档服务、文件/目录 endpoints、章节关联、分享路径和索引。

- 普通文档增量注册 `document_id`，唯一 `(project_id, normalized_path)`；chapter_id 继续稳定并关联该 ID。支持中文、大小写/Unicode 归一化碰撞的明确冲突规则，不按宿主偶然行为决定。
- 文件及目录 move/rename 使用树 manifest 和前置版本；目标冲突/自身子孙/越界拒绝。同步章节路径、打开文档定位来源、分享路径及索引；文本 wikilink 的改写另走可预览重构，不能悄悄修改正文。
- delete 转为项目回收操作；restore 碰撞时明确拒绝或要求新路径。禁止清空整个项目根、禁止把回收区当普通可写目录；原永久删除入口不得绕过新产品语义。
- MD 批量导入逐项 operation、大小限制与结果；只创建/显式替换，默认不覆盖。导出仅访问项目合法目标。
- 外部移动无法证明身份时显示 missing/needs_relink，不自动以同内容拼接文档身份。

**RED/退出**：新增 `tests/test_document_workspace.py`；F04 → GREEN；目录多层改名、中文文件、跨项目、同名、恢复、局部失败、中断后恢复均有测试。

### B04-05 SSE 连续回放与最小历史读取

**范围**：`agent_service.py:events_stream/_publish`、`agent_store.py` 事件和 timeline 查询、API。

- durable event log 为唯一顺序来源。live queue 只作唤醒提示，或遇到序列缺口时先从 DB 连续补齐；不能直接将 last_sequence 跳到收到的较大值。
- 初始回放循环分页直到追上目标高水位，再消费 live；切换瞬间的新事件仍从 durable cursor 获取，允许去重，不能漏。
- queue full 不静默丢失后继续跃迁 cursor；触发补读或明确重连。慢消费者、跨进程发布都靠持久日志恢复；心跳不写入产品表。
- 对历史 turns 提供 before cursor 与 has_more；现有 events after cursor 保留。返回大小按总字节封顶，长正文通过详情读取。
- 分页 cursor 包含稳定排序键，绑定 project/session，校验非法与跨 session cursor。

**RED/退出**：新增 `tests/test_agent_stream_replay.py`，复现 600+1；测试 >5000 历史、回放期间新事件、queue overflow、断线、重复/乱序提示、旧会话分页；输出序列不缺不重。

### B04-06 基础任务元数据与生命周期围栏

**范围**：`agent_store.py`、`agent_service.py`、`agent_contracts.py`、session endpoints、project deletion、lifespan。

- session 就是任务，不新增 task scheduler。增量 title/archived/version，支持项目内搜索、cursor、重命名 CAS、归档与取消归档；既有 history 与授权字段保持兼容。
- 状态由 turn/attempt/待处理 interaction 投影，不能让 UI 的“已归档”覆盖执行状态。有运行/待审批任务时归档明确拒绝或仅隐藏，契约选定一种并固定为测试；本版建议仅隐藏、运行状态仍可查询。
- 增加服务 shutdown/drain：停止新领取、取消模型流/等待有界收尾、保留 queued、标记无法证明的 running 为 unknown、关闭订阅和资源。已有 harness client close 继续复用，不误认为完全没有关闭逻辑。
- 项目删除先持久标记 deleting 并阻止新提交，撤销运行 lease/等待当前写入安全点，再删除 DB/文件。失败保留可恢复删除 operation，不能先删行后把残留文件当成功。
- 多进程运行未通过完整测试前，0.4.0 发布限定单 Uvicorn worker；数据库仍保留跨实例 CAS，不能拿单 worker 代替文档并发测试。

**RED/退出**：新 `tests/test_agent_session_metadata.py` + lifecycle/project tests；任务 A/B 无混淆；删除时迟到 worker 不重建项目；SIGTERM/关闭后无伪成功与失控新请求。

### B04-07 恢复副本、备份一致性与迁移门禁

**范围**：backup/restore、schema 迁移、Agent recovery、document journal。

- 普通进程重启与从备份恢复是两种事件。备份恢复的 queued 默认加持久 `recovery_required` 围栏，禁止 supervisor 领取；作者显式恢复后才解除。保持原 queued 语义，不把已知未执行工作伪造为已执行未知。
- running 副本转 unknown，清除 worker/lease/token；旧 approvals 过期或重新 preview。恢复过程不发送模型请求。
- 提供恢复 epoch/marker，领取查询必须执行该条件；可在现有 schema 增量添加，不靠 UI 或仅内存标记。
- 备份在受控写入冻结窗口拍摄 DB 与文件，或用文件版本清单复制并复核；counts 从快照 DB 算，哈希对应复制出的快照文件。外部并发变更时明确失败或重试整个快照。
- 新 schema 使用顺序迁移登记；备份 format_version 与数据库 schema_version 分离。支持明确列出的旧版本逐步升级，拒绝未来 schema；校验后才发布到新/空目录。
- 新 doc registry、journal、trash、artifacts、session metadata 均纳入 project export/delete/restore。不得用删除 vault 重建 schema。

**RED/退出**：F07 → GREEN；运行/排队/待审批备份恢复不自行运行，原进程正常重启的安全 queued 仍可继续；旧样本升级、重复迁移、并发备份、损坏包、非空目标拒绝通过。

### B04-08 最小创作成果与作者应用

**范围**：拟新增 `agent_artifacts.py`、store/contracts/facade、授权与文档服务。

- 实现主计划的最小成果对象：草稿/诊断/方案，session/turn、成果版本、目标 ID/基准版本、来源 manifest、正文引用、staged/applied/discarded/superseded 状态。
- 生成过程未结束的内容只可标 incomplete；最终成果、turn 成功与事件一致持久化；独立详情读取不截断成“完整正文”。大正文受明确最大值限制，超限报错而非静默截断后应用。
- 作者可以修订成果并形成新版本；apply 读取服务器保存的实际版本，经过同一授权、operation、目标 CAS 与 Story Commit。ask 只产生一次待批准动作，auto/full 仍不能突破目标范围。
- 未知结果可查 operation 与恢复证据；相同 request_id+同参数返回同一次结果，不同参数同 ID 冲突。取用结果不要求模型再次生成相同文本。
- 不启用旧 draft_candidates 审批队列，不新增第二个 LLM 循环。本版整体成果应用即可；复杂分支/逐块合并在 0.5.0 再评估。

**RED/退出**：新增 `tests/test_agent_artifacts.py`；精修使旧授权失效、目标变化 stale、跨项目拒绝、重复应用单 commit、重启恢复、备份兼容；与前端的“打开成果→改稿→应用”契约可直接联调。

### B04-09 小说上下文最低正确性与发布收口

**范围**：`context_builder.py`、`story_rag.py`、公开 DTO、相关测试及全量门禁。

- 修复 F08：模型实际输入和来源 manifest 同时保留事实 confidence/status/source；不确定资料明确标注，不由检索自动升级成正典。
- 对已有枚举做契约统一，移除无证据的 proposed/confirmed 状态假设；作者明确要求讨论候选时才进入候选通道。
- 保留项目、文档 revision/fingerprint、selected/omitted reason、预算；前端提交的来源 ID 和选段必须重新验证归属、版本与总大小。
- 统一新增 API 的结构化错误；旧 story API 的 `400 + detail` 用兼容映射，不在这一阶段全面更改历史 HTTP 状态。
- 跑 0.4 发布矩阵，更新 capability 清单，让前端准确知道 backend 支持哪些接口。

**RED/退出**：uncertain 事实进入模型时带语义标签；没有可靠来源不能宣称已核实；发布零容忍项关闭，最小三个小说任务可验证。

## 5. 0.5.0 完善范围

### B05-01 长任务与成果管理

- 在 0.4 session/artifact 契约上补任务关联多章/多文件、任务目标与持久摘要、成果版本列表/比较、分批操作的进度与暂停继续。
- “暂停”必须区分安全边界停下与立即取消，不能把无恢复协议的工具调用暂停在任意位置。单章仍是默认写入单位。
- 重试保留来源版本与成本记录，任务清理/归档与历史审计保留策略分开。不得悄悄把已失效成果重新应用。
- 验收：跨会话继续无需重新解释已确认决定；批量任务每项有终态；任一失败可以定位与恢复，不宣称整批原子成功。

### B05-02 小说时间、视角与检索评测

- 以现有 facts/relationships/threads 的字段为基础增加查询语义：章节时点、已发生/未来计划、角色已知/作者全知、候选/正典、事实置信度。
- 有效期使用明确故事时间或章节边界映射；缺时间证据标 unknown，不从章节编号猜日期。
- RAG 先执行项目/正典/时点/视角过滤，再做词法/向量排序；记忆偏好独立于正典，未确认记忆不能当事实。
- 建立固定中文小说样本的 context/eval 数据集：同名人物、别名、否定、回忆、伏笔、未来泄露、跨章矛盾、来源过期。区分检索准确率、约束遵从与作者主观质量。
- 验收：已知未来秘密不提前进入受限 POV；不确定信息带标签；预算截断保持来源可解释。真实模型效果单列，不以 mock 证明文风质量。

### B05-03 调度、资源与可观测性

- 项目/会话并发限额，队列背压，请求/模型/tool 超时与取消链；服务重启和多 worker 的统一 lease fencing。
- 记录 run/turn/attempt/operation 的 trace ID、各阶段耗时、token usage、错误码、恢复次数；费用只是基于明确价格版本的估算，价格未知则不编造金额。
- durable events 保留/压缩规则与 cursor 失效协议；客户端能从 snapshot 重建，不因清理产生不可解释的序列缺口。
- 统一异常脱敏与日志字段，限制上传/上下文/工具/导出总字节；provider/settings 变更使用单一服务器快照，测试中检查秘密哨兵不出现在响应/日志/备份。
- 多 worker 支持只有在恢复、取消、订阅、同项目并发实测后开启；不为追求分布式而增加新基础设施。

### B05-04 API/生命周期与兼容技术债

历史分工（2026-09-22 已延后）：本项与 B05-01…05 一并暂不实施；后续 [0.6.0 Python core 重写](2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md) 复用这些边界，跨领域全局包结构迁移另行排期。交付记录实际依赖与事务归属，不以本项为由提前切换 Agent 引擎。

- 按已稳定领域逐步把 main.py 路由抽成薄 facade（projects/documents/agent/story/settings/backup），保持 `backend.main:app` 导入兼容。
- 迁移旧 narrative/job 路径到清晰的兼容服务，共用 provider/settings 和授权边界；明确弃用清单后再移除，不能直接损坏持久数据。
- 模块初始化迁移集中登记，插件上下文与生命周期按项目绑定；测试两个 app 实例不共享错误的配置/缓存。
- 加 API schema 快照与兼容性测试，版本字段、分页错误、能力协商可预测；规范 OpenAPI 而非依赖前端字符串分析。

### B05-05 升级、交付与运维

- 明确 wheel/源码/Docker 的静态资源和本地数据位置；升级不覆盖 vault、密钥或用户配置。
- 迁移前备份、迁移失败保持旧数据可读、诊断命令只输出脱敏信息；回退代码版本前检测 schema 兼容性，不允许运行旧代码误读新 schema。
- 固定负载评测：1000 文件、长篇章节、多项目、长历史、并发任务；记录设备/数据库大小/请求分位耗时和内存增长。
- 全量回归、Docker build/run、真实 Provider canary、旧版本 fixture 迁移/恢复列为 0.5.0 发布记录。桌面壳、账号协作和云同步仍不在本计划。

## 6. 关键数据与接口契约

以下为拟新增或增量字段，不是现有接口声明。实现前写入一份 contracts 文档并由服务端测试固定。

| 对象 | 必需字段与约束 |
| --- | --- |
| Document | project_id、document_id、normalized_path、kind、fingerprint、version、chapter_id?、deleted_at；ID 稳定，路径唯一 |
| DocumentOperation | operation_id、project_id、request_id、kind、target ID/manifest、参数 hash、before/after hash、phase、lease/fence、错误、恢复证据；唯一幂等键 |
| Session metadata | title、archived_at、metadata_version；与执行状态分离，project_id 不可修改 |
| Artifact | session/turn、kind、artifact_version、target/base version、content ref、manifest、status、applied_operation_id；模型响应与正典分离 |
| Restore boundary | restore epoch、recovery_required、已失效授权/lease 信息；领取工作时强制执行 |
| Source | source_id、document/chapter/revision、content fingerprint、status/confidence、locator、selected/omitted reason；0.5 增时间与视角 |

主计划里拟定的 documents/artifacts/session metadata 路径沿用，避免另起相同语义 API。冻结以下响应原则：

- 新错误形状含 `code/message/retryable/operation_id?`；409 为冲突或 stale，428 为缺前置条件，413 为超限，404 为对象不存在，503 为能力/Provider 不可用。unknown 属持久 operation 状态，可查询，不能只靠 HTTP 500 表达。
- 列表 cursor 稳定且项目隔离，服务端限制 item 数与总字节；长正文有详情读取接口。
- secret 写入只允许配置专用路由，响应永远脱敏；任务提交不接 provider 权威字段。
- change cursor 包含文档 create/update/move/trash/restore；0.4 可采用写后/聚焦刷新，0.5 再扩展持续订阅。

## 7. 执行依赖与任务边界

```text
B04-01 启动
  ├─ B04-02 备份隔离
  ├─ B04-03 条件写 → B04-04 身份与文件操作
  ├─ B04-05 SSE
  └─ B04-06 任务与生命周期
B04-02 + B04-03 + B04-04 + B04-06 → B04-07 恢复与迁移
B04-03 + B04-04 + B04-05 + B04-06 + B04-07 → B04-08 成果闭环
B04-01…08 → B04-09 上下文最低正确性与 0.4 门禁
0.4 门禁通过 → B05-01…05 → 0.5 门禁
```

图中的独立分支表示契约依赖，不是授权多 Agent 并行。Qwen 默认顺序执行，每项可按“一个入口/一个迁移/一个恢复切点”拆小。没有证据时不做大规模重构。

每个小任务交付：允许修改的文件、输入输出契约、至少一个真实 RED 场景、最小实现、focused GREEN、受影响回归、未解决风险、进度更新。原有测试失败先定位，不用跳过、删除断言或虚构成功绕开。

## 8. 验证与发布门禁

### 0.4.0

- collection 无错误；新增启动、备份隔离、文件 CAS、路径关联、恢复围栏、SSE、成果测试通过。
- 全量 Python 回归通过；旧 frontend 结构断言有明确替代行为覆盖，不能由删文件顺带豁免。
- 所有 mutation 入口有 project/version/authorization/operation 对应测试；双进程文件竞争与关键崩溃切点验证。
- 三个临时小说任务：续写本章、局部重写、连续性检查，贯通成果修订与授权提交。至少一次与新前端联调。
- 本机断网/Provider 缺失仍能管理文档；超时/取消/未知结果不伪装成功。
- alpha/beta 导出无交叉数据；恢复副本不自动执行；新旧 schema 样本测试通过。

### 0.5.0

在 0.4 门禁上增加：长历史与事件清理恢复、时间/视角检索评测、并发资源约束、日志脱敏、升级回退策略、持久任务继续与性能报告。启用多 worker 时必须新增对应部署实测，不用单进程测试代替。

### 命令与结果记录

当前可用的独立领域基线命令见审计记录。B04-01 修复后执行：

```bash
.venv/bin/python -m pytest --collect-only -q
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
.venv/bin/python -m pytest -q tests/test_agent_durability.py tests/test_agent_contracts.py tests/test_agent_authorization.py tests/test_review_backup.py
.venv/bin/python -m pytest -q
docker compose config --quiet
git diff --check
```

各新增测试文件形成后加入 focused 命令；不存在时不能声称已执行。Docker 发布另需实际 build/run。真实 Provider 测试仅在存在明确授权的有效凭据时执行；不可用记录环境阻塞，不影响继续完成独立后端任务。

## 9. Qwen 首次实施入口

建立 `docs/implementation/backend-0.4.0-0.5.0-progress.md`，状态 ID 使用本计划 B04/B05；契约继续复用全栈计划的 `v0.4.0-agent-workspace-contracts.md`，避免两份 schema。

首次指令建议：

```text
阅读 AGENTS.md、RTK.md，以及：
docs/implementation/backend-0.4.0-0.5.0-audit.md
docs/superpowers/plans/2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md

只实施 B04-01。先记录当前 HEAD/工作区，使用临时 NOTES_DIR/PLUGINS_DIR/凭据文件。
将 frontend 不存在时 API 导入失败转成聚焦失败测试，再做最小启动与生命周期修复。
不恢复旧 frontend，不改小说 schema，不做真实 provider 请求，不动用户 vault。
保持 backend.main:app 单入口；Web 未构建时明确不可用。
交付 RED/GREEN、collection 结果、相关回归、修改文件、阻塞及下一任务建议。
不要实施 B04-02 及之后的任务，除非后续指令明确要求继续。
```

## 10. 与既有全栈交接表的对应

| 全栈任务 | 后端实施依据 |
| --- | --- |
| T01/T02/T03 的后端承载 | B04-01 |
| T06–T09 / T12 的文件服务 | B04-03/B04-04，备份同时服从 B04-02/B04-07 |
| T13/T14 的 session/stream | B04-05/B04-06 |
| T15/T16/T17 的成果与小说闭环 | B04-08/B04-09 |
| T18/T19/T20 的后端支持/发布 | B04-02/B04-07/B04-09 |
| 0.5.0 后续 | B05-01…05，不阻塞已承诺的 0.4.0 前端功能 |

本轮完成标准是有证据的后端计划与交接。上述修复均未在本轮实施；不能把审计发现标记为已解决。
