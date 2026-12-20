# StoryIDE 后端整理 R01–R09：详细实施计划

补写日期：2026-09-28。状态：**计划已补齐并完成；R01–R08 已按顺序收口（R05 证据见 DEV-20260929-056；R06 handler owner、76 项目录合同与 gateway 边界见 DEV-20260929-057–072，组合门 860 passed）；`agent_tools` 保留唯一 authorization/journal gateway 与兼容 facade，R06 无授权旁路。R07 项目/cache、backup/restore、settings/credential、share/export、attachment 与 archive temp services 见 DEV-20260929-073–075；删除清理失败后的重试与 ID 复用保护由 DEV-20260929-080 补齐。R08 兼容面、依赖守卫、R01 合同复核与仓库外 wheel 安装见 DEV-20260929-076。R09 全量、旧库/遗留 vault、合同、安装、前端/browser、Docker、文档与 P06 A/B 固定预算均通过；DEV-079 复核指出 Provider 慢流刷新缺口，DEV-080 补入定时刷新并以新全量 Python **1734 passed** 和 P06 A/B 窗口复核。R02 app factory 插件路由隔离也在 DEV-080 复验。R01–R09 已验收；N01 尚未开始（DEV-20260929-078、080）**。沿用历史进度已引用的文件名以修复入口；本文是依据当前代码重新编写的计划，不声称恢复了 2026-09-25 原稿。

主线：P → F → K → **R → N → M**。R 是后端结构与职责整理，不是已撤销的 0.7.0 Harness 方案；版本号、发布日期不在本次决定。阶段定义沿用 [R 历史进度](../../implementation/backend-organization-progress.md)，当前事实与后续实施记录统一进入[开发档案](../../DEVELOPMENT.md)。

## 1. 目标、前置与范围

目标：在现有公开接口、作者授权、项目隔离、持久化及运行协议不退化的前提下，使配置/生命周期、HTTP、用例、存储和 Agent 宿主各有可核对的责任人。改完后新增一个故事用例不必同时修改主入口、工具注册和多个事务实现；入口可以独立测试，发行物仍可从仓库外启动。

### 1.1 开工基准

- F/K 历史退出依据为 DEV-20260928-029；K 的五项审查缺陷及修复分别见 DEV-030/031 和 [K 审查报告](../../implementation/k-plan-review-20260928.md)。**不能只用修复前 K10 全绿数据作为 R 的基线**。
- 本文编写时 HEAD 为 `af206ac`，DEV-031 记录修复提交 `e17842f`。这些仅供定位；R01 必须重新记录实际 HEAD、分支、工作树与环境，不假定未来代码未变。
- DEV-031 只有修复后的聚焦回归。R01 补齐现行全量、构建/浏览器与隔离基线，并复跑六项 K 审查复现；不把“修复记录存在”当成当前验证通过。
- R01 可先做盘点和隔离验证；进入 R02 前，影响此次整理的数据正确性、授权、项目隔离、unknown 或 K 最终输入契约缺陷必须已修复验证。发现既有缺陷单列修复片，先 RED/GREEN，随后重新锁定基线，不能在移动代码时悄悄固化错误行为。
- OPEN-018、真实 Provider 质量、离线资源缺失分别保持当前状态。纯结构整理不必等待真实模型授权；受阻测试只能标“未验证”。若缺件影响启动/分享/导出等迁移面，该面不能凭 mock 验收；不得以环境缺件自动豁免。

### 1.2 做与不做

做：配置读取及资源装配、HTTP 分组与依赖、文稿/故事/Agent 用例边界、工具分类、项目/备份/分享/导出服务归属、兼容适配、依赖守卫、安装包和回归证明。

不做：新模型循环、Node sidecar、通用插件平台、图数据库、ORM/异步数据库迁移、全面 DDD 框架、多用户授权改造、前端重写。长任务/调度/背压/事件保留等能力补齐归 [N 历史阶段定义](../../implementation/backend-capabilities-progress.md)，整体体验打磨归 [M 历史阶段定义](../../implementation/storyide-polish-progress.md)。N/M 详细文件尚缺时不伪造链接，也不借 R 顺便实施。

