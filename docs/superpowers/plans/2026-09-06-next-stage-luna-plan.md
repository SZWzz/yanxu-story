# StoryIDE 完成度评估与下一大阶段 Luna 开发计划

日期：2026-09-06。性质：代码核查后的实施规划，本轮不实施产品改动、不创建 Luna 任务、不发布。

## 1. 结论与评估口径

当前是**功能较丰富、自动化回归稳定的候选原型，尚未达到可长期承载真实作品的完整 V1**。下一大阶段建议命名为“可信写作闭环与可恢复 Beta”，候选包可暂定 0.2.0；版本号不代表原 V1 范围已经全部完成。

必须区分两个口径：

- 相对当前 Lite 工作台、叙事导演和 RAG 已展开的功能，主体已实现；重点是闭环缺口与交付可靠性。
- 相对 `2026-09-05-storyos-v1-final-design.md` 的完整产品承诺，审查提交、完整历史恢复、书架/分卷/场景、专业编辑能力和跨平台安装验收仍有差距，不能用测试绿灯推导“V1 完成”。

本次不报一个不可复核的总百分比。按“已实现且有回归 / 部分闭环 / 尚未验证”评估如下：

| 能力 | 当前完成度 | 证据与限制 |
|---|---|---|
| SQLite 存储、正文修订、保存协调 | 已实现且有回归 | `storage/db.py`、`manuscript/service.py`、`editor-session.js`；保存竞态有真实引擎浏览器测试，未等同于断电/升级全矩阵验证 |
| 卡组、方向、大纲、草稿、审计、显式应用 | 主体已实现 | `ai/narrative*.py`、`jobs/worker.py`、`writing/narrative_apply.py`；审计产物与正式正典提交仍未闭环 |
| 持久 Job、取消、重试、未知结果 | 已实现且有回归 | `tests/v1/test_jobs.py`、`test_narrative_worker.py`；整进程重启和已安装 GUI 联动仍需验收 |
| RAG 配置、索引、向量召回、重排、降级 | 工程链路已实现 | 当前工作树含新增实现及测试；20 条评测主要是三个英文片段上的查询变体，不能代表中文长篇质量 |
| 连续性检查、豁免、正典提交 | 关键闭环未完成 | 普通审查仍生成 `manual_record` 空报告；提交未校验阻断问题；具体复现见下 |
| 实体/事实/关系/提案 | 部分闭环 | 人工 API 和 pending 记录存在；提交只真正应用 fact，前端提交固定不选提案 |
| 版本恢复、完整备份 | 部分实现 | ZIP 备份/新目录恢复有后端实现；版本恢复仅切换目标章节正文，未恢复整套故事状态；ZIP 恢复未见共享 API/工作台入口 |
| 工作台交互与可访问性 | 较完整的 Lite 实现 | 26 项浏览器回归通过；正文仍为 textarea，非原规划的 CodeMirror/React 工作台；截图生成不等于全部视觉人工验收 |
| 设置重启持久化 | 不一致 | RAG 普通配置入项目 DB、密钥走 OS/内存；生成模型设置仍为进程内存，Windows 无原生密钥适配 |
| Docker / 桌面分发 | 候选构建基础，交付未完成 | 有历史 Windows NSIS 证据；本轮 Cargo/Docker 不可用；发现容器监听地址静态缺口，无仓库 `.github` CI 配置 |

建议本阶段优先修复可信性和恢复能力，不先重写 React、不继续加 Provider/自动连写/剧情分支。

## 2. 本轮基线与验证

- HEAD：`46c10ed`，已合并此前 UI 修复。评估对象是 **HEAD 加现有未提交工作树**，不是单独 HEAD。
- 开始核查时已有 21 个 tracked 文件修改以及 RAG、配置、评测和测试等 untracked 文件；全部保留。后续不得从 HEAD 新建空基线而漏掉这些功能。
- 已读 `AGENTS.md` 和 `RTK.md`。RTK 的“typed tasks 尚未接入 Worker”已过时；它的架构/安全约束继续有效。
- 原计划、README、acceptance、progress 含不同时间点的完成声明，须建立唯一状态表；旧记录保留为历史证据。

