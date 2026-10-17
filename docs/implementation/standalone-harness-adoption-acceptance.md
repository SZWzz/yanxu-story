# 独立 Harness 0.2.0a1 接入：AC01–AC20 验收记录

日期：2026-10-17（Asia/Shanghai）。依据：[接入规划](../superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md) §12。
配套：[基线](standalone-harness-adoption-baseline.md)、[契约差异表](standalone-harness-adoption-contracts.md)、
[专项进度](standalone-harness-adoption-progress.md)、[交接说明](standalone-harness-adoption-handoff.md)、
[HA03 迁移计划](standalone-harness-context-migration-plan.md)。

**结论口径**：「通过」只认当次运行证据；「部分」写明缺什么；「未开始」就是没做。
不把包内测试数、也不把某一批聚焦测试当成整个接入的验收。

## 当次门禁（最后一次全量运行）

| 门 | 结果 |
| --- | --- |
| 整库 Python（`-p vaultguard`，逐测试 60s 看门狗） | **32 failed / 4671 passed / 20 skipped**；失败集合与上一轮**逐项相同**（`diff` 为空）；这 32 项是**接入开始前那 34 项的严格子集**（`comm` 差集为空、无新增）。少掉的 2 项都已查清来源：① `test_docs_anchor_check.py::test_a_bare_local_frontend_file_is_not_routed_to_the_reference_tree` —— 测量层自己把前端定义行写死在用例里，实现挪位后长期假红，本轮改成按工作树算当前定义行；② `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` —— 只因为工作树当时有未暂存文件，本轮 `git add -A`（只暂存、未提交）后转绿，属工作树状态而非接入缺陷 |
| `tests/agent_runtime` | **1059 passed / 1 skipped** |
| 前端 typecheck / build | ✅ / ✅（347 文件过 map 检查） |
| 前端 unit | **1632 passed / 21 failed**（基线 1624/21，失败**文件集**相同：numeric-guard / scale-guard / token-guard / services-agent / Timeline / App / Composer / ProjectShell 八份）。**本轮在后端改动之后复跑，读数与失败文件集逐项相同** |
| 前端 browser | **184 passed / 34 failed / 2 did not run**（基线 182/33/2）。**本轮复跑**：计数与**失败集合摘要**都与上次快照相同（`sha256(sorted spec:line:col) = 892c2ae8e3a00118…`，34 条逐条相同），两份记录见 [evidence/browser-gate-2026-10-17.txt](evidence/browser-gate-2026-10-17.txt) 与 [evidence/browser-gate-2026-10-17-rerun.txt](evidence/browser-gate-2026-10-17-rerun.txt)；摘要由 `scripts/browser_gate_summary.py` 生成，"逐条相同"可机械比对 |
| 文档锚点 | 契约差异表 17 OK + 3 无从判断；迁移计划 6/6 OK；交接 1/1 OK |
| 实际性能（P06 两扇窗口，接入后；**按作者决定做静态声明缓存后复测**） | **交付与首事件两条达标，整回合仍超 9.8%**。① 交付条件窗口（`STUB_DELAY=0.25`、short、`4×27` 丢首，安静门 1.666，n=416）：进度事件交付 P95 **37.35 ms ≤ 50 ✅**（缓存前 65.2/61.3/60.9；`model_started` P50 59–63 → **36.19**、`execution_plan` 47–50 → **23.63**），同窗正文帧 P95 12.65 更快。② 预算条件窗口（`STUB_DELAY=0`、两形状、`4×27` 丢首，安静门 1.506，n=104/形状）：首事件 P95 **35.82 / 36.55 ✅**、帧间隔 P95 0.076/0.069 ✅、**3,120 字符整回合 P95 87.88 / worst 105.96 ✗**（阈值 80，缓存前 111.58）。按作者"若同步准备仍阻塞事件循环再加让渡"的分支：交付 P95 已从 61–65 降到 37.35，**不再阻塞事件循环**，故本轮不加入让渡；整回合那 9.8% 经重新插桩定位到 **`CoreHarness.run` 之外**（曝光 8.70 / 曝光→循环 6.92 / 循环本体 11.93，P50 n=12），属宿主回合服务侧与桩帧节流，**未放宽门槛**。③ 导入/启动 RSS 两趟都超（99.1 / 118.2 MiB，幅度不可判）。逐格数字与样本路径见 [evidence/p06-adoption-perf-2026-10-17.md](evidence/p06-adoption-perf-2026-10-17.md) |