运行时仍只有 `backend.main:app`，`/` 仍服务 `frontend/dist`，现有 CLI/MCP 入口保持。`agent_core` 的通用模型循环不放故事业务逻辑。默认不改 schema、URL、字段、错误码、事件语义或公开工具 schema；确有缺陷需要行为修复时另列契约变更、调用方和验证，不与机械迁移混成一片。

## 2. 当前结构与目标职责

以下是静态盘点起点，R01 应按真实调用补完，不能把表格当作已验收迁移清单。

| 当前承载 | 当前职责与迁移风险 | 目标归属 |
| --- | --- | --- |
| `backend/main.py` | 配置、全局服务、依赖、认证、中间件、路由、文件操作、生命周期均在入口；CLI/测试还引用其中符号 | 主入口只导出 app；配置/装配/生命周期进入 bootstrap；HTTP 进分组路由与依赖 |
| `backend/project_context.py` | 项目路径、Store 与缓存注册表；缓存 key 是 vault root + project ID | 保留项目作用域对象，装配/失效由运行时容器负责，不简化成 project ID 单键 |
| `backend/document_service.py` / `story_documents.py` / `document_store.py` | 文稿操作、章节适配、文件与 SQLite 恢复关系 | DocumentService 继续做权威用例，薄路由调用；不再复制保存/删除实现 |
| `backend/story_state.py` / `story_knowledge.py` / `story_review.py` / `story_narrative.py` | 增量迁移、正典与历史、Markdown 同步、授权落地及上下文依赖 | 按事务和用例提取；保留统一 Store 兼容门面，不按表机械拆成各自提交的仓储 |
| `backend/context_builder.py` / `context_prep.py` / `scope_projection.py` | 候选发现、打包、范围投影、指纹/预览 | 保持单一选择和范围权威；R 只理顺依赖，不重做 K 策略 |
| `backend/agent_service.py` / `agent_tools.py` / `agent_runtime/` | 宿主任务、工具 schema/注册/执行、审批、流与投影 | 按宿主用例和工具类别拆分；runtime 与 core 边界保持 |
| `backend/story_jobs.py` / `story_job_worker.py` | durable job、租约、重试、恢复 | 存储协议原位复用；资源启动停止由 bootstrap 唯一管理，不新增调度器 |
| `backend/story_backup.py` / `share.py` / `export.py` / `provider_credentials.py` | 项目归档、分享/导出、安装级凭据 | 项目服务与安装级服务分离；备份项目范围、密钥排除与临时文件清理不变 |
| `backend/cli.py` / `run.py` / `pyproject.toml` | 安装启动、开发启动、显式 packages 列表 | 复用配置链；每引入子包就验证 wheel 真包含它，不能拖到 R08 才发现漏包 |

### 2.1 建议目录与依赖方向

目标目录是实施约束，不要求先创建空架子。每个模块随第一条真实调用迁入；R01 可根据依赖图细调名字，在台账记录即可，无需为普通命名再次请求作者裁定。

```text
backend/main.py                  # 唯一 ASGI 导出，保留必要的过渡兼容符号
backend/bootstrap/               # config、runtime、lifespan、app 装配
backend/http/                    # dependencies、errors、按业务分组的 routers/
backend/application/             # 跨服务用例与事务协调；已有服务合适则直接复用
backend/tools/                   # 按文件/文稿/故事/上下文/任务分类的工具适配
backend/agent_core/               # 保持通用引擎边界
backend/agent_runtime/            # 保持宿主协议、provider、checkpoint、事件投影
backend/*_store.py 等现有服务      # 持久化与文件机制；按实际需要提取内部协作者
```

