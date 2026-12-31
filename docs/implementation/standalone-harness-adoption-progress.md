# 独立 Harness 0.2.0a1 接入：专项进度

日期：2026-10-17（Asia/Shanghai）。执行者：pi / regular goal。
权威计划：[2026-10-16-yanxu-harness-release-adoption-plan.md](../superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md)。
**交接入口**：[接入交接说明](standalone-harness-adoption-handoff.md)（制品锁定、已交付分片、未完成项与复跑命令）。
**HA03 分片计划**：[包内上下文机制迁移计划](standalone-harness-context-migration-plan.md)。
**逐项验收**：[AC01–AC20 验收记录](standalone-harness-adoption-acceptance.md)（含未执行门清单与复跑入口）。

**2026-10-18 子 Agent 接续裁定**：HR 修复已交付，当前定向复核 67 passed、vaultguard clean；**HA05 子 Agent 仍部分完成**。以[2026-10-18 修订的 SA00–SA09 方案](../superpowers/plans/2026-10-17-story-subagent-implementation-plan.md)为唯一接续入口：先完整子运行底座，再只读协作首版，26 项首版 AC 通过前不关闭；后续自有草稿、受限业务写入、多层委派按 12 项分期条件验收。既有代码和 HR 修复复用，不再沿用“功能面全部完成”的历史摘要。