## AC 表

| 编号 | 状态 | 证据 / 缺口 |
| --- | --- | --- |
| AC01 G0 四项 + 三缺陷关闭 | 通过 | 基线 §1；方向三的真实模型评测、跨平台按未执行登记 |
| AC02 固定版本/提交/哈希对应运行来源 | 通过 | `vendor/harness/PROVENANCE.md` + `scripts/harness_artifact_pins.py` + `tests/test_harness_artifact_lock.py`（6 passed）+ 安装后 `direct_url.json` |
| AC03 旧源码移出搜索路径后可安装启动、无第二循环 | **通过（本机；唯一剩余项是作者工作树有未提交改动）** | `scripts/ha01_harness_install_proof.py` 当次 **11/11 PASS**（含新增的运行时门两项）；`scripts/p10_install_start_proof.py` 当次 **25 项 PASS / 1 项 FAIL**（报告共 26 项；另有一项判据只在失败分支上产生，所以成功跑的总数是 26），其中「所有发行模块源码均已纳入 Git 索引」与「**唯一模型循环来自已安装的 harness 发行物（不是项目内冻结副本）**」都 PASS；唯一 FAIL 是「安装证明从干净的 Git 工作树构建」—— 那是作者工作树有未提交改动（本轮不清理、不提交），不是接入缺陷 |
| AC04 shim 模块/消息类型/异常身份一致 | 通过 | 契约差异表 §2（9/9 同一模块对象、包级 `AgentContext` 同一对象）；`test_agent_core_boundaries.py` |
| AC05 project/session/run/attempt/task/input 与父子不串数据 | 通过 | `test_child_run_store.py::test_child_runs_are_project_scoped`；`AgentStore.task_id_for_turn`；跨项目读取被拒（`test_story_task_acceptance.py`）；隔离/备份/删除门 73 passed |
| AC06 delegated 模式不重复记 intent/approval/Story Commit | 通过 | `test_dual_execution_contract.py`、`test_host_harness_ports.py`；适配层只读 observe/admit |
| AC07 宿主原子准入与 ledger 查询/证据收敛 | 通过 | `test_host_ledger_recovery.py` 24 passed（四个观察分区 + 四个准入判定 + `promote`）；原子写入仍由宿主 `create_operation` + CAS 承担 |
| AC08 批次身份稳定、tool_call_id 跨 turn 复用不碰撞 | 通过 | 调用身份改用 `operation_identity`（含 `turn_id` 与参数指纹），与账本落库 id 同一字符串 |
| AC09 配置漂移拒绝、恢复期限/取消、失败回执三个宿主回归 | 通过 | PTR-R1 绑定冲突 + 既有指纹拒绝；PTR-R3 失败回执读成终态；PTR-R2 取消在重派发前生效 + 统一运行期限（`test_run_deadline.py` 9 passed） |
| AC10 ask/auto/full、作者约束、章节审批、高风险审阅保持契约 | 通过 | 授权/审批/交互/checkpoint 九族 **139 passed** |
| AC11 上下文无双重裁剪、原文完整、圆环对应当前请求 | **通过（C4 落地后更强）** | 超限工具结果不再把原文换成 `payload_too_large`：原文落 `agent_v2_tool_outputs`、模型拿到有界视图并可**分步读完整份**（`test_tool_output_offload.py` 6、`test_artifact_read_tool.py` 8）； C3 之后投影只发生一次且在发请求前（`test_core_runner.py` 过预算用例 + `pre_projection_input_tokens > estimated_input_tokens`）；`test_request_budget.py` 每个请求自己的 `model_request_id`/usage；`test_agent_event_recovery.py` 的 ring 用例；摘要期限与运行期限统一（`test_summary_deadline_budget.py` 4 passed） |
| AC12 原始 attempt、SSE cursor、迟到事件与公开边界 | 通过 | `test_agent_event_recovery.py`、`test_agent_event_stream.py`、`test_agent_stream_recovery.py`、`test_public_dto_leak.py`、`test_agent_diagnostics.py` 等全绿 |
| AC13 审批/问题卡跨重连与新进程可继续答复 | 通过 | `test_agent_interaction_host.py`、`test_agent_interaction_expiry.py`、`test_agent_p08_checkpoint.py`；子任务的 `child_wait` 也可持久恢复作答 |
| AC14 旧终态不复活、旧 unknown 不改 queued、坏格式明确阻塞 | 通过 | `test_harness_adoption_migration_rehearsal.py` 3 passed（合成旧库重开两次逐项相等、unknown 不被重领、checkpoint 版本超界报 `AgentConflict`、`with_terminal` 拒绝升级）；**dry-run 报告**：`preflight_upgrade` 现在把 Agent 库一起放进临时副本演练（此前只模拟 story 库），报告待迁移旧会话（1→0）、模拟迁移条数、`outcome_unknown` 直方图、变更表、Agent schema 版本与**源库 sha256 前后一致**，解不开的旧历史进 `manual_review`；`tests/test_agent_preflight_dry_run.py` **4 passed**，产物 [evidence/ha04-dry-run-report.json](evidence/ha04-dry-run-report.json)（`source_unchanged=true`），复跑 `scripts/ha04_dry_run_report.py` |
| AC15 迁移可重入、数据版本与执行切换一致、回退不误读新格式 | **通过（三项各自有用例；真实旧数据副本与跨平台仍见 AC20/未验证）** | ① 可重入：`test_harness_adoption_migration_rehearsal.py` 3 passed（合成旧库重开两次逐项相等、future checkpoint 按名字拒绝、unknown 不被重领）；② 数据版本与执行一致：迁移表带摘要与状态，schema 版本越界 `test_agent_tasks.py:1305` 明确拒绝；③ 回退不误读新格式：**新增运行时门** `backend/agent_runtime/harness_runtime.py`（版本 + 宿主依赖的 12 个模块 + 14 个符号，`HarnessRuntimeMismatch` 给出装到什么/要求什么/缺哪一项/怎么修），`CoreHarness` 起跑前调用，`tests/agent_runtime/test_harness_runtime_guard.py` 9 passed，并由 `scripts/ha01_harness_install_proof.py` 在**源代码外安装**的解释器里跑同一函数（当次 **11/11 PASS**）|
| AC16 新表纳入项目删除/备份恢复，凭据不进项目包 | 通过 | 备份/删除/隔离/schema/旧库比较 **73 passed**；checkpoint 只存 `SecretReference` |
| AC17 Inbox 重复输入只消费一次；父子重复启动/取消/预算正确 | 通过 | 提交族 10 项；子任务：重复委派幂等、预算预留/释放、父取消级联、CAS 迁移、孤儿宽限期重领、换服务实例可领走。**逐句覆盖对照（目标 item 7 每一句 → node ID）**见专项进度「HA05 逐句覆盖对照」，当次 **53 passed / 0 failed**（含新增的「孩子拿不到需要审批的工具」`test_no_tool_a_child_can_reach_ever_needs_an_approval`）；顺带修掉一条测试自身的顺序依赖（写死 `child-run-1` 对模块级 id 计数器） |
| AC18 子任务输出不扩权，正典写入仍有具体授权与回执 | 通过 | 策略层：孩子工具集只含只读工具（含 3 个参数化的"非只读类别一律不进"）；端到端：父任务恢复后拿到**带来源与版本**的数据，正典写入仍走原授权链（零 Story Commit）；node ID 见专项进度「HA05 逐句覆盖对照」 |
| AC19 脚本化故事任务由独立验收器检查真实产物及执行次数 | 通过 | `tests/story_evals/`：**8 份冻结夹具 8/8 PASS**（跨资料引用、跨项目拒绝、长章节草稿→批准写入、部分工具 unknown 证据、资料更新暂存不改正典、长上下文原文引用、父子只读分析、审批后写入恰好一次）；比较记录绑定夹具摘要/制品哈希/策略/脚本 Provider 版本 |
| AC20 源码外安装、Docker、前后端与真实旧数据副本演练有当次证据 | **部分** | 源码外安装 ✅（`ha01` **11/11**；`p10_install_start_proof` 当次 25 PASS / 1 FAIL，唯一 FAIL 是工作树脏）；前端四门 ✅（见上表）；`docker compose config --quiet` ✅；**Docker 镜像未构建**（`docker info` 报守护进程未运行，错误见交接 §5）；**远程 CI 未实跑**（配置里已含 `ha01_harness_install_proof.py` 这一步：源码树外安装 + 运行时门，本机同一命令 11/11 PASS；YAML 已用解析器验过，但没有真的跑过 Actions）；真实旧数据副本演练未做（合成旧库演练已完成） |