依赖约束：main/bootstrap 负责装配；HTTP/工具适配调用用例；用例使用 Store、文件适配及纯规则。底层不得反向 import main、FastAPI 路由或工具注册；HTTP 与工具模块不得相互调用。bootstrap 向 HTTP 提供显式依赖/运行时容器，路由不能 import bootstrap 的活跃全局实例。纯规则不启动服务、不读环境或真实 vault。

不为每个函数制造 service/repository/interface 三层。只在存在不同调用面、生命周期、事务或可替换外部 I/O 时建立边界；保留已合理的服务模块。不能用动态 `__getattr__`、反射转发、`import *` 或复制全局字典掩盖循环依赖。

### 2.2 必须保持的所有权

| 资源/规则 | 唯一所有者与约束 |
| --- | --- |
| 配置与 provider 快照 | 安装级配置服务；优先级/路径/默认值由 R01 实采，HTTP/CLI 不另算。provider/model/timeout/key 取同一快照，密钥不进入项目库或日志 |
| 应用资源 | 每个 app 的 runtime 容器；项目上下文按规范路径与 ID 隔离。业务对象不在 import 时开线程、连接真实 Provider 或恢复任务 |
| SQL 事务 | 当前用例拥有事务边界；多表正典、版本轮换、失效标记、Story Commit 与最终事件沿既有原子协议。提取协作者共用连接，禁止嵌套各自 commit |
| 文件/SQLite 操作 | 保留 DocumentService 的操作日志、版本检查、未知结果与恢复机制；不能用“先写文件再写库”替换 |
| 授权与项目解析 | HTTP 认证依赖/工具网关校验；业务用例仍校验项目归属和批准绑定，路由拆分不产生裸调用旁路 |
| 范围与上下文 | 单一范围判定/信念投影及准备产物；两个时点、固定/排除、预算、历史/补查与预览绑定保持 K 修复后的契约 |
| 生命周期 | 一个 lifespan 负责创建、恢复、启动、停止及关闭，启动部分失败须逆序清理已取得资源；过期 running 仍进入 outcome_unknown |

## 3. 迁移纪律与证据

严格顺序 **R01 → R02 → R03 → R04 → R05 → R06 → R07 → R08 → R09**。每次交接只推进首个未完成阶段；一个阶段可以多片，禁止先移动整个 backend 再补测试。

每片步骤：读取实际调用者 → 增补行为特征/目标边界判据 → 最小提取 → 新旧调用面差分 → 相邻回归 → 更新台账和开发档案。行为修复按 AGENTS 先 RED/GREEN；纯搬移的行为特征测试可以先绿，不伪造 RED。若新增“模块可独立导入/禁止反向依赖”等目标边界，先证明旧结构不满足，再迁移。

- 禁止只改测试 import/monkeypatch 目标就宣布兼容；要有从公开入口驱动的集成判据证明注入实际生效。
- 兼容门面必须登记使用者、唯一实现目标、移除条件。同一能力不能新旧各留一份权威实现；过渡别名不持有第二份 mutable state。
- 旧 `main.config` 等测试缝先登记。逐步迁到显式配置/依赖覆盖；可保留短期测试适配，但 R09 业务模块不能靠它运行。
- 无损结构搬移不应要求数据库迁移。确需变更，先记录原因、旧库/重复迁移/快照/备份影响并单列测试；不能借整理重建 vault。
- 源码移动后同步契约台账、测试路径和仪器锚点；mutation battery 先只读检查 anchors，实跑必须独占且不中断，不与任何读代码或测试进程并行。
- 发现失败先复核基线与失败名集合，不能笼统归因平台；不可接受的核心缺陷就地关闭，不转交 M。

## 4. R01–R09 实施任务

### R01：K 后基线、契约与迁移清单

**输入**：AGENTS/RTK/PRODUCT、本文、DEV-029/031、K 交付与修复报告、当前 Git 状态。只使用合成临时项目。