| 本轮命令 | 结果 |
|---|---|
| `pytest tests/v1 -q` | exit 0；collect-only 核实 100 项 |
| `pytest -q` | exit 0；collect-only 核实 154 项 |
| `npm --prefix frontend test` | 23 passed |
| `npm --prefix frontend run typecheck` | exit 0；实际为 `node --check` 语法校验，不能称 TypeScript 类型验证 |
| `npm --prefix frontend run build` | exit 0 |
| `STORYOS_PYTHON="$(command -v python)" npm --prefix frontend run test:browser` | 26 passed；本机 Chrome，7.7 秒 |
| `cargo fmt --check --manifest-path frontend/src-tauri/Cargo.toml` | exit 127：`zsh:1: command not found: cargo` |
| `docker compose config --quiet` | exit 127：`zsh:1: command not found: docker` |

浏览器测试包含 Demo 和部分真实本地引擎路径，**不包含四类叙事任务从真实 HTTP Provider Stub 到 UI、正典与恢复的完整串联**。未调用收费云模型，未上传作品，未重新构建/安装桌面成品。

## 3. 已核实的关键缺口

### F1 / P0：审查记录可替代真正审查，阻断项不阻止提交

- `frontend/app.js` 的 `runAudit()`、`commitCanon()` 都传入 `{findings: [], mode: "manual_record"}`；后者立即用新记录提交，`selected_proposal_ids` 固定为空数组。
- `canon/commit_service.py::commit_chapter()` 检查 revision 和选中提案指纹，但不读取报告执行状态、error findings 或 waiver。
- 临时目录实测：manual_record 报告可以创建 commit；另外在报告 JSON 和 findings 表都加入未豁免 error，仍可创建 commit。
- `renderFindings()` 对空数组显示“未发现问题”，即使状态栏另有“规则尚未启用”，仍会造成含义冲突。

### F2 / P0：不支持的提案出现虚假 accepted

- `create_proposal()` 接受任意非空类型；`commit_chapter()` 只在类型为 fact 时写领域数据，但随后对所有类型标记 accepted。
- 临时目录实测：提交 relation 提案成功，状态为 accepted，`relations` 行数仍为 0。
- 叙事审计保存时绑定的是原生成会话 revision；应用草稿产生新 revision 后，必须重新校验并显式关联，不能简单改 revision 或复用旧审计。

### F3 / P0：所谓版本恢复尚非完整故事状态恢复

- `versions/service.py::restore_checkpoint()` 记录当前章节指针，然后仅更新目标章节的 `current_revision_id`；未恢复事实、关系、契约、知识、伏笔等状态。
- 临时目录实测：第一次提交无事实，第二次提交新增事实，恢复第一次提交后后来的正典事实仍存在。
- 现有测试证明的主要是保留草稿/非破坏性正文恢复，不能据此承诺完整正典回滚。

### F4 / P1：配置恢复与发布链路尚有实际代码缺口

- `ai/settings.py` 的 `_SETTINGS` 是进程字典，公开 `storage_scope: process`；RAG 配置已采用不同持久化方式。
- `context/secrets.py` 仅自动选择 macOS `security`、Linux `secret-tool` 或内存；需补 Windows 和运行时不可用的明确行为，测试不得写用户真实 Keychain。
- `__main__.py` 固定 `serve(host="127.0.0.1")`，Docker CMD 使用该入口。容器内部只监听 loopback，不能把容器内 health 成功当作宿主端口可访问。此项为代码静态确认，尚未在 Docker 环境复现。
- `app.py` 可选 FastAPI 路径没有像 stdlib runtime 一样启动 Worker，转发 API 时未附加 query string。下一阶段应统一承诺的运行入口，避免维护两个不等价产品路径。