| 阶段 | 状态 | 当次证据 |
| --- | --- | --- |
| G0 前置核对 | **通过**（真实模型评测/跨平台仍登记为未执行） | [基线](standalone-harness-adoption-baseline.md) §1 |
| HA00 宿主基线与契约差异 | **完成** | [基线](standalone-harness-adoption-baseline.md)、[契约差异表](standalone-harness-adoption-contracts.md)、`scripts/ha00_harness_contract_probe.py` |
| HA01 发行包与构建来源切换 | **完成**（D1/D2 已桥接；通用上下文机制仍未接入 → HA03） | [进度 §HA01](#ha01-发行物与构建来源切换)；`tests/test_harness_artifact_lock.py` 6 passed；`scripts/ha01_harness_install_proof.py` 仓库外安装 9 项全 PASS |
| HA02 运行/存储/授权/账本适配 | **完成**（强恢复契约、调用身份、取消边界、证据提升、统一运行期限、三个 PTR 宿主回归） | [契约差异表 §9](standalone-harness-adoption-contracts.md) §9；账本 24 passed（含 `promote`）；期限 9 passed；授权/审批/交互/checkpoint 族 139 passed |
| HA03 上下文、事件与诊断适配 | **部分完成**（属性已逐项复跑；包的通用上下文机制仍未接入） | 上下文/事件/诊断/DTO 族 **186 passed**（14 个文件）+ 事件流/交互线 11 passed；缺口见下 |
| HA04 旧记录迁移与回退演练 | **部分完成**（合成旧库重开演练已做；跨引擎旧库演练需 pre-P10 worktree） | `tests/test_harness_adoption_migration_rehearsal.py` 3 passed；备份/删除/隔离/schema/旧库比较 **73 passed**；回退矩阵见契约差异表 §12 |
| HA05 持久任务与 subagent 产品接入 | **部分完成**（既有 S1–S4、长任务与 HR 修复保留；子运行独立持久身份/租约、生产根预算、共享单槽等待、单孩子取消和真实进程恢复待 SA 首版验收） | 历史测试切片见契约差异表 §16；本次 67 项为 HR 定向复核。后续以 SA-AC01–26 和原长任务退出条件逐项关闭，不能只引用历史数量 |
| HA06 故事任务评测与最终交付 | **部分完成**（计划 §11 第一批任务已全部有冻结夹具；真实模型质量与版本对照仍缺） | `tests/agent_runtime/test_story_eval_protocol.py` 12 passed；`scripts/ha06_story_eval_report.py` 8/8 PASS；见契约差异表 §15 |

## HA01：发行物与构建来源切换

发行物随仓库提供，只用那一个版本；旧源码树退成冻结历史。

- **锁定**：`vendor/harness/`（wheel + `PROVENANCE.md` + `SHA256SUMS` + 许可证材料），
  pin 在 `scripts/harness_artifact_pins.py`（版本 `0.2.0a1`、wheel sha256 `e61c3019…ab61a`、
  来源提交 `20731b1…`）；依赖改钉 `yanxu-harness==0.2.0a1`（`pyproject.toml`、`requirements.txt`）。
- **唯一安装入口**：`scripts/build_harness_wheel.py` 改为「校验 + 投放」，不再现场打包旧源码；
  `Dockerfile` 改 `COPY vendor/harness`，CI 两处说明同步（4 个 workflow 步骤仍调同一个脚本）。
- **门**：`tests/test_harness_artifact_lock.py`（6 项：digest、投放、依赖钉死、无构建路径再选旧源、
  运行时导入位置、发行目录只放这一份）。
- **源码外安装**：`scripts/ha01_harness_install_proof.py` 在临时 venv 离线装 wheel 并核对
  版本/导入位置/`sys.path` 无冻结副本/循环入口/消息 codec/`prepare_context` 存在 —— 9 项全 PASS。
- **旧路径身份**：`backend.agent_core` 9 个子模块与 `yanxu_harness.core.*` 仍是同一模块对象（AC04 部分）。
- **权威声明同步**：`RTK.md` §5、`docs/architecture/agent-core-contract.md` R6.1、
  `backend/agent_core/__init__.py`、`backend/agent_tool_outcomes.py`；
  `tests/test_agent_core_boundaries.py` 的「权威源码扫描位置」与 `test_provider_registration.py` 的
  `agent_loop.py` 哈希目标改到**运行时实际导入**的那棵树。
- **D1/D2**：见[契约差异表](standalone-harness-adoption-contracts.md) §7。桥接后广域复测：
  `tests/agent_runtime` **940 passed**，`tests/test_agent_*.py` 与 A 侧既有失败集合逐项相同（§§待 HA01 收口记录）。
- **工具同步**：`p02_mutation_proof.py` 对冻结副本条目加了范围判定（默认不计入并明面印数）；
  `p10_install_start_proof.py` 的循环来源断言改成对着发行物核。

尚未做（HA02–HA06）：Docker 镜像真实构建（本机只跑了 `docker compose config --quiet`）、
远程 CI 实跑、旧会话迁移与产品验收。

## 0. 开工环境

- 分支 `codex/heroui-settings-trial`，HEAD `543d59973f8553127ae6626df7c7269d49bd6212`，开工时
  `git status --porcelain` **515 项**（含 194 未跟踪）—— 一项都没回滚。
- `.venv/bin/python` = Python 3.12.13（Darwin arm64）；`yanxu-harness==0.2.0a1`
  来自 `build/harness-0.2.0a1/artifacts/yanxu_harness-0.2.0a1-py3-none-any.whl`
  （sha256 `e61c3019…ab61a`，来源提交 `20731b1…`）。
- 未重启作者服务；未调用真实 Provider/Jev/canary；未读真实 `data/.storyide/`（vaultguard 全程 clean）；
  未运行 mutation battery（共享树没有并发重写）。

## HA00 结果摘要

**G0 满足**：四方向验收与 PTR-R1/R2/R3 关闭的文档与发行证据齐备，可安装发行物在案；
方向 3 的真实模型任务评测、Linux/Windows、Python 3.10/3.11 仍登记为未执行，不据此宣称。

**当前宿主 ↔ 0.2.0a1 的两处硬冲突**：

1. **D1**：`AgentLoopConfig.project_context` 在 B 中被移除 → `backend/agent_runtime/runner.py:2281`
   每回合抛 `TypeError`，回合以 `agent_failed` 结束。实测 **258 项以上**既有测试因此转红
   （`tests/agent_runtime` 168、`tests/test_agent_*.py` 90+）。B 的替代是
   `prepare_context(RequestPreparation)`。
2. **D2**：`yanxu_harness.core.agent_loop._run_loop` 被移除，
   `tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation`
   直接 `AttributeError`。

**仍然成立的部分**：`backend.agent_core` 9 个旧路径子模块与 `yanxu_harness.core.*` 是同一模块对象；
工具网关/审批端口（`test_dual_execution_contract.py`、`test_host_harness_ports.py`）、事件恢复、
备份/删除门、`tests/agent_core`（188）与计划 §13 第二组（103）在 B 下全绿。

**尚未切换的入口**（HA01 范围）：`pyproject.toml`/`requirements.txt` 仍声明 `>=0.1.0a1`；
`Dockerfile` 与 `.github/workflows/quality.yml`（4 处）仍从 `packages/agent-harness` 现场打 wheel；
`scripts/build_harness_wheel.py` 仍以项目内旧源码为唯一打包源。

## AC01–AC20 状态（计划 §12）

「通过」只认当次运行证据；未执行的门如实记为未开始，不用包内通过数替代。

| 编号 | 状态 | 证据 / 缺口 |
| --- | --- | --- |
| AC01 G0 四项 + 三缺陷关闭 | 通过（范围见上） | 基线 §1；真实模型评测未执行已登记 |
| AC02 固定版本/提交/哈希对应运行来源 | 通过（安装/构建/CI/Docker 静态面） | `vendor/harness/PROVENANCE.md` + pins + `tests/test_harness_artifact_lock.py`；Docker 只跑 `compose config`，镜像未构建 |
| AC03 旧源码移出搜索路径后可安装启动、无第二循环 | 通过（本机） | `ha01_harness_install_proof.py` 当次 **11/11**（新增运行时门两项）；`p10_install_start_proof.py` 当次 **25 PASS / 1 FAIL**（「源码均已入索引」「唯一循环来自发行物」均 PASS；唯一 FAIL 是作者工作树有未提交改动，不是接入缺陷） |
| AC04 shim 模块/消息类型/异常身份一致 | 通过 | 契约差异表 §2（9/9 同一模块对象、包级 `AgentContext` 同一对象）；D2 已在 `test_agent_core_boundaries.py` 重锚 |
| AC05 project/session/run/attempt/task/input 与父子不串数据 | 通过 | 子任务行按 `project_id` 隔离（`test_child_run_store.py::test_child_runs_are_project_scoped`）；写作任务映射来自 `agent_v2_task_batch_items` 的回合绑定（`task_id_for_turn`）；跨项目读取被拒（`test_story_task_acceptance.py`）；数据库隔离/备份/删除门 73 passed |
| AC06 delegated 模式不重复记 intent/approval/Story Commit | 通过 | `test_dual_execution_contract.py`、`test_host_harness_ports.py`（双路/一次性写入）、新增账本用例；适配层**不写**账本（只读 observe/admit） |
| AC07 宿主原子准入与 ledger 查询/证据收敛 | 通过 | 四个观察分区 + 四个准入判定 + **证据提升 `promote`** 均已实测（24 项）；原子写入仍由宿主 `create_operation` + CAS 承担 |
| AC08 批次身份稳定、tool_call_id 跨 turn 复用不碰撞 | 通过 | 调用身份改用 `operation_identity`（含 `turn_id` 与参数指纹），与账本落库 id 同一字符串；`test_the_harness_gateway_delegates_to_the_host_and_runs_once` 等仍绿 |
| AC09 配置漂移拒绝、恢复期限/取消、失败回执三个宿主回归 | 通过 | PTR-R1：绑定冲突拒绝 + 既有指纹拒绝；PTR-R3：失败回执读成终态；PTR-R2：取消在重派发前生效 + **统一运行期限**（派发前拦截/在途取消/跨进程沿用，`test_run_deadline.py` 9 passed） |
| AC10 ask/auto/full、作者约束、章节审批、高风险审阅保持契约 | 通过（当次运行） | `tests/test_agent_authorization.py`、`test_agent_approval_baseline.py`、`test_tool_access_authorization.py`、`test_tool_access_acceptance.py`、`test_agent_admission.py`、`test_agent_interaction_host.py`、`test_agent_interaction_expiry.py`、`test_agent_p08_checkpoint.py`、`test_interaction_wire_contract.py` 共 **139 passed** |
| AC11 上下文无双重裁剪、原文完整、圆环对应当前请求 | 通过（宿主自有机制 + 桥接） | `test_core_runner.py`（投影一次、原始归档完整、预算 DTO）、`test_request_budget.py`（每个请求自己的 `model_request_id`/usage 归属）、`test_agent_context_compression.py`（确认后 checkpoint 进入下一次模型调用且不删可查历史） |
| AC12 原始 attempt、SSE cursor、迟到事件与公开边界 | 通过（当次运行） | `test_agent_event_recovery.py`、`test_agent_event_stream.py`、`test_agent_stream_recovery.py`、`test_public_dto_leak.py`、`test_agent_diagnostics.py`、`test_agent_author_workflow_diagnostics.py` 均绿 |
| AC13 审批/问题卡跨重连与新进程可继续答复 | 通过（当次运行） | `test_agent_interaction_host.py`、`test_agent_interaction_expiry.py`、`test_agent_p08_checkpoint.py`（旧形状暂停→答复→续跑） |
| AC14 旧终态不复活、旧 unknown 不改 queued、坏格式明确阻塞 | 通过 | 合成旧库重开两次逐项相等、`claim_attempt` 对 unknown 回合返回 None、checkpoint 版本超界报 `AgentConflict`、`with_terminal` 拒绝升级（`tests/test_harness_adoption_migration_rehearsal.py` 3 passed） |
| AC15 迁移可重入、数据版本与执行切换一致、回退不误读新格式 | 部分 | 宿主迁移表 `agent_db_migrations(…, source_sha256, row_summary_json)` 本身带摘要与状态；**但本次发现：只回退 wheel 不行**（宿主已 import 0.2.0a1 的新词汇），回退必须代码+制品同步（契约差异表 §12） |
| AC16 新表纳入项目删除/备份恢复，凭据不进项目包 | 通过（当次运行） | `test_backup_restore_gates.py`、`test_project_deletion_gates.py`、`test_agent_database_isolation.py`、`test_agent_store_schema_split.py`、`test_legacy_vault_comparator.py` 共 **73 passed**；checkpoint 只存 `SecretReference`（`envelope.py`） |
| AC17 Inbox 重复输入只消费一次；父子重复启动/取消/预算正确 | 通过 | 提交族幂等 10 项；子任务侧：重复委派幂等（`start` 拿回同一条）、预算预留/释放、父取消级联、CAS 迁移、驱动领取语义全部有当次用例；**孤儿孩子**按只读语义在宽限期后重领（§18「孤儿与跨进程」），换服务实例也能领走 |
| AC18 子任务输出不扩权，正典写入仍有具体授权与回执 | 通过 | 策略层：孩子的工具集只含只读工具，写/改权限/命令/委派工具永不进入（S1 用例）；执行侧：端到端用例证明父任务恢复后拿到的是**带来源与版本的数据**，正典写入仍走原有授权链（本用例里零 Story Commit） |
| AC19 脚本化故事任务由独立验收器检查真实产物及执行次数 | 通过 | 冻结夹具 + 独立验收器 + 版本比较已落地（`tests/story_evals/`）：**八例**由验收器按真实产物判定（8/8 PASS：跨资料引用、跨项目拒绝、长章节草稿→批准写入、部分工具 unknown 证据、资料更新暂存不改正典、长上下文原文引用、父子只读分析、审批后写入恰好一次），比较记录绑定夹具摘要/制品哈希/策略/脚本 Provider 版本；另有手写验收 `test_story_task_acceptance.py` 3 passed。真实模型质量仍标为未验证 |
| AC20 源码外安装、Docker、前后端与真实旧数据副本演练有当次证据 | 部分 | 源码外安装：`ha01_harness_install_proof.py` 9/9 + `p10_install_start_proof.py`（只剩既有“工作树脏”两项）；前端：typecheck ✅、build ✅（347 文件过 map 检查）、unit **1632 passed / 21 failed**（基线 1624/21，失败文件集相同）、browser **184 passed / 34 failed / 2 did not run**（基线 182/33/2；完整统计见 `docs/implementation/evidence/browser-gate-2026-10-17.txt`）；`docker compose config --quiet` ✅；**未做**：远程 CI 实跑、真实旧数据副本演练；**Docker 镜像构建在本机不可执行** —— `docker info` 返回
`failed to connect to the docker API at unix://<HOME>/.docker/run/docker.sock: connect: no such file or directory`
（守护进程未运行），`docker compose config --quiet` 能过只是静态校验 |

## 未执行 / 环境边界（如实登记）

- 未运行真实 Provider canary（需作者显式授权）。
- **未构建 Docker 镜像**（`docker compose config --quiet` 已跑并通过）；远程 CI 未实跑。
- 前端门已跑（见契约差异表 §14）：typecheck ✅、build ✅、unit 1624 passed / 21 failed（既有基线 1617/21）、
browser 184 passed / 2 did not run（基线 182/33/2，**本次未逐条保存失败总数**）。
- **mutation battery 全量已跑（2026-10-17，独占工作树）：294 条 / 杀死 282 / 存活 12，
  `全部文件已按快照还原: True`**；`--check-anchors` 0 坏。本轮新增与重锚的 5 条（`MX141`–`MX144`、`Z3`）全部 KILLED。
  12 条存活：P9、K9、K11、N14、Q4、U2、MX39、MX48、MX75、MX78、MX117、MX130（5 条是 docs 锚点工具自身的守卫，7 条是运行时行为）。
  **归因未做**：这是这棵树状态下第一次全量跑，没有可比的同树基线，因此**不宣称**它们全是既有弱点；
  其中 `MX48` 已核实：它的目标用例是「批准后**绝不**拨回已停用的那套配置」，而变异把续跑改成不带
  冻结快照 → `plan_resume` 的配置指纹比对因此**不匹配、直接拒绝恢复**，用例仍然通过（它只断言「没拨旧配置」，
  不断言「恢复成功」）。所以那是**变异的作用面比用例的断言集更大**（另一层守卫把它挡住了），
  不是本轮弄丢的守卫。其余 11 条同理需要逐条核实，下一轮继续。
- **证据不要放进 `docs/implementation/fixtures/`**：那个目录被 `tests/test_commit_fixture_integrity.py`
  的「原件必须都有清理版」扫描，本轮把浏览器门统计放进去立刻红了一次；改放 `docs/implementation/evidence/`。
- HA05 S3b/S4 未做；HA06 的真实模型写作质量未验证（协议证明的是产物与协议正确性）。
- 广域基线里 A 侧第 5 块（12 个文件）被 900s 告警中断，A 侧未取全 → 「90 项只在 B 失败」是下界。
- HA05 第 4–6 层（父子任务）与 HA06 的评测协议未做，原因见契约差异表 §13：前者需要作者先定子任务的产品语义
  （谁能启动、可见资料/POV/工具/预算/工作区、界面呈现），否则只会造出没有产品入口的死代码路径。

## 本轮收口的聚焦门（当次）

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_harness_artifact_lock.py tests/test_harness_adoption_migration_rehearsal.py \
  tests/test_agent_durability.py tests/test_agent_event_recovery.py tests/test_backup_restore_gates.py \
  tests/test_project_deletion_gates.py tests/test_agent_submissions.py tests/test_agent_core_boundaries.py
# 1142 passed in 122.34s；vaultguard clean

# 整库（`-p vaultguard`）当次：34 failed / 4596 passed / 19 skipped
# 失败集合与接入开始前的整库运行逐项相同（comm 差集为空）；通过数 +78
```


## C4：决策页 + 读取侧适配器 + store 契约判据（本轮，原文落点仍待作者拍）

C4 被卡住的其实只有一件事：**工具结果的原文放哪**。本轮把它拆成两半，把不依赖那个决定的一半做完，
并把另一半压成一页可决策的材料。

**为什么先做读取侧**：包把两半都给了 —— 投影侧 `bounded_tool_output` 产出「头 + 尾 + 少掉多少 +
`artifact_ref=sha256:…`」的视图，读取侧 `yanxu_harness/tools/artifact_read.py` 就是视图最后一句
指向的那张工具（READ 效果、只认内容 id、分步切片并说明返回了哪一段）。宿主这边缺的**只有形状**，
而形状与落点无关：A/B/C 三种落点都要这张工具。所以先做它，不会因为决定变了而白做。

| 落地物 | 证据 |
| --- | --- |
| `backend/agent_runtime/artifact_read_tool.py` | `tests/agent_runtime/test_artifact_read_tool.py` **6 passed** |
| 任何 store 实现共用契约判据 | `tests/agent_runtime/artifact_store_contract.py` + `test_artifact_store_contract.py` **7 passed** |
| 决策页 | `docs/implementation/standalone-harness-adoption-c4-decision.md` |

**三条自我约束**（都写进了用例，不是注释里的愿望）：

1. **不重新实现读取**：切片、边界提示、细节字段全来自包的 handler；适配器只搬参数与结果。
2. **不放宽引用校验**：`artifact_ref` 先过 pydantic（路径/URL/随便一个字符串直接被拒），再过包的
   `read_artifact`；"台词里出现过这个路径"因此永远变不成一次读取。
3. **错误翻成模型看得见的错误结果**：路径、越界 offset、不属于本 store 的引用 → `ToolArgsInvalid`
   （"改好了再来"），不炸回合、不假装读到了东西。这三类是这个 handler 能撞到的**全部**契约错误
   （其余已在参数层被挡），所以这条映射是闭合的。

**有意不做**：`artifact.read` **不进生产目录**。没有 store 就没有引用 —— 提前注册等于给模型一个
永远读不到的工具，那是伪造成功。用例 `test_the_tool_is_a_read_only_tool_and_not_registered_yet`
正面钉住"现在不在目录里"，并在失败信息里写清落点拍定后该改成什么。

**写决策页时核对到的三件事**（都是读实现得到的，不是照文档抄）：

1. 宿主是在**工具执行那一刻**定形的（`backend/agent_tools.py` 的两处 `max_result_chars` 判定）：
   超限 → `payload_too_large(...)` 把整条结果换成错误对象，**原文彻底没有去处**；未超限 →
   `bounded_value` 结构性裁剪（丢键丢元素 + 字符串砍尾一个「…」），**不告诉模型丢了什么**。
   所以 C4 不只是"截得更聪明"，它同时消灭一次真实的原文丢失。
2. 包侧**不执行** `result_char_limit`：`yanxu_harness/tools/definition.py` 只声明与校验正数，
   包内没有任何地方拿它裁结果 —— 「截断由谁负责」今天完全在宿主手里，这也解释了为什么 C4 能
   在不动包的情况下分两步走。
3. 宿主那道老闸门**比包早**：读取结果必须整条（正文 + 段标注 + `next offset` 行）留在
   `max_result_chars` 之内，否则引用行会被砍掉、模型读到一半还不知道有下一段 —— 静默的原文丢失。
   `ARTIFACT_READ_RESULT_HEADROOM` 与那条用例就是为这个存在。


## 测量层两处修正（本轮，与本轮接入改动无关但必须记账）

1. **接入这一族的文档进锚点语料**：`scripts/docs_anchor_check.py` 的 `DEFAULT_DOCS` 末尾（`docs/DEVELOPMENT.md`
   之前，那条被 `test_the_record_entry_itself_is_inside_the_scanned_corpus` 按末位钉住）加入 8 份
   `standalone-harness-*` 文档。之前这一族的引用**全免检**，而这正是接入期间每轮都在加引用的那批文档。
   加入时顺手修掉两处：基线文档里「`test_agent_*.py` 这一类文件 90 项」这种**散文**被锚点正则误吃
   （改成文件名与数字不紧邻的写法）、以及一条已经漂移的行号引用
   （改成符号名 `backend/agent_service_projection.py#_runtime_context_projector`）。
   结果：锚点总数 3007 → **3064**（OK 2170 → 2214），exit 0。
2. **一条"既有失败"其实是测量层自己的死行号**：`tests/test_docs_anchor_check.py::test_a_bare_local_frontend_file_is_not_routed_to_the_reference_tree`
   把前端那份 stream 模块的第 145 行写死在用例里，而它要证的那个符号早已挪到 192 —— 于是它常年躺在"既有失败"里，
   谁也不知道它想证什么。现在改成**按工作树算当前定义行**（`EMPTY_PROJECTION_LINE`），要证的
   「这个路径解析到本工程而不是上游」照旧成立。该文件 **56 passed**。
   整库失败集合因此从 34 变 32：「接入后 = 接入前的失败集合」这句话的准确形式是
   **接入前的 34 项里，32 项仍然红，其余 2 项各有明确来源** —— 一项是本轮修掉的测量层死行号，
   另一项（`test_release_paths` 的 Dockerfile 拷贝面）只是因为工作树当时有未暂存文件，
   本轮 `git add -A`（只暂存、未提交）后转绿，属工作树状态而非接入缺陷。
   当次整库：**32 failed / 4642 passed / 20 skipped**（+16 通过 = 本轮新增的 store 契约 7、
   读取工具 6、p08 恢复期拒绝 1、provider payload 1，加上那条修好的测量层用例）。
   加完运行时门之后再跑一次：**32 failed / 4651 passed / 20 skipped**，失败集合与上一轮
   `diff` 为空（+9 = 运行时门那 9 条）。再加尺寸预算 3 条后第三次：**32 failed / 4654 passed /
   20 skipped**；HA04 dry-run 4 条落地后第四次：**32 failed / 4658 passed / 20 skipped**，
   四次失败集合 `diff` 均为空。


## HA04 补：发行物不一致时的**运行时**门（AC15 第三项从"分析过"变成"拦住"）

HA01 把发行物钉死，但那些门都在**构建期与测试期**：`vendor/harness/` 的摘要、依赖声明
`yanxu-harness==0.2.0a1`、`test_harness_artifact_lock.py`。跑起来之后没有任何东西检查
"现在 import 到的这一个"是不是被验收过的那一个 —— 换成别的版本照样 import，坏起来是随机
`TypeError`，而有些差异**不会崩**、只是行为不同。契约差异表 §12 当时把结论写成
"只回退 wheel 不行（宿主已 import 0.2.0a1 的新词汇）"，那句话此前**没有**任何用例支撑。

落地 `backend/agent_runtime/harness_runtime.py`：

- **三层**：① 分发元数据版本（`HARNESS_REQUIRED_VERSION`）；② 宿主真正依赖的 12 个模块还 import
  得进来；③ 14 个具体符号还在（同名不同实现最容易在这一步露出来，版本号比不出来）。
- 失败是 `HarnessRuntimeMismatch`：**显式状态**，消息给出装到什么、要求什么、缺哪一项、怎么修
  （指向 `vendor/harness/` 与 `scripts/harness_artifact_pins.py`）。"没装"与"装错了"是两种说法。
- **接在起跑前**：`CoreHarness.__init__`（四处构造点全覆盖），进程内只算一次（`lru_cache`）。
- **两处事实必须一致**：运行时门的 `HARNESS_REQUIRED_VERSION` 与制品 pin 的 `HARNESS_VERSION`
  由用例对齐（改一边必红），否则门量的是另一个发行物。
- **新增依赖不许绕过**：用例拿 `backend/**` 里所有 `from yanxu_harness…` 与核对表逐项对齐；
  以后新 import 一个 Harness 模块而忘了加进表，这条先红。
- **安装面也跑同一个函数**：`scripts/ha01_harness_install_proof.py` 新增第 5 步，在**源代码外安装**
  的一次性解释器里调用宿主自己的 `verify_harness_runtime`（当次 **11/11 PASS**，含"运行时常量
  与制品 pin 是同一份事实"）—— 不在这份脚本里另抄一份逻辑，两份逻辑会各自漂。

证据：`tests/agent_runtime/test_harness_runtime_guard.py` **9 passed**（版本不符点名两者、缺符号、
缺模块、没装、每进程只读一次、与 pin 一致、import 面覆盖、`CoreHarness` 真的调用它）；
`tests/agent_runtime` 整目录 **1086 passed / 1 skipped**；`ha01_harness_install_proof.py` **11/11 PASS**。

**也接进 CI 配置**：`.github/workflows/quality.yml` 的 `python` job 末尾新增
`python scripts/ha01_harness_install_proof.py`（紧跟量具门），让"源码树外安装 + 运行时门"在 CI 上
每次 checkout 都跑一遍。**远程 CI 本身仍未实跑**（本机无法执行 GitHub Actions）—— 这一条只到
"配置已包含该门，且同一命令在本机 11/11 PASS"，不折算成"CI 已验证"。


## C4 追加：尺寸预算量出来一个"不能只改一半"的坑（本轮）

写接线方案时先量了尺寸，结果推翻了原先写在决策页上的建议值：

| 保留量 | 视图文本 | 加宿主结果外壳 | 对默认上限 20,000 |
| --- | --- | --- | --- |
| head 18,000 + tail 1,500 | 20,047 | 20,450 | **超了** |
| head 16,000 + tail 1,500 | 18,047 | 18,450 | 装得下（余约 1,500） |

宿主在**工具执行那一刻**就有一道自己的上限（默认 20,000），而包的视图把 `artifact_ref` 写在
**最后一行** —— 超限时被砍掉的正好是它：模型既看不到全文，也不知道有全文，**静默**。所以
`head_chars=18_000` 只在与"把该工具的 `max_result_chars` 抬上去"一起决定时才成立；单独改一半
就是上面那一格。建议值已改为 `head 16_000 / tail 1_500 / max_chars 18_000`，算术由
`tests/agent_runtime/test_c4_bounded_view_budget.py`（**3 passed**）钉住。

**同一轮读实现还推翻了 W2**：宿主的 `max_result_chars` 闸门发生在执行那一刻，等投影跑到时
超限结果早被换成 `payload_too_large`（原文已不存在）、未超限的也被结构性裁过。W2 让包去截一段
**已经残缺的文字**，既救不回原文也说不清省掉的是谁的多少 —— 所以 **W1 是唯一能兑现 C4 承诺的形状**，
投影侧的 `ToolOutputPolicy` 只能当第二层保险。


## HA04 补齐：dry-run 报告把 **Agent 库** 也放进了演练（本轮）

契约差异表当时如实写着"HA04 的完整验收仍缺一份合成旧库 + dry-run 报告"。查实现时发现缺口比
"缺夹具"更具体：**`preflight_upgrade` 的临时副本里根本没有 Agent 库** —— 它只快照
`story.sqlite3`，然后 `_migrate_database(copied_root)` 在副本里**凭空建**一个空 Agent 库去跑
schema。于是旧会话的 transcript 迁移会不会动、有没有解不开的旧历史、`outcome_unknown` 的回合
还在不在，报告里一个字都不会出现。照着已有形状（副本 + 前后签名 + 源库摘要比对）补齐：

| 报告里的格 | 内容 |
| --- | --- |
| `legacy_sessions_pending_before/after` | 待迁移旧会话（演练后应为 0） |
| `simulated_migrations` | 每个会话模拟迁移的条数与 `legacy_history_incomplete` |
| `turn_status_counts_before/after` | 终态直方图（`outcome_unknown` 必须原地不动） |
| `changed_tables` | Agent 库在这一步会变的表（含 `agent_v2_transcript_entries`） |
| `schema_version_before/after/expected` | 读 `agent_v2_schema_meta`（`PRAGMA user_version` 恒为 0，读它等于没读） |
| `blocked_reason` | `legacy_history_undecodable` → 整份报告 `manual_review` |
| `source_sha256_before/after` | 源 Agent 库没被写过（与 story 侧同一判据） |

两个易错点写进了用例：① `legacy_history_incomplete` 对**每一次非空旧历史**都会置位（迁移自己
写下的老实标记），不能当成阻塞，阻塞只认"JSON 解不开"；② 解不开的会话在演练后会被标成 migrated、
不再出现在"待迁移"里，所以阻塞判定要用 before ∪ after，只看 after 会让这件事在报告里消失。

证据：`tests/test_agent_preflight_dry_run.py` **4 passed**（报告内容 + 源库 sha256 不变 +
可重入 + 解不开即阻塞 + 没有 Agent 库时如实说 not_present）、`tests/test_upgrade_workflow.py`
**12 passed**（既有 story 侧行为未变）、产物 `docs/implementation/evidence/ha04-dry-run-report.json`
（合成旧库：待迁移 1→0、模拟 2 条、`outcome_unknown` 1、变更表 5 张、`source_unchanged=true`）。


## 接入后的实际性能：P06 两扇窗口（本轮，一格未达预算）

接入目标 item 9 要求交付里带"实际性能结果"。`scripts/p06_perf_stream_baseline.py` 量的就是切换后的
唯一引擎（Python core + `OpenAICompatStreamFn`），口径按 §3.2 预算、§3.15 的分窗规则。四趟：

| 趟 | 窗口 | 安静门峰值 | 状态 |
| --- | --- | --- | --- |
| A1 | 预算（`STUB_DELAY=0`，脚本默认 3×9） | 1.593 | 合格但 `thin_sample=True`（n=24） |
| **B1** | **交付**（`STUB_DELAY=0.25`、short、`4×27` 丢首） | **1.733** | **合格**（n=416 进度配对，0 错配） |
| B2 | 交付复测 | 2.366 | 不作判定（留档） |
| **B3** | **交付复测（等 load 落到 1.42 再开采）** | **1.939** | **合格 → 复现**（n=416） |
| **B4** | **交付（`P06_READER=raw`，排除客户端缓冲）** | **1.313** | **合格**（n=416，结论同 B1/B3） |
| — | 插桩趟（2×9，用来看服务端真实的写/交时刻） | 1.42 | 合格（跑完还原生产文件） |
| **A3** | **预算（`STUB_DELAY=0`、两形状、4×27 丢首，与 §3.14 逐字同旋钮）** | **1.93** | **合格**（n=104/形状，0 失败） |
| A2 | 预算（§3.15 的合格条件，两形状） | 2.14 | 不作判定（留档） |

**判定（A3 拿到 n=104 合格样本后）**：首事件 P95 **34.05 / 34.20** ✅（门槛 40）、帧间隔 P95
**0.076 / 0.069** ✅（门槛 12）、**3,120 字符整回合 P95 111.58 / worst 128.35 ✗**（门槛 80；
切换前同旋钮 §3.14 = 57.52 / 67.79）；交付窗口三趟合格里**进度事件交付 P95 65.2 / 61.3 / 60.9 ✗**
（门槛 50；切换前 38.3–39.2），同趟正文帧 12.6–13.7 ms 反而更快。**两条未达同因**：插桩定位到
`CoreHarness._prepare_exposure`（P50 33.74 / P95 49.68 / worst 66.09 ms 的同步准备挡住事件循环），
整回合那 +54 ms 里这一段是最大的一块（尚未逐段拆完）。

**慢在哪**：`delivery_by_event_p50` 里只有 `model_started` 62.97 与 `execution_plan` 50.11 两个
事件慢，其余 1–9 ms；绝对到达时刻（POST→事件，n=104 中位数）与 2026-09-30 的旧样本比，
`run_started → model_started` 之间多了约 **+45 ms**，而首个可见反馈与首帧正文都没变慢。候选原因
（尚未插桩定位）：① 宿主 start 事件按 `("run_started", "model_started")` 成批冲刷
（`backend/agent_service_lifecycle.py#_run_turn`），两事件可能落到了不同冲刷批次；② 切换后派发前多了预算尺子与
账本 observe/admit。

**已复现**：B1 65.2 / B3 61.3 / B4（raw 读取器）60.9 —— 三趟独立合格窗口同向（差 ≤7%）。
B2（2.366）与预算窗口 A2（2.14）被脚本自己的安静门拦下，只留档。

**机制（插桩量出来的，不是推的）**：在 `backend/agent_service.py` 临时插三处探针（批写处记序号与时刻、
SSE 生成器每 `yield` 记时刻、`_drive_harness` 前记时刻）跑一趟，**跑完按 `/tmp` 备份还原并核 sha256 一致**
（`a4663367119261d8a2a3ef4ea5ed4d32c9d5bd364c522d935eaf38fcc7a1b07b`，`diff` 为空）：

- 服务端：`run_started#2` 与 `model_started#3` **同一次批写**，生成器**相隔 0.1 ms** 交出
  （commit +0.5 / +0.6 ms）；`execution_plan` 那批在 **+98 ms**；
- 服务端：批写 → 回合前言结束 **P50 11.68 ms**、批写 → `_drive_harness` **P50 11.73 ms**（n=108）；
- 客户端：`run_queued`/`run_started` 34.5/34.6 ms，`model_started`/`execution_plan` 92.6/93.3 ms。

于是：**应用层 0.6 ms 内把两帧都交给了传输层，第二帧却卡在冲刷 ~58 ms** —— 卡点不在"批写→派发"
（那只有 12 ms），只能在**派发之后**：`_drive_harness` → core 前言（上下文/预算/工具声明/请求体/
harness 侧构造，`execution_plan` 恰在这段结束才发，仓库里也记着它"改由 `CoreHarness._begin` 在整段
前言之后才发"）。已排掉的解释：事件生成得晚、客户端读取器缓冲（B4 raw 同结论）、批写→派发之间的宿主活
（12 ms）、等 fan-out 队列超时（默认 15 s，量级不对）。

**第二轮插桩把卡点量到函数**（同一套还原纪律：两个文件 sha256 一致、`diff` 为空、聚焦回归 93 passed）：

| 区段 | ms（P50 / P95 / worst，n=18） |
| --- | --- |
| `_drive_harness` 进入 → `_core_resume_ready` 返回 | 0.37 / 0.43 / 0.44 |
| `_core_resume_ready` → `CoreHarness.run` 进入 | 0.03 |
| `run` 进入 → `_begin` 返回（`execution_plan` 已交） | 0.88 / 1.09 / 1.13 |
| **`_begin` 返回 → `_prepare_exposure` 返回** | **33.74 / 49.68 / 66.09** |

即 `execution_plan` 在进入 `run` 后 0.9 ms 就交出，**挡住循环的是 `CoreHarness._prepare_exposure`**
（工具暴露/路由准备），它紧跟 `model_started` 之后跑，第二帧因此要等它跑完才冲刷。另量到：这段里
114 个工具每回合重建 `args_model.model_json_schema()` 合计 **16.0 ms**（pydantic 不缓存）。
**修法三条（缓存声明 / 定期让渡 / 移出事件循环）待作者选，未动生产行为。**

**导入/启动 RSS（同天两趟）**：`backend.agent_harness` 冷载入 **235.46 / 232.90 ms ≤ 388 ms 两趟都过**
（切换前基线 388.3 ms）；`backend.main` 603.43 / 635.01 ms（该格无门槛，切换前 555.0 ms）；
**启动后 RSS 两趟都超 97.6 MiB（99.1 / 118.2 MiB），两趟差约 19 MiB** → "超多少"不可判，需受控协议
（同会话连续 3 趟 + 同机同日对照），不记成"过"也不记成"确证未达"。

**回合内逐段拆解（第三轮插桩，跑完还原、sha256 一致）**：`_drive_harness` → 循环结束 P95 **68.86 ms**，
其中 **`_prepare_exposure` P50 33.34 / P95 48.44 / worst 68.02 ms（占 70%）**；`_begin`+路由提示 1.19、
exposure→循环 6.75、循环本体 12.10（P95 口径）。定位于其中的"114 个工具重建 JSON schema" = 16.0 ms。

**如实登记的边界**：没有为了变绿去改预算、改口径或删窗口；RSS 那一格差 1.5%，按"待复核"记而不是
"确证未达"；回合增量已逐段拆完（`_prepare_exposure` 占 70%）；RSS 那一格的两趟差 19 MiB，不写成"超 1.5%"或"超 21%"。逐格数字与复跑命令见
[`evidence/p06-adoption-perf-2026-10-17.md`](evidence/p06-adoption-perf-2026-10-17.md)。


## HA05 逐句覆盖对照（目标 item 7 的每一句 → 具体 node ID）

目标第 7 条列了七件事加最后一串边界。这一节把它们逐句对到**可复跑的 node ID**上（当次
**52 passed / 0 failed**，命令见文末），免得"覆盖了"停留在印象里。所有用例只用临时 vault 与脚本流，
不调真实 Provider。

| 目标里的那一句 | 用例 |
| --- | --- |
| 单任务→长任务→父子任务**逐层** | 单任务：`tests/agent_runtime/test_core_service_flow.py`（既有）；长任务：`test_chapter_draft_progress.py`、`test_story_job_progress.py`；父子：`test_child_*` 五份 |
| Inbox `input_id` 幂等与唤醒 | `test_agent_submissions.py::test_submission_is_durable_idempotent_and_binds_the_request_hash`、`::test_same_request_id_from_two_processes_schedules_one_preparation_and_turn`、`::test_final_turn_and_submission_queue_transition_share_one_transaction` |
| 业务 checkpoint 与 Run/task **权威游标唯一** | `test_chapter_draft_progress.py::test_only_one_cursor_so_a_gap_is_refused`、`::test_the_turn_task_binding_is_the_writing_task`、`test_story_job_progress.py::test_provenance_records_the_run_that_asked_for_the_job`、`::test_one_job_stays_one_job_when_two_runs_ask_for_the_same_work` |
| （作者定的）草稿归属不猜 | `test_chapter_draft_progress.py::test_a_draft_belongs_to_one_writing_task_and_keeps_its_source_session`、`::test_a_second_writing_task_cannot_take_the_same_draft`、`::test_continuing_a_task_is_explicit_and_never_guesses`、`::test_binding_a_legacy_draft_is_explicit_and_dry_run_writes_nothing`、`::test_a_stale_draft_version_is_a_named_conflict_not_an_overwrite`、`::test_two_drafts_under_one_task_are_an_explicit_ambiguity` |
| 子任务**显式启动** | `test_child_readonly_runner.py::test_start_registers_a_planned_child_and_runs_nothing`、`::test_execute_claims_the_child_then_settles_it_once` |
| 独立**上下文/POV/工具/预算** | `test_child_readonly_runner.py::test_a_read_only_child_runs_with_its_own_context_and_returns_a_sourced_result`、`::test_out_of_scope_material_is_refused`、`test_child_delegation_policy.py::test_the_child_only_gets_read_only_tools_from_the_parents_visible_set`、`::test_material_scope_is_the_intersection_and_out_of_scope_refs_are_refused`、`::test_the_budget_is_reserved_out_of_the_parents_remaining_allowance` |
| 结果**带来源与版本回传** | `test_child_readonly_runner.py::test_a_read_only_child_runs_with_its_own_context_and_returns_a_sourced_result`、`test_resume_batch_contract.py::test_a_child_wait_resumes_only_with_the_childs_result`、`test_child_delegation_tool.py::test_the_model_can_delegate_and_the_parent_sees_the_childs_result` |
| **不扩权** | `test_child_readonly_runner.py::test_a_child_never_receives_write_tools_or_the_delegation_tool`、`test_child_delegation_policy.py::test_a_parent_that_is_itself_a_child_cannot_delegate`、`::test_each_non_read_only_category_stays_out`（3 个参数化）、`::test_a_narrower_child_policy_can_forbid_children_entirely` |
| 重复启动 | `test_child_readonly_runner.py::test_a_second_start_with_the_same_identity_waits_for_the_same_child`、`::test_a_child_already_claimed_by_another_worker_is_not_run_twice`、`::test_a_repeated_delegation_reuses_the_recorded_child`、`test_child_run_store.py::test_a_repeated_delegation_returns_the_same_child_without_double_reserving` |
| 等待环 | `test_resume_batch_contract.py::test_a_child_wait_resumes_only_with_the_childs_result`、`::test_a_child_wait_without_a_result_keeps_blocking`、`test_child_run_driver.py::test_the_driver_runs_the_child_then_wakes_the_waiting_parent`、`::test_a_second_driver_pass_finds_nothing_to_claim_and_does_not_wake_twice` |
| 孤儿 | `test_child_run_driver.py::test_an_orphaned_running_child_is_reclaimed_with_a_new_attempt`、`::test_a_child_row_without_a_waiting_parent_is_still_executed` |
| 父取消 | `test_child_readonly_runner.py::test_a_cancelled_parent_stops_the_child_and_releases_the_reservation`、`test_child_run_driver.py::test_cancelling_a_waiting_child_releases_budget_and_wakes_the_parent`、`test_child_delegation_tool.py::test_the_http_cancel_route_stops_the_child_and_wakes_the_parent` |
| **子审批等待** | 正确形态**不是**让孩子等批准，而是孩子拿不到需要审批的工具：新增 `test_child_delegation_policy.py::test_no_tool_a_child_can_reach_ever_needs_an_approval`（逐个断言 `requires_approval is False`，并带反向对照证明"目录里确实有需要审批的工具"）；旁证 `::test_each_non_read_only_category_stays_out`（3 参数）+ `test_child_readonly_runner.py::test_a_child_never_receives_write_tools_or_the_delegation_tool`；等不到结果不冒充成功：`test_resume_batch_contract.py::test_a_child_wait_without_a_result_keeps_blocking` |
| 预算不足 | `test_child_readonly_runner.py::test_an_insufficient_parent_budget_is_refused_without_creating_a_child`、`::test_the_reserved_budget_bounds_the_child_turns`、`test_child_run_store.py::test_budget_reservations_accumulate_and_are_released_on_cancel`、`::test_a_failed_child_releases_its_reservation_but_keeps_what_it_spent` |
| 跨进程恢复 | `test_child_run_driver.py::test_a_child_registered_by_one_service_instance_runs_under_another`、`test_child_run_store.py::test_status_transitions_are_compare_and_set`、`::test_child_runs_are_project_scoped`（隔离） |

复跑（加"子审批等待"那条新用例后 **53 passed**）：

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q \
  tests/test_agent_submissions.py::test_submission_is_durable_idempotent_and_binds_the_request_hash \
  tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_run_driver.py \
  tests/agent_runtime/test_child_run_store.py tests/agent_runtime/test_child_delegation_policy.py \
  tests/agent_runtime/test_child_delegation_tool.py tests/agent_runtime/test_resume_batch_contract.py \
  tests/agent_runtime/test_chapter_draft_progress.py tests/agent_runtime/test_story_job_progress.py
```

**顺带修掉一个测试自身的顺序依赖**：`test_a_read_only_child_runs_with_its_own_context_and_returns_a_sourced_result`
原来写死 `rows[0]["result_source"]["child_run_id"] == "child-run-1"`，而子运行 id 由**模块级计数器**
`_CHILD_IDS` 发 —— 同一进程里先跑过别的用例就变成 `child-run-3`，于是"单独跑绿、成组跑红"。
现在与本次返回的 `payload["source"]["child_run_id"]` 逐字对上（比写死字面量更强：账本行与结果对不上照样抓）。


## 电池新增 7 条：把本轮新增的三处运行时保证也钉进变异测试（点名 7/7 KILLED）

接入轮新增了运行时门（`harness_runtime.py`）、dry-run 报告（`upgrade.py` 的 Agent 段）与 C4 读取侧
（`artifact_read_tool.py`）。它们在功能测试里都有判据，但**没有变异条目** —— 也就是说"把这段逻辑拆掉"
会不会被抓住，此前没量过。补上（电池登记 294 → **301**，锚点体检 0 坏）：

| 编号 | 变异（拆掉什么） | 靶子 | 结果 |
| --- | --- | --- | --- |
| MX201 | 运行时门对版本不符不再拦截（装错 wheel 照跑） | `test_harness_runtime_guard.py::test_a_different_installed_version_is_refused_by_name` | KILLED |
| MX202 | 不再核对符号（同名不同实现放行） | `::test_a_missing_symbol_is_caught_even_when_the_version_matches` | KILLED |
| MX203 | `CoreHarness` 起跑前不再调用这道门（门只活在测试里） | `::test_the_model_loop_checks_the_guard_before_it_runs` | KILLED |
| MX204 | dry-run 只看迁移后的状态（解不开的旧历史不再阻塞） | `test_agent_preflight_dry_run.py::test_an_undecodable_legacy_history_blocks_instead_of_passing_as_empty` | KILLED |
| MX205 | dry-run 把 Agent schema 版本读成"问不出来"（`PRAGMA user_version` 恒为 0 那个坑） | `::test_the_dry_run_reports_what_would_change_and_writes_nothing` | KILLED |
| MX206 | `artifact.read` 不再把契约错误翻成模型看得见的参数错误（一炸到底） | `test_artifact_read_tool.py::test_a_reference_from_another_store_is_an_error_result_not_a_crash` | KILLED |
| MX207 | `artifact.read` 去掉结果余量（读数会被宿主自己的闸门砍尾） | `::test_the_read_result_stays_inside_the_hosts_own_per_tool_limit` | KILLED |

**当次点名跑 7/7 KILLED、还原自证 True**（`git diff --name-only backend/` 为空）。
两条加条目时的坑也记下：① `MX205` 的锚点第一版选的是单行 `if "agent_v2_schema_meta" in tables:`，
它在 `upgrade.py` 里以**子串**形式出现两次（另一处多缩进四格），锚点体检当场报"多处同文"——改成跨两行的
锚点才唯一；② 条目文本里的 `\n` 要写成 `\n` 字面量（脚本自己存锚点），写错就永远匹配不上。


## 作者拍定后的落地：C4（B 表 + W1）与性能缓存（2026-10-17 晚）

### C4：原文落 B 表、执行时定形（已完成）

| 落地点 | 内容 |
| --- | --- |
| `backend/agent_store_schema.py#create_tool_output_tables` | `agent_v2_tool_outputs`（Agent schema **25 → 26**）：`PRIMARY KEY(project_id, session_id, artifact_id)`、`FOREIGN KEY(session_id) … ON DELETE CASCADE` |
| `backend/agent_store.py` | `put_tool_output` / `get_tool_output` / `holds_tool_output`（内容寻址、按会话隔离） |
| `backend/agent_runtime/tool_output_store.py` | `AgentToolOutputStore`（实现包的 `ArtifactStore`，`durability=DURABLE`）+ `bounded_view_for_result`（按工具自己的上限等比缩放） |
| `backend/agent_tools.py#_offloaded_tool_result` | **执行那一刻**先存原文再换视图；两处结果上限判定都接上；存不下就退回 `payload_too_large` |
| `artifact.read` | 已进生产目录（`session_artifact_read_tool`：store 由**调用时的会话**现造），并在路由目录登记 `context.artifact` 能力行、扩展归 `workspace`、`ToolCapabilityId` 同步 |

**迁移与删除/备份**：新表走既有前缀扫描删除（`agent_v2_`）与同一 `agent.sqlite3` 快照备份，无需额外门；
降级守卫按"列是否齐全"区分"迁移中途崩掉"与"完整新库被调低版本号"，所以 v2–v7 那批升级夹具照旧通过。

**库形金样本（`tests/agent_store_schema_shape.json`）的更新是可核对的**：重录前后逐项比对，差异**恰好**
是 `+ table agent_v2_tool_outputs`、`+ index idx_agent_v2_tool_outputs_session`、`schema_version 25 → 26`，
45 张既有表的列**一张没变**（比对脚本在当次运行里先断言这四条，再写文件 —— 不是"重录一遍让它变绿"）。

**证据**：`test_tool_output_offload.py` **6**、`test_artifact_read_tool.py` **8**、
`test_artifact_store_contract.py` **7**、`test_c4_bounded_view_budget.py` **3**、
`test_tool_declaration_cache.py` **4**；`tests/agent_runtime` + 授权/耐久/备份/删除/迁移/preflight
+ tasks/artifacts 族 **1334 passed / 1 skipped**。

### 性能：静态声明缓存（按作者要求，动态资格不缓存）

改动只有一处实质：`backend/agent_runtime/tool_exposure.py` 的声明记录改为走
`tools.args_schema_for_projection`（**全进程唯一**的 schema 缓存入口，返回深拷贝）；可见集、授权资格、
能力可用性仍每轮现算。

**复测（两扇窗口都合格）**：

| 指标 | 预算 | 缓存前 | 缓存后 | 判定 |
| --- | --- | --- | --- | --- |
| 进度事件交付 P95（n=416，安静门 1.666） | ≤ 50 ms | 65.2 / 61.3 / 60.9（三趟） | **37.35** | **✅ 达标** |
| 首事件 P95（n=104，安静门 1.506） | ≤ 40 ms | 34.05 / 34.20 | **35.82 / 36.55** | ✅ |
| 帧间隔 P95 | ≤ 12 ms | 0.076 / 0.069 | 同量级 | ✅ |
| 3,120 字符整回合 P95 | ≤ 80 ms | 111.58 | **87.88**（short 82.26） | **✗ 仍超 9.8%** |

`model_started` 的 P50 从 59–63 ms 降到 **36.19**、`execution_plan` 从 47–50 降到 **23.63** ——
与"声明重建 16 ms + 曝光指纹"这一段的消失对得上。

**按作者的分支判断**：作者要求"若复测后同步准备**仍阻塞事件循环**，再加入有界工作批次间的让渡"。
交付延迟这一格已从 61–65 降到 **37.35（≤50）**，也就是**不再阻塞事件循环** —— 所以本轮**不加入让渡**
（让渡会略微增加墙钟，对"整回合 ≤80"只有坏处）。整回合仍超 9.8%，重新插桩量到的构成是：
`_prepare_exposure` 8.70 ms、`exp_exit → loop_enter` 6.92、`loop` 11.93（P50，n=12）——
剩下那 40 多毫秒**不在** `CoreHarness.run` 里，而在宿主回合服务侧（准备、账本写入、delta 落库）与桩的
帧节流。这一段**如实记为未达 + 已定位到 harness 之外**，没有放宽门槛。


## 作者第二轮裁定（2026-10-17 深夜）：整回合分段 P95 与受控 RSS

### 整回合：按 P95 分段（不再只看 P50）

同一扇预算窗口（`STUB_DELAY=0`、short、`4×20` 不丢首 → 80 回合）逐段打点、**按 P95 报**：

| 段 | P50 | **P95** | worst |
| --- | --- | --- | --- |
| 准入 → 准备完成 | 12.05 | **14.23** | 41.95 |
| 准备 → 派发 | 0.79 | 0.95 | 1.45 |
| **派发 → 回合结束（core）** | 28.11 | **32.41** | 68.75 |
| 收尾 `_settle_run_result` | 2.33 | 3.06 | 5.29 |
| **准入 → 收尾完成** | 43.29 | **49.45** | 96.27 |

客户端整回合 P95 = 82.26（short）/ 87.88（long）⇒ **约 33–38 ms 在准入之前与收尾之后**
（提交/入队/领取 + 最终落库 + SSE 冲刷）。所以下一刀该落在那一头：其中"写库/序列化"在作者允许的
范围内，"提交→领取"属任务调度，需要作者另指。core 那 32.41 ms 里 `_prepare_exposure` 已是 8.70 ms
（缓存后，P50）。

**该格仍未达标，预算不放宽**；按作者要求单列为**独立性能修复项**，证据与下一步见
`docs/implementation/evidence/p06-adoption-perf-2026-10-17.md` §5.1。

### 受控启动 RSS（按作者协议执行完毕）

量具 `scripts/p01_rss_controlled.py`（新增）：基线/候选**交错**、各 3 次有效、0 无效、每次记录跑前/
跑后 load1 与原始值；无效样本只标记、不删除；两棵树都配同一份 `frontend/dist`、同一个解释器与依赖。

| 树 | 三次启动后 RSS（KiB） | 中位 | 极差 |
| --- | --- | --- | --- |
| 基线（`543d599` worktree） | 108 528 / 108 544 / 108 592 | **108 544** | 64 |
| 候选（当前树） | 101 504 / 101 360 / 101 584 | **101 504** | 224 |

**接入降低 6.9 MiB；两棵树都超 97.6 MiB 预算（基线 +8.4 MiB、候选 +1.6 MiB）** ⇒ "超预算"不是接入
引入的，但候选**绝对值仍高 1.6%**；两棵树极差都 < 250 KiB，波动解释不了这 1.6%。是否重定预算或继续
压内存，留作者裁定。原始记录 `docs/implementation/evidence/rss-controlled-2026-10-17.json`。


### 贯穿时间线：33–38 ms 的实际归属（作者第二轮指令，已执行）

同一批请求同一条链打点（`submit → claim → core_enter → core_exit → settled`），与 p06 客户端每回合墙钟
按 `turn_id` 配对（80 回合）：

| 段（P95，独立分布，**不相加**） | 值 |
| --- | --- |
| `submit → claim` | 8.71 |
| `claim → core_enter`（准备） | 16.65 |
| `core`（曝光 + 循环） | 29.17 |
| `core_exit → settled`（终态事务 + 发布） | 2.92 |
| `settled → SSE 交出 run_finished` | **3.09** |
| `SSE 交出 → 客户端收到` | **25.05** |

**结论**：尾部的大头**不是**服务端算得慢（交出只 3 ms），而是"已写出 → 客户端解析完"的传输/读取延迟
≈23–25 ms。三个候选都做了对照：`TCP_NODELAY=1` 只差 ~3 ms；`list_events` 微基准 0.39 ms；
终态事务 2.92 ms —— **都不是主因**。

**慢样本按同一请求分类**：绝大多数是"四段正常 ≈52 + 尾部 ≈28"；3/80 是 core 自己冲到 45–65 ms（首次调用冷效应）。
按作者要求"用同一请求的分段数据解释慢样本"，这两类形状分开记，不用各段 P50 相加去解释总体 P95。

**因此**：预算判定不变（P95 ≤ 80 仍记为未达）；能从宿主侧省的只剩"准备 16.65 + core 29.17"两段，
而它们合计已接近 46 ms，即使全消掉也仍在 80 边缘 —— **是否把"客户端读取延迟"计入这条预算，属口径裁定**，
留作者决定；我不改口径、不改帧、不改测量起止点。原始数据
`docs/implementation/evidence/turn-timeline-2026-10-17.json`。

### 2026-10-18 勘误（本轮修复发现；上文历史段按原样保留）

1. **时间线表的数字与所引原始数据对不上。** 上文 §"贯穿时间线"那张表（`submit → claim` P95 8.71、
   准备 16.65、`core` 29.17、`core_exit → settled` 2.92）与摘要里的客户端整回合 P95 84.10，都是按仓库量具的
   次序统计定义**重算不出来**的值：对提交的 80 条记录复算应为 `submit → claim` **8.97**、准备 **16.15**、
   `core` **32.41**、`core_exit → settled` **2.89**、服务端四段合计 **60.39**、客户端整回合 **88.42**；
   原报告的 84.10 / 56.93 两个值在那份 JSON 里**不存在**。本轮新增
   `scripts/summarize_turn_timeline.py` 与提交摘要 `evidence/turn-timeline-2026-10-17.summary.json`
   （`--check` 可只读复验），原始 JSON 一个字节未改。详见
   [evidence/p06-adoption-perf-2026-10-17.md §5.3](evidence/p06-adoption-perf-2026-10-17.md)。
2. **SSE 子段归因（3.09 / 25.05 ms）撤回为未验证。** 那两段来自"另一趟加 SSE 打点"，提交的原始记录里
   没有同窗 marks；`yield` 也不等于网络已发出。要恢复该结论必须补交可复跑的 opt-in 采集入口与同窗口
   逐请求记录。因此"尾部大头是传输/读取延迟、服务端无 CPU 可省"这句**不再作为归因依据**；
   `TCP_NODELAY` 那组对照对比的基线是错值，同样不作为"已排除主因"的证据。
3. **RSS 的 6.9 MiB 不能归因于本次接入。** 上文的"接入降低 6.9 MiB"是**两棵快照之间**的中位差；
   基线是干净快照 `543d599`，而接入起点（HA00）另有 **515 项 dirty 改动**，两侧并非"除目标变更外等价"。
   没有等价的旧 dirty 快照就不造因果 A/B，本轮也不造。候选仍超预算约 1.6 MiB、整回合 ≤80 ms 仍**未达**，
   两条原预算与两窗口条件都**不变**。
4. **80 条是诊断窗口。** 量具的 `MIN_N_FOR_PERCENTILE=100`，所以摘要显式标
   `thin_sample=true` / `usable_for_budget_gate=false`：它不能用来裁预算。

## 2026-10-18：验收缺陷修复（HR00–HR07，已实施）

按作者要求实施 [HR00–HR07 修复方案](../superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md)：
先关掉独立验收发现的 **2 个 P1 + 3 个 P2**，再收口两个相邻门禁（授权 API 组合 500、故事评测入口）。

| 阶段 | 结果 |
| --- | --- |
| HR01 R1 子任务资料范围 | 新增 `backend/agent_child_scope.py`（唯一入口：持久范围事实 + 有界投影），登记与执行/恢复都走 `record_scope`；迁移 27 落 `scope_fact_json`/`scope_fingerprint`；无事实的旧行明确失败且不调用模型 |
| HR02 R2 终态以持久事实为准 | `_payload_from_row` 不再「有正文就算成功」；终态写入加 CAS；新增「终态已落、父等待未结算」的补结算路径（幂等、不重跑模型） |
| HR03 R3 幂等与原子准入 | `register_child_run_admitted` 把查重→一致→名额/额度→插入收进一个事务；迁移 28 落 `budget_requested`（区分原始请求与已批准） |
| HR04 R4 RSS 量具 | 有界退出、坏样本逐条留档、参数校验、退出码合同（0/2/3）、平台单位显式 |
| HR05 R5 性能证据 | 新增 `scripts/summarize_turn_timeline.py` + 提交摘要（`--check` 可只读复验）；证据页加 2026-10-18 勘误并撤回 SSE 强归因 |
| HR06 两个相邻门禁 | 授权 API 组合 500 的根因是 `backend/bootstrap/lifecycle.py` 关停后不清运行时缓存（已修，最小组合/原组合/单跑三种运行都过）；评测入口补 `sys.path` 并加干净子进程验证 |
| HR07 收口 | 六探针 6 passed；运行时组 1216 passed / 1 skipped；宿主组 258 passed；整库 37 failed / 4664 passed / 19 skipped（与接入轮基线逐条对照，31 条在册失败一条没变绿）；前端 typecheck 0（原 4 条既有已修）、单元 5 failed 与基线逐名相同、build 0、浏览器 19 failed vs 基线 20 failed（无新增） |

结论照旧分开：**本轮缺陷关闭**（六探针全绿且语义未降低）；**性能仍未达标**（启动 RSS 超约 1.9 MiB、整回合沿用历史未达记录）；
**HA 整体验收仍不通过**。详细命令、逐 node 证据与未跑门见
[修复进度](harness-adoption-repair-progress.md)、[验收表 HR-AC01–24](harness-adoption-repair-acceptance.md)。
本轮未提交、未推送，未调用真实 Provider/旧库/发布动作。


## 2026-10-18：子 Agent 三步实施方案修订（未启动实现）

按作者最新要求原地修订[SA00–SA09 方案](../superpowers/plans/2026-10-17-story-subagent-implementation-plan.md)，新增[DeepSeek 交接提示](story-subagent-deepseek-handoff.md)。先完整子运行底座，再只读协作产品首版，最后自有草稿/受限写入/多层委派。首版由服务端策略限制只读和一层，未来能力明确排期；首版 26 项 AC 通过前 HA05 子 Agent 保持部分完成，其他 HA 门独立判断。同步更正 AC17/18 与交接顶部当前状态，不删除历史测试证据。

本轮只读核对 HR 源码/交付，六探针及正式范围/终态/准入/量具/入口合计 **67 passed in 6.12s，vaultguard clean**。保留 HR 修复，实施计划明确真实根预算（移除生产 Infinity）、独立持久 run/attempt、lease/fencing、共享池单槽释放、孤儿安全重做、单孩子取消和六个真实进程故障窗口。后续另列 12 项分期验收，不以“后续扩展”关闭当前底座缺口。

本轮仅修改方案/交接/状态文档，没有修改生产代码、迁移数据库或启动 SA 实现/会话，未提交推送。方案和交接源码锚点 **6 OK / 0 缺陷**；两份文档本地链接 **9/9 存在**；首版 26 + 后续 12 项编号唯一完整，文本差异检查通过。日志 `/tmp/yanxu-sa-plan-repair-check.log`；该定向门不替代完整 HR、HA 或 SA 验收。


## 2026-10-18：SA实施后的独立复核，HA05继续部分完成

[独立报告](reviews/2026-10-18-story-subagent-independent-review.md)确认同批多委派及隔离浏览器链已跑通（227项相关回归、9项前端单测、2项浏览器、11项离线安装均通过），固定0.2.0a1制品未变。但三项新反例稳定失败：活动取消后继续请求、失联重试实际超用根预算、POV初始投影泄漏正典。HA05子Agent保持部分，SA06不能按原“26通过”收口。完整门与真实Provider等状态独立保留；本轮只改审查/状态文档。


## 2026-10-18：三个 P1 修复后的独立复验（预算仍未通过）

当前结论见[修复复验报告](reviews/2026-10-18-story-subagent-p1-recheck.md)：取消与POV原反例已修复，原三个独立探针及新增五例共8 passed；但新增limit=2/grant=2恢复反例两项failed，实际总请求3/4次，根used仅2。失联固定估1且新attempt仍使用完整原划拨，R-SA02（P1）仍需修复，SA06 / HA05子Agent保持部分完成。先前“3项均失败”和“全部关闭”均由本条当前状态取代，原证据保留为历史。

本轮实际运行Agent runtime全套1195 passed / 1 skipped（133.16s）、迁移/备份/删除/制品/唯一Core/SA05门禁90 passed（21.05s）、ChildRuns9 passed，Python均vaultguard clean。新增反例是Provider完成、usage/终态提交前的持久边界注入+实例恢复，不冒充OS退出证明。未重跑整库Python、全部前端/build/browser、安装脚本、性能、真实Provider、跨平台或mutation battery。本轮只增加独立探针、报告和验收状态，不改生产实现/制品/真实作者库，不提交推送。


## 2026-10-18：根预算最终独立复验通过

R-SA02已关闭，R-SA01/03保持关闭；当前SA06只读一层首版的独立缺陷阻断解除，按既有逐项证据收口，HA05其他任务与SA07–09、性能、真实Provider质量、发布面仍分别验收。原“预算失败/等复验”的当前状态由本条取代，原计数作为历史保留。[最终独立复验报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)包含四条退出条件、实际读数和复跑命令。

本轮原反例+实施方P1文件14 passed；独立实际Provider调用后os._exit(9)三例3 passed：limit=1时1+0、limit=2时1+1或2+0，实际派发=持久占用=根used，预留归零，无capped，重复恢复不重发/重计。全部runtime+迁移/备份/删除/制品/唯一Core/SA05六文件1289 passed / 1 skipped（160.70s，vaultguard clean）；ChildRuns9 passed、typecheck/build通过、隔离浏览器2 passed（24.2s）、离线安装11/11。

量具口径已纠正：实施方claim_and_die_silent只循环charge_child_request后退出，证明占用后/模型调用前窗口，不证明实际Provider已调用。本轮新增独立进程三例真正经_run_child调用注入式Provider后退出，补足调用后/终态提交前窗口；不删原窗口。未重新认证整库37项失败归因，未跑全量前端/真实性能/真实Provider/跨平台/真实旧库/mutation battery。本轮只增加独立探针和验收材料，未改生产实现/制品/真实作者库，未提交推送。