**任务**：
1. 建立 `docs/implementation/backend-organization-contracts.md`：逐项记录当前符号→目标模块、调用者、生命周期/事务/项目所有者、公开兼容字段、判据、迁移状态和例外。此文件在实采后创建，不能先填“通过”。
2. 采 HTTP 方法/路径/顺序、依赖/认证、状态码/错误体、OpenAPI 必填/默认/nullable、下载/分享/静态页、SSE 头与 sequence/cursor；工具名称/schema/risk/授权/输出上限；CLI/env/config 优先级与源码/安装路径；表/索引/快照/备份/删除清单；跨模块 import 图。
3. 以同一份只读探针在“整理前固定 revision”和当前树采集可比报告。只归一生成 ID/时钟/临时路径，并保留引用映射、事件顺序、错误码和副作用数量；不同版本探针或部分采集不得充当完整差分门。
4. 跑第 5 节基线门与 K 修复复现。记录失败名/原因、平台、Python/Node、负载、构建来源；采启动/首个请求、上下文准备、并发文件写与 SSE 延迟/内存。沿用既有预算；缺少可靠阈值的项目标未判，不能在后阶段为过关提高阈值。
5. 锁定拆分批次及风险表，特别核实 main 导入副作用、生命周期资源清理和跨服务事务实际行为。

**退出**：迁移清单覆盖全部拟移动入口及调用者，基线可复跑；K 修复六项当前通过；核心失败均已关闭。原始报告带绝对路径/令牌时先脱敏再提交，缺失本地原始 JSON 不能导致默认测试失败。

### R02：配置、装配与生命周期

**目标片序**：配置解析 → 运行时容器/依赖注入 → lifespan → main/CLI 兼容适配。保留唯一 `backend.main:app`，内部可有 `create_app` 供隔离测试，不增加第二服务。

**任务**：提取环境/文件/default 合并和路径解析；拆开安装级配置、项目服务、Provider 配置快照。将 worker/Agent 恢复、索引预热、插件启动与资源清理登记到单一 lifespan。明确重复进入与多个独立 app 的行为，确保同一 app 不重复启动任务；启动失败逆序释放，关闭时停止领取、处理取消/租约并等待自有后台资源收束，不能清理别的 app/project。

**判据**：配置优先级、无效配置显式失败、仓库外导入、两个临时 vault 不串配置、连续启停、启动中途异常、任务恢复仅一次、关闭后无本实例遗留任务；import 纯配置/用例不触碰真实 vault。保留已有启动失败/unknown 语义。

**回归**：bootstrap、CLI、project entry、Agent durability/stream recovery；每次涉及 main/config/TestClient 均带 vaultguard，新增包同步跑安装包含性检查。

**退出**：资源创建与销毁一一对应；main 不承担配置算法或业务启动细节；CLI 与服务端使用同一配置链。清理机制若纠正既有缺陷，单列 RED/GREEN，不声称纯搬移。

### R03：HTTP 路由、依赖与错误

**目标片序**：依赖和错误适配 → health/config → project/document → story/context → Agent/SSE → share/export/static。先最小切一组验证装配，再逐组迁移；后续 R04–R07 再提取 handler 内的用例，不要求此阶段一口气完成业务搬移。

**任务**：按领域注册 APIRouter；保留认证、CSRF/请求校验、限流、CORS/session、上传限制、响应类型、流式取消及路径顺序，SPA catch-all 最后挂载。注入 project context、runtime、调用身份，不通过 payload 中的权威字段替代。统一错误转换的组织位置；既有不同端点的错误码先保留并登记，修错误码需独立契约变更。

**判据**：同方法/路径唯一注册，认证前后、缺省项目/非法项目/跨项目、分页和大小边界、multipart、文件下载、分享访问、异常映射、SSE 断线重连与取消、未知 API 不被 SPA 吞掉。OpenAPI 与 R01 差分，无遗漏也无重复 operation ID。

**回归**：所有已迁移组的 API tests、bootstrap、base contract、Agent interaction wire contract；浏览器最短真实路径在迁移实际使用的组后验证。