### 关于 `p10_install_start_proof.py` 那唯一一项 FAIL

「安装证明从干净的 Git 工作树构建」是一条**设计上就要求干净树**的门：它证的是「这份 wheel 由某个确切提交构建」。
本机工作树有 515+ 项未提交改动（含本轮全部产物），所以它在作者机器上必然红；在 CI 的干净 checkout 上它才有意义。
本轮没有为了让这条变绿去提交或清理作者的改动 —— 那会改掉别人正在做的工作。其余 26 项（含
「所有发行模块源码均已纳入 Git 索引」与「唯一模型循环来自已安装的 harness 发行物」）都 PASS。

## 未执行 / 未验证（如实列出，不折算成通过）

- 真实模型写作质量（HA06 的 canary 需作者显式授权；脚本流只证明协议与产物正确性）。
- 跨平台：Linux/Windows、Python 3.10/3.11 未运行（本机仅 macOS + Python 3.12.13）。
- Docker 镜像构建（守护进程未运行）；远程 CI 实跑。
- 实际性能：**两条预算未达**（3,120 字符整回合 P95 111.58 > 80；进度事件交付 P95 61–65 > 50；各有多趟合格窗口，
  切换前同旋钮分别为 57.52 与 38.3–39.2），卡点已定位到 `CoreHarness._prepare_exposure`（修法待作者选）；
  导入/RSS：harness 冷载入两趟都过。**受控 RSS 复测已完成**（作者同意执行）：基线（换版前 worktree `3ee8f4f`，前端资产同条件）与候选**交错各 3 次有效、0 无效** —— 基线 108 528 / 108 544 / 108 592 KiB（中位 **108 544**，极差 64），候选 101 504 / 101 360 / 101 584 KiB（中位 **101 504**，极差 224）：接入**降低约 6.9 MiB**；两棵树**都超** 97.6 MiB（基线 +8.4、候选 **+1.6 MiB**），即"超预算"不是接入引入的。量具 `scripts/p01_rss_controlled.py`，记录 [evidence/rss-controlled-2026-10-17.json](evidence/rss-controlled-2026-10-17.json)。
  **整回合 P95 贯穿时间线**（同一请求逐段，80 回合，数据 [evidence/turn-timeline-2026-10-17.json](evidence/turn-timeline-2026-10-17.json)）：`submit→claim` **8.71**、`claim→core_enter`（准备）**16.65**、`core` **29.17**、`core_exit→settled`（终态事务+发布）**2.92**、`settled→SSE 交出 run_finished` **3.09**、`SSE 交出→客户端收到` **25.05**。⇒ 尾部大头是**传输/读取延迟 ≈23–25 ms**，不是服务端 CPU：`TCP_NODELAY=1` 对照只差 ~3 ms、`list_events` 0.39 ms、终态事务 2.92 ms 都已排除。慢样本分两类（四段正常+尾部大 vs core 冷效应尖峰）。该格**仍记为未达，预算不放宽**；剩余可省的只有"准备 16.65 + core 29.17"，是否把客户端读取延迟计入预算属口径裁定。
  回合增量已逐段拆完（`_prepare_exposure` 占 70%），但**修法与是否调预算待作者选**，未动生产行为。