## 4. 下一阶段目标、范围与依赖

终点：作者能够用原创三章样稿完成 **导入/写作 → 真实检查 → 逐项处理问题和提案 → 确认正典 → 关闭重开 → 恢复历史/备份到新目录 → 继续写作**。全程不得丢稿、伪造检查通过或混用旧版本。

建议拆为 9 个可单独评审的工作包，默认 Luna 单 Agent 顺序实施：

`L00 → L01 → L02 → L03 → L04 → L05 → L06 → L07 → L08`

L05、L06 技术上可在 L00 后开展，但不要为并行制造大范围共享文件冲突。每包一个小变更集；不要九包完成后才第一次评审。

### L00 — 冻结可重现基线与唯一状态表

- 输入：本计划、当前全部工作树、现有测试。
- 产物：`docs/implementation/beta-progress.md`，记录基线 SHA、未提交 diff/新增文件清单、命令/运行环境、每个 gate 的证据位置。
- 更新 RTK 当前检查点、README 的模型设置存储说明；明确原 V1 设计与实际标准库/原生 JS 架构的差异。旧历史完成记录不删除，以新表链接标明被替代范围。
- 先核对现有修改，再按用户授权保存实施基线；不擅自把既有修改全部提交，不使用破坏性 Git 操作。
- 验收：Luna 可重跑 100/154 Python、23 frontend、26 browser 当前基线；若数量改变，记录原因而非硬凑数字。

### L01 — 服务端审查与提交硬门槛（P0，第一实施包）

主要文件：`canon/commit_service.py`、`diagnostics/service.py`、`storage/db.py`、`api/http.py`；新增聚焦测试文件 `tests/v1/test_audit_commit_gate.py`。

先写 RED：manual_record/未运行规则不能提交；未豁免 error 不能提交；无理由或旧 revision waiver 无效；检查后正文、契约、正典上下文或提案集合变化，旧报告失效。

最小实现：

1. 建立一个服务端权威审查上下文：project、chapter revision、contract revision、canon head、选中提案及内容指纹、规则版本；报告明确规则与 LLM 的独立执行状态。
2. 第一批确定性检查限定为可证明的规则：引用/来源有效性、结构化契约约束、显式知识可见性；不得把未经证实的语义矛盾当硬错误。
3. 普通作者可不使用 LLM，但仍执行必需规则；关闭 LLM 应显示“未执行”，不是伪造模型通过。提供独立的 `chapter.review` 类 Job/用例检查已保存正文，复用现有 Worker，不要求作者先生成 AI 草稿。
4. 服务端生成权威 findings，统一 waiver 校验与提交门槛；客户端传入报告仅能成为未验证记录，不能直接取得 completed 身份。
5. 所有检查、提案验证、领域应用和 commit 写入在适当事务内原子完成；外部模型请求不持有写事务。

GREEN/验收：上述 RED 全绿；旧稿报告与前端伪造空报告均无法绕过；规则完成且无阻断项或有效豁免时可提交；重复请求只产生一个 commit。既有用例改为通过真实检查用例构建报告，不降低断言换绿灯。

### L02 — 类型化提案与作者审阅闭环（P0）

主要文件：`canon/proposals.py`、`canon/commit_service.py`、`ai/narrative.py`、`writing/narrative_apply.py`、`api/http.py`、`frontend/app.js`、`src-tauri/src/bridge.rs`。