**退出**：公开 HTTP 面无未解释差异，路由不反向 import main 的 mutable globals；公共/认证路由的原授权边界可核对。

### R04：文稿用例和文件/数据库边界

**任务**：将路由内正文保存/追加、重命名/移动、导入、回收站/恢复、外部变更扫描协调迁入已有 DocumentService 或单一文稿用例。统一旧 note API、document API、章节适配与工具的实际写入路径；保留稳定 document/chapter ID、CAS、选段版本、章节顺序、正文写入与派生失效。

**事务边界**：列出文件 replace 与 SQL 各失败窗口、操作日志的 intent/result、启动恢复所有者；提取只改变组织，不把跨介质操作假装成一个 SQL 事务。

**判据**：并发保存冲突、同名跨项目、rename/move 后 ID 与引用不变、符号链接/路径逃逸拒绝、文件成功库失败/库准备后文件失败、传输中断 outcome unknown、恢复/重复调用无二次写、外部修订使预览与草稿失效。失败注入用临时文件和真实 SQLite，不只 mock 事务函数。

**回归**：document workspace、chapter sequence、draft apply race、project entry、story RAG invalidation、文稿浏览器工作流。

**退出**：HTTP/工具共用权威文稿用例，无第二套保存事务；旧端点兼容且不能绕过授权/CAS/操作恢复。

### R05：故事/K 用例与持久化

**目标片序**：正典写与提交 → 关系阶段/事件/节点/认知 → 导航/图查询 → 上下文与失效适配 → 历史/备份协作。按用例纵切，不按 story_state 文件行数平均拆。

**任务**：将 HTTP/工具重复的确认、校验、CAS、Story Commit 及依赖失效协调收敛；为大 Store 提取纯规则/查询/事务内协作者，兼容门面委托唯一实现。schema 初始化、旧库升级与表登记保持单一所有者，读操作不得意外执行迁移。

**判据**：知识服务端 revision/source_stamp 分离、零行 CAS 拒绝、正典+提交+失效原子性、计划/已发生与事件关联节点版本同步、关系历史不被 current 覆盖、旧 ID/legacy 值保留；完整重放 KR-01…05 修复及追加旁路判据，包括信念投影、双时点、预览变化阻断、安全缺 POV、文本重叠去重。上下文 fingerprint/manifest 必须仍对应最终输入，而非仅查 store DTO。

**回归**：story state/API/revision/CAS、events/phases/cognition/navigation/history/snapshot、context prep、tool/history scope、K10 fixture、备份恢复。

**退出**：事务 owner 明确且子模块不各自 commit；K 的行为及证据链无回退，数据表/快照/项目删除/备份清单一致。无需为了整理新增 schema 代次。

### R06：Agent 用例与工具组织

**目标片序**：共有参数/上下文/范围适配 → 读工具 → proposal/写工具 → 任务/审批/SSE 宿主协调 → 注册门面。`agent_tools.py` 可以保留薄兼容导出，不能保留第二套注册数据。

**任务**：按工具类别拆 schema/handler/注册，公共 policy、project/path 解析、范围投影、预算和结果归一集中复用。AgentService 拆宿主用例时保持会话单循环、turn/request_id 幂等、授权绑定、operation ID/参数 hash、审批恢复、历史 codec/checkpoint 和事件投影。遵守现有 core/runtime 依赖方向，工具 adapter 调用文稿/故事用例。

**判据**：工具清单、JSON schema、风险级别、审批模式、发现可见性、输入/输出上限与 R01 等价；不可把 server-authoritative 字段暴露给模型。真实网关+stub Provider 验证任务→工具→授权→写入→终态与 manifest；补查/旧历史不泄露被挡知识或 provider 私有字段。超时/取消/迟到/unknown/retry lineage、重复批准与重启恢复均保留。

**回归**：agent core/runtime、tool scope inventory、authorization/durability、context budget/memory/history、loop guard、bash safety、release/stream recovery；跨流程浏览器门。