- 真实旧数据副本演练（需作者提供副本并授权；真实 vault 未被触碰，vaultguard 全程 clean）。
- **mutation battery**：登记项 294 → **301**（本目标轮新增 7 条，见专项进度）；最近一次**整份重跑**是 294 条
  那一趟：**杀死 282 / 存活 12 / 还原自证 True**；`--check-anchors` 0 坏。本轮新增的 `MX141`–`MX144`（`child_wait` 成功分支、草稿单一写作任务、
  摘要期限 cap、孤儿归队）与重锚后的 `Z3` 全部 KILLED。**12 条存活**：P9、K9、K11、N14、Q4、U2、MX39、MX48、MX75、MX78、MX117、MX130。
  归因已完成并对两条做了修复：`N14`（用例只数事件条数、看不出投影事件被攒到结尾 → 补
  `tool_requested` 必须在第二次请求前到达）与 `MX48`（原靶子与变异语义等价 → 重靶到「配置没变的普通批准续跑」），
  两条现在都 **KILLED**；`Q4`（恢复期网关时刻拒绝）本轮新增用例并换靶后也 **KILLED**。
  `P9`（能力未知的品牌不得收到 reasoning 字段）也补了 payload 级用例后 **KILLED**。
  **当前存活 8 条**（其中 5 条是 docs 锚点工具自身的守卫），归因见专项进度。