- RED：relation 不得 accepted 却无效果；跨项目/旧 revision/重复 ID 拒绝；未选提案保持 pending；报告生成后修改提案必须重审；草稿应用后旧审计不可直接用于新正文。
- 先止血：服务端明确允许的类型，不支持的类型返回结构化错误，禁止静默 accepted。
- 首批完整支持 fact 和 relation；其他已有生成输出类型按实际 validator 盘点，支持前保持明确“不支持采用”，不要悄悄丢弃。
- 为报告 findings/proposals 返回稳定 ID，建立审阅、选择、拒绝、填写豁免理由、查看来源的真实 Web/Tauri 路径；修复 `/api/audit/dismiss` 旧适配与 V1 finding_id/waiver 合约差异。
- `commitCanon()` 改为提交作者审阅后的真实报告和选择集合，不临时创建空报告。AI 草稿应用后重新检查当前正文并重新验证待选提案，保留原始来源，不自动搬运 stale 提案。
- 仅抽出本包涉及的审阅控制模块，避免再扩大 3563 行 `app.js`；不全仓库框架迁移。具体 UI 实施时读取适用设计 skill。
- 验收：浏览器真实引擎场景中，作者选择 1 条 fact 和 1 条 relation 后仅这两项生效；未选/拒绝项不入正典；未检查状态绝不显示“未发现问题”。

### L03 — 完整版本状态与非破坏性恢复（P0）

主要文件：`versions/service.py`、`versions/diff.py`、`storage/db.py`、`canon/commit_service.py`、相关导出/恢复测试。

- RED：恢复早期版本必须同时恢复正文、契约、正典事实/关系/知识/伏笔；后续事实不能残留；恢复后重试同一幂等请求不重复写入；注入异常不能留下混合状态。
- 先给出短设计：版本状态清单、版本化 JSON/snapshot schema、身份与引用约束、历史追加策略。索引是派生物，恢复后 stale/重建，不把旧向量误当当前状态。
- 每次正式提交保存可重建领域状态；恢复前保留整个当前工作区检查点，恢复创建新历史节点并保留后续历史，不删除原稿。
- 现有旧提交没有完整状态，不得假造：标注只支持正文恢复；完整快照从新版本开始。已有数据库迁移前备份，迁移失败不损坏原项目。
- 提供恢复预览，明确将变动的章节、契约和正典项；UI 不再把正文单章恢复称为全项目回滚。
- 验收：三章两次正典变更后恢复任一新格式 checkpoint，领域状态与快照语义一致；可以再找回恢复前未提交正文；审查和派生索引旧结果失效。

### L04 — 完整备份恢复可由用户操作（P1）

主要文件：`versions/backup.py`、`versions/export.py`、`api/http.py`、`frontend/app.js`、Tauri 固定 IPC。

- RED：损坏/超限/未知版本备份、非空目标、路径越界、恢复中断、重复操作；目标和原项目都不受破坏。
- 复用已存在的 ZIP 导出与 `restore_backup()`；增加安全上传/暂存 artifact 和校验预览，不让浏览器直接指定任意服务器文件路径。
- 桌面提供选文件、选新目录、预览、确认恢复、打开恢复项目；Docker 只允许配置数据根内的受控新目录。保留当前单项目运行方式，不扩展多租户。
- 恢复后旧 running Job 转为可解释的恢复状态，不能未经确认重新请求模型；密钥不从备份恢复，不因相同 project_id 静默复用不合适的配置缓存。
- 验收：用户无需 Python 命令即可备份并恢复到新项目目录，核对正文、版本、正典、任务历史与配置脱敏；原项目不变。

### L05 — 生成与 RAG 统一设置及重启语义（P1）

主要文件：`ai/settings.py`、`context/settings.py`、`context/secrets.py`、`storage/db.py`、设置 API/UI/IPC。

- RED：整进程退出重开、项目 A/B 切换、恢复出的副本、空 Key 保留/替换/显式清除、环境 Key 与 clear 的优先级、OS 密钥库不可用。测试用 fake secret store，不触碰用户凭据。
- 复用 RAG 的“非敏感设置持久化、secret 外置”原则，给生成/RAG 分别命名 secret 槽，明确项目身份与路径/副本语义。
- Windows 补系统凭据适配；macOS/Linux 保留现有适配并测试运行时失败。无密钥库时明确 session-only，不能保存失败却显示已持久化。Docker 支持运维注入 secret，不写 DB/备份。
- UI 统一显示普通设置和密钥各自保存范围；重开后恢复模型选择/任务视图，任务执行状态以数据库为准，不能仅依赖 sessionStorage。
- 验收：重启后设置和非终态任务可解释恢复；未知结果不自动重发；数据库、WAL、备份、日志、浏览器存储不含测试 secret。