**退出**：所有工具注册唯一、原调用方可用，工具/HTTP 没有授权旁路；模型循环算法及持久协议无非计划修改。不新增 Harness 能力或借拆分更换引擎。

### R07：项目、备份和辅助宿主服务

**任务**：项目创建/选择/删除、registry cache 生命周期、全局设置、备份/恢复、分享/导出/附件/临时文件职责归位。项目删除的子表/文件/任务/缓存处理保持现有可恢复顺序；安装级凭据与项目级备份服务分离。公共分享使用既有 token/项目解析，不与作者认证依赖混为一谈。

**判据**：相同 project ID 位于不同 vault 不共享缓存；删除后无僵尸 context，其他项目不变；项目备份不含别项目字节或 provider secrets；旧 ZIP→新目录、当前 ZIP、历史恢复、拒绝非空/越界目标、校验损坏与中断状态。下载取消和进程重启后临时文件清理安全；分享撤销/重命名/项目切换、导出/附件路径边界与错误响应保留。

**回归**：project entry/deletion、backup restore gates、review backup、snapshot extensions、share/export 所在现行 API/安全测试及浏览器真实读回。

**退出**：权限与项目边界下沉到实际用例，非仅路由可见；备份恢复能用产品读法还原关系与任务状态。缺离线资源必须明确受影响面并解决或保持该面未验收，不能用 200 空页替代。

### R08：兼容、依赖守卫与安装包

**任务**：清理迁移遗留桥接，保留有真实外部使用者的兼容导出；对 import 图/禁止反向依赖、纯模块无 I/O、单一工具/路由注册、schema/备份清单建立守卫。枚举新子包更新 setuptools、Docker 与静态资源路径，防止源码树绿而 wheel 漏包。

**判据**：运行从仓库外安装后的 console script 与 ASGI 导入、health/临时项目/会话读写、前端资源定位；MCP 入口可加载且不创建第二套故事服务。构建产物包含全部新模块；测试不依赖未跟踪原始采集 JSON、源码绝对路径或 main monkeypatch 的偶然全局状态。平台不可用项分别记环境 blocker，不据此声称跨平台通过。

**回归**：agent core boundaries、release paths、CLI/bootstrap、安装证明、文档/仪器锚点和完整 R01 契约差分。旧 P10 跨树探针只用于它定义的引擎合同，不代替 R 的 HTTP/工具/生命周期差分。

**退出**：可在干净已跟踪源码构建与仓库外安装运行；依赖守卫能阻止循环/反向依赖回潮；每个剩余兼容面都有使用者与移除条件，无双实现。

### R09：全链路复验与移交 N

**任务**：逐项完成第 5 节全量门，重放 R01 同版本探针与同条件性能/容量样本；使用临时 vault 走创建项目→导入正文→维护故事/认知→预览→续写/改写/检查→批准写入→取消/重连→历史与 ZIP 恢复。至少两个项目、旧库、新库、故障恢复均在真实宿主路径验证。

**退出清单**：
- R01 台账每项均已迁移验证或有明确兼容去向，不留“以后决定”的事务/配置 owner。
- 公共合同差分零未解释变化；有意行为修复逐条附 RED/GREEN 及调用方适配。
- K 六项修复复现、实际输入与预览绑定、授权、CAS、隔离、恢复、unknown 全部当前通过。
- 全量后端/前端/浏览器、安装/迁移/备份与性能各自有证据；未验证/失败不得算通过。不得以代码行数下降或文件数增加作为收益证明。
- 输出 `docs/implementation/backend-organization-handoff.md`（此时创建）：最终职责图、入口/迁移对照、事务与资源 owner、兼容/环境限制、验证报告和 N01 输入。
- N01 只接新的能力缺口：多目标/持久摘要、批量进度、成果谱系、容量/观测、事件保留/恢复、评测与升级。R 引入的正确性、授权、安装回归必须在 R 关闭，不能移交 N/M 修补。

R09 通过后方可进入 N01；真实 Provider 质量保持单独授权/状态，不伪装成结构整理已验证的能力。