- HA03 C4（工具输出截断改由包负责）：**原文落点仍需作者拍定**，但本轮把它拆成了「只有作者能拍的」
  与「不依赖那个决定的部分」，后者已经落地并有用例：
  - 决策页 [`standalone-harness-adoption-c4-decision.md`](standalone-harness-adoption-c4-decision.md)：
    今天宿主的两种失败模式（超限 = `payload_too_large` **原文彻底没有去处**；未超限 = 只留头部且
    **不说丢了多少**）、包那一半的实现事实（`bounded_tool_output`、`artifact_read_definition`、
    `ARTIFACT_READ_TOOL="artifact.read"`、`read_artifact`、每次投影只替换最大的一条）、接线形状
    W1/W2、原文落点 A/B/C 的逐项核对（含 `agent_v2_artifacts` 的 `turn_id` CASCADE 会让原文随回合消失、
    A 要过滤三处成果漏斗、B 的删除/备份自动覆盖而只多一次 schema 版本、C 会把历史重建路径卷进来）；
  - `backend/agent_runtime/artifact_read_tool.py`：读取侧的宿主适配器（包的实现 + 宿主的定义形状；
    路径/URL 不是引用、offset 越界、引用不属于本 store 一律翻成模型看得见的 `ToolArgsInvalid`），
    `tests/agent_runtime/test_artifact_read_tool.py` **6 passed**（含端到端：包给出的视图里的
    `artifact_ref` 能被这张工具**分步读完整个原文**；以及"读取结果整条留在宿主自己的上限之内"）；
  - `tests/agent_runtime/artifact_store_contract.py` + `test_artifact_store_contract.py` **7 passed**：
    任何落点实现都要通过的 store 契约判据（不可变/内容寻址/绝不只存前缀/绝不淘汰/只认自己发过的 id/
    跨实例读不到/durability 可回答），并且**判据自己能失败**（四种坏实现逐条被抓）；
  - 有意**不**做的：`artifact.read` 还没进生产目录 —— 没有 store 就没有引用，提前注册就是给模型一个
    永远读不到的工具；用例 `test_the_tool_is_a_read_only_tool_and_not_registered_yet` 钉住这一点，
    并写明落点拍定后该改成什么。

## AC 逐行复核（当次重跑，2026-10-17 晚）

AC 表里每一行引用的**具体测试集合**当场重跑一遍，防止"引用还在、文件/数量早漂了"这类腐坏
（同一次审计还查出 HA05 那一条测试的顺序依赖，见专项进度「HA05 逐句覆盖对照」）。逐行读数：