### L06 — Docker 与桌面交付基线（P1）

主要文件：`__main__.py`、`runtime.py`、`app.py`、`Dockerfile`、`compose.yaml`、桌面构建脚本、`src-tauri/src/engine.rs`；新增 `.github/workflows/`。

- RED：Docker 宿主访问失败；只在容器内 health 通过不算 GREEN。增加可配置 host，桌面/本机默认 loopback，容器内部监听 `0.0.0.0`，宿主 Compose 默认仍绑定 `127.0.0.1`。
- 以当前 stdlib runtime 为本阶段唯一必须交付入口；FastAPI 若保留为支持入口，必须补 query/worker/artifact parity，否则清楚标为实验路径。
- 自动验收实际 `compose up` 后宿主首页/API、授权拒绝、保存、重启卷持久化、导出下载和健康检查。远程 NAS 访问需单独认证配置；注入首页 bearer token 不能当公网登录认证。
- 增加 Linux amd64/arm64 镜像、Windows x64、macOS arm64/x64、Linux x64 构建矩阵；原 V1 平台承诺不默默删减。设备缺口保持 blocked/unverified，不标完成。
- 已安装 App 验收：不依赖系统 Python/Node，打开书、保存、退出、重开、强制宿主退出、sidecar 清理、中文/空格路径、端口占用、启动失败与升级原项目。
- 产物记录 SHA、源码 SHA、OS/架构、运行时版本、安装 smoke、签名状态；没有签名证据不宣称正式签名发布。不执行未经授权的外部发布。
- 验收：发布 gate 在 CI/对应主机可复现；只通过 Cargo fmt、route unit 或 sidecar health 均不足以完成安装后 GUI gate。

### L07 — 真实三章端到端与中文长篇质量基线（P1）

产物：新增 `tests/v1/test_writing_journey.py`、`frontend/browser-tests/writing-journey.spec.mjs`、`scripts/benchmark_v1.py` 和版本化原创中文 fixtures。

- 把现有 configured-provider 仅 direction 的 HTTP Stub 扩成四类任务，走浏览器 → 真实 runtime → Worker → Provider HTTP → DB；不能用 DemoAdapter 或 mock UI 成功响应替代。
- 主链：导入原创三章 → 方向/大纲/草稿 → 应用 → 检查 → 处理问题/选择提案 → 正典 → 重启 → 历史恢复 → ZIP 恢复/导出；验证持久数据和请求次数。
- 反向链：无 Provider、超时、无效 JSON、纯文本草稿、取消、断进程、outcome_unknown、迟到结果、章节切换、重复应用/提交，保留用户正文且状态真实。
- 中文评测建议先 50 条独立问题、20 个原创短章，覆盖别名、近义表述、否定、时点/POV、跨章证据及无答案项；与现有 20 条英文查询分开报告，不复用调参题做唯一验收。
- 比较 lexical/vector/reranker 的 Recall@k、MRR、错误引用/可见性泄漏和无答案行为。冻结离线集后不得回退；可见性泄漏为零硬门槛。真实模型质量阈值在测得首轮基线后确定，不能预写“准确率 100%”。
- 100 章/约 30 万中文字符、1 万 chunk 基准记录硬件、provider、维度、冷/热缓存、索引耗时、RSS 峰值、查询 p50/p95。fake provider 时间只表示索引开销，不冒充真实模型端到端性能。
- 在线质量验证仅使用已获授权的素材与预算；没有授权/环境仍完成本地 Stub 与离线集，线上验证单独留 gate。

### L08 — 验收、独立复核与 Beta 交接