## 5. 验证命令与证据规则

以下是当前仓库可用入口，实施者仍须在每片先确认测试路径。不在本计划编写时执行产品测试，也不预填通过数量。

### 5.1 每片最小门

```sh
# 每片按影响面选择测试；改 main/config/TestClient 时必须带真实 vault 守卫
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_backend_cli_entrypoint.py tests/test_project_entry.py
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/k-plan-review-repro-20260928.py
# 新包内部也必须覆盖，不能仅编译 backend/*.py
.venv/bin/python -m compileall -q backend
.venv/bin/python scripts/docs_anchor_check.py
.venv/bin/python scripts/p02_mutation_proof.py --check-anchors
git diff --check
```

第二条若测试会建 TestClient，同样使用第一条的 `PYTHONPATH=tests` 和 `-p vaultguard` 形状。子进程判据使用 `tests/child_process.py`；文件读写显式 UTF-8。源码符号迁移后更新锚点并保留历史迁移对照，不让旧行号悄悄失效。

### 5.2 R01 基线与 R09 最终门

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/k-plan-review-repro-20260928.py
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python scripts/p10_install_start_proof.py
docker compose config --quiet
.venv/bin/python scripts/docs_anchor_check.py
git diff --check
```

- 旧库证明使用 `scripts/k02_old_vault_migration_proof.py --old-tree <已核对的 schema-1 旧树绝对路径>`；不硬编码上位开发者 worktree 路径，不把当前代码删表模拟等同于真旧库。
- 性能重放先读 [K10 交付](../../implementation/k10-acceptance.md)与 `scripts/k01_context_baseline.py` 的实际参数；四类任务/100–10000 记录预算保持，不能把过时 K01 语义字段当作质量门。性能必须独占同条件采集，不与其他测试或 mutation 同跑。
- 环境缺依赖时记录完整报错，再做最强可用验证；安装资源或访问网络遵循实际权限。浏览器缺 vendor 资源的 503 不用“浏览器其余通过”覆盖。
- 真实 Provider canary 只在新的明确凭据/额度授权下执行；本计划不是运行授权。stub 只证明协议与最终输入，不证明创作质量。
- 独立探针、合同台账/快照、新边界测试由 R01/R08 实际创建并登记命令；此处不引用尚不存在的脚本冒充可运行门。

## 6. 切片、回退与交接

每片记录：HEAD/工作树、源符号→目标模块、调用者、前后依赖图、事务/配置/资源 owner、兼容影响、测试命令及结果、失败/环境限制、阶段退出逐项结论和下一片。只在开发档案追加事实，历史 R 进度只补入口提示。

提交应足够小且可独立验证；提交/推送按用户当前授权处理，本计划不自动授权发布。失败时停止扩散，保留用户改动；已提交片可通过正常纠错提交回退，不使用破坏性 reset，不删除真实数据库，不靠修改历史基准掩盖差分。移除兼容门面之前必须先确认没有剩余调用者。

### 实施交接提示词

> 请执行本 R01–R09 计划。先读 AGENTS.md、RTK.md、PRODUCT.md、计划索引和开发档案最新记录，检查 Git 状态并保留已有修改。先实采 R01，不直接搬 main 或 story_state；以 K 审查修复后的实际 HEAD 为基线，六项复现与全量/隔离门须重新核对。严格按 R01→R09，每次只推进首个未完成阶段；纯提取保持合同，有行为修复先 RED/GREEN 并单列证据。保持单一 backend.main:app、Python core/runtime、作者授权、项目隔离、CAS、原子提交、文件/库恢复与 unknown 语义。新包立即验证安装包含性，不把依赖/事务问题留到最后。每片更新契约台账与开发档案，不运行真实 Provider、不触碰真实 vault、不恢复旧 L/H/Node 方案。交付具体迁移、测试/差分、环境限制和下一片；不能以拆了文件或历史全绿替代当前验收。