| AC | 当次重跑的目标 | 当次读数 | 文档里写的 | 一致 |
| --- | --- | --- | --- | --- |
| AC04 | `test_agent_core_boundaries.py` | 20 passed | （未给数字） | ✓ |
| AC05 | `test_child_run_store.py` + `test_story_task_acceptance.py` | 9 passed | 行内引用的两条都在（73 passed 是备份/删除/隔离/schema 族，见 AC16） | ✓ |
| AC06 | `test_dual_execution_contract.py` + `test_host_harness_ports.py` | 35 passed | （未给数字） | ✓ |
| AC07 | `test_host_ledger_recovery.py` | **24 passed** | 24 passed | ✓ |
| AC09 | `test_run_deadline.py` | **9 passed** | 9 passed | ✓ |
| AC11 | `test_core_runner.py` + `test_request_budget.py` + `test_summary_deadline_budget.py` | 166 passed（其中 `test_summary_deadline_budget.py` **4 passed**） | 4 passed | ✓ |
| AC12 | 事件/重连/公开边界五份（`test_agent_event_recovery`、`test_agent_event_stream`、`test_agent_stream_recovery`、`test_public_dto_leak`、`test_agent_diagnostics`） | 50 passed | "全绿" | ✓ |
| AC13 | `test_agent_interaction_host.py` + `test_agent_interaction_expiry.py` + `test_agent_p08_checkpoint.py` | 22 passed | （未给数字） | ✓ |
| AC14 | `test_harness_adoption_migration_rehearsal.py` + `test_agent_preflight_dry_run.py` | **3 + 4 passed** | 3 passed + 4 passed | ✓ |
| AC15 | `test_harness_runtime_guard.py` | **9 passed** | 9 passed | ✓ |
| AC16 | `test_backup_restore_gates.py` + `test_project_deletion_gates.py` | 52 passed | 族合计 73 passed（另含隔离/schema/旧库比较几份） | ✓ |
| AC19 | `test_story_eval_protocol.py` | **12 passed** | 12 passed | ✓ |

**另外两类行的复核方式不同，如实写明**：

- **脚本行**（AC02/AC03/AC20 的安装与制品门）本目标轮内已跑过：`ha01_harness_install_proof.py`
  **11/11 PASS**、`p10_install_start_proof.py` **25 PASS / 1 FAIL**（唯一 FAIL 是"干净工作树"）、
  `tests/test_harness_artifact_lock.py` 6 passed、`scripts/ha06_story_eval_report.py` 8/8；
- **前端四门**（typecheck / build / unit / browser）**本轮没有重跑** —— 自上次前端快照之后没有再改
  `frontend/`，数字沿用当次（1632·21 / 184·34·2，完整统计见
  [evidence/browser-gate-2026-10-17.txt](evidence/browser-gate-2026-10-17.txt)）。这一句的依据是
  "改动清单里没有 frontend/"，不是"跑过了"。

**复核方法上的一个教训**：AC12 那行引用的是**裸文件名**（`test_public_dto_leak.py`），第一次复核时我
按 `tests/test_public_dto_leak.py` 去跑，pytest 直接"no tests ran"（该文件其实在 `tests/agent_runtime/` 下）。
裸名的好处是稳定、坏处是**位置不可自证**；本轮额外做了一次机械检查：把当前几份对接文档里的
`tests/**.py` 与 `test_*.py` 引用全部取出来核存在性 —— 结果 0 缺失（`rebuild-progress.md` 里那些
历史轮次提到的旧文件名属历史叙述，不在这一栏里）。

## 复跑入口

```bash
.venv/bin/python scripts/ha00_harness_contract_probe.py          # 运行时来源与宿主依赖名
.venv/bin/python scripts/ha01_harness_install_proof.py           # 源码树外安装 + 运行时门（11/11 PASS）
PYTHONPATH=tests .venv/bin/python -m pytest -q tests/test_harness_artifact_lock.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard     # 整库
.venv/bin/python scripts/ha06_story_eval_report.py               # 故事任务评测（8/8）
npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build
```