- 完成一次针对审查门槛、提案原子性、恢复一致性、跨项目设置和 sidecar 生命周期的独立复核，逐条记录修复/复验，不以旧“无 Critical”代替当前结果。
- 视觉矩阵包含 light/dark、reduced-motion、reduced-transparency、高对比度；覆盖浏览器窄屏与桌面最小窗口。分别记录自动断言、截图、人工审核状态，不能混称通过。
- 新增用户操作说明、已知限制、旧项目迁移说明和可核对发布清单。原 V1 尚未交付的书架、分卷/场景、编辑器升级列后续范围，Beta 不能改称原完整 V1。
- 准备 3—5 位作者试用任务与反馈表，不代发邀请。建议连续 4 周、至少 3 位完成三章循环；收集保存/恢复失败、有效发现和误报，素材本地保留。
- 代码完成、安装完成、作者试用完成分别记录。外部试用等待期间可交付“Beta 候选”，不能宣布真实作者验收已通过。

## 5. 工期与范围控制

人日是单实施者有效开发与自测工作量估算，不是 Luna 运行时长或交付承诺：L00 0.5—1；L01 3—5；L02 3—5；L03 4—6；L04 2—4；L05 2—4；L06 4—7；L07 3—5；L08 工程整理 1—2。合计约 23—39 人日，另有平台环境与作者试用日历时间。L01/L03 设计落定后重估。

建议阶段出口：

1. **可信内核**：L00—L03；先消除可绕过检查、虚假 accepted、正文/正典混合恢复。
2. **可持续使用**：L04—L06；备份可操作、设置可恢复、平台交付有实测。
3. **可评估 Beta**：L07—L08；真实链路与质量基线、独立复核、试用就绪。

不纳入本阶段：自动整书生成、多 Agent 产品平台、备用剧情线、批量设定重写、云同步/协作、DOCX/EPUB、额外模型供应商、重做整套视觉、全量 React/TypeScript 迁移。原 V1 书架/分卷/场景/专业编辑器是明确欠账，Beta 后按作者连续使用证据单独立项，不能从产品完成度里抹去。

## 6. Luna 执行规范与完成定义

- 先读 AGENTS/RTK 和本计划，保留全部既有工作树。按 L00—L08 执行，不重复实现已完成的 typed worker/RAG。
- 每个行为改动必须“聚焦失败测试 → 运行确认 RED → 最小实现 → GREEN → 相关回归”。既有测试通过不替代新增不变量测试。
- 每包记录改动文件、命令、测试输出、环境 blocker、遗留风险，更新 `beta-progress.md` 及相关 progress/findings。禁止只勾选完成框。
- 新 HTTP 操作对应固定 Tauri IPC 与 Web 适配，真实与 Demo 状态语义一致；Demo 不能充当真实引擎验收。
- 原 V1 测试先跑、全量 Python 后跑；前端 unit/syntax/build/browser；交付阶段运行 Rust locked tests/fmt、构建和真正容器/安装 smoke。环境缺失记录原始错误并推进不依赖环境的工作。
- 每个 P0 必须包含一条此前可错误成功、现在被正确阻止的反向验收；本文 F1—F3 的临时项目复现应转为正式 RED 测试。

可直接粘贴给 Luna：

> 请按 `docs/superpowers/plans/2026-09-06-next-stage-luna-plan.md` 实施“可信写作闭环与可恢复 Beta”。先执行 L00 保存可复现基线，评估对象包含现有未提交 RAG 修改，不得清理或漏带。第一包 L01 先写并跑失败测试，复现 manual_record 和未豁免 error 可提交，再实现服务端真实审查门槛；随后依次完成类型化提案、完整状态恢复、备份入口、统一持久设置、Docker/桌面交付、真实三章 E2E 和中文评测。默认单 Agent、小变更集，不重写框架、不扩充 AI 范围。每包更新证据与风险，不把环境未验证算通过，不自动入正典、不上传真实作品、不发布。以计划中的各 gate 而非历史完成声明判断交付状态。
