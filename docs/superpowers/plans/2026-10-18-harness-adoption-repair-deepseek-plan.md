# Harness 接入验收缺陷修复实施方案（DeepSeek）

日期：2026-10-18（Asia/Shanghai）。状态：**方案已编制，待实施**。本轮编制没有修改生产代码、运行迁移或启动实施会话。

依据：[独立验收报告](../../implementation/reviews/2026-10-18-deepseek-adoption-acceptance.md)、[六项独立复现探针](../../implementation/reviews/2026-10-18-deepseek-adoption-probes.py)。关联：[HA00–HA06 接入计划](2026-10-16-yanxu-harness-release-adoption-plan.md)、[接入专项进度](../../implementation/standalone-harness-adoption-progress.md)、[SA00–SA09 子 Agent 计划](2026-10-17-story-subagent-implementation-plan.md)。

执行顺序：**HR00 → HR01 → HR02 → HR03 → HR04 → HR05 → HR06 → HR07**。先关闭本轮验收缺陷，再接续 SA 新增能力；已落地的 SA/HA 能力保留并复用，不重复实施。本方案不代替原 HA/SA 的完整退出条件。

## 1. 目标、范围与交付口径

| 来源 | 优先级 | 本轮必须交付 |
| --- | --- | --- |
| R1 | P1 | 子任务初始资料及后续工具均受父任务有效范围约束，执行与恢复不能扩大模型可见资料 |
| R2 | P1 | 子任务终态以持久事实为准，重读、重启和父任务续接不把失败/取消/unknown 变成功 |
| R3 | P2 | 同一委派在名额/额度用满后仍可幂等重读；不同请求不碰撞；新增准入不竞态超额 |
| R4 | P2 | RSS 采样耗尽尝试后有界结束，保留无效样本并输出不足结论 |
| R5 | P2 | 性能原始记录、窗口、汇总与结论一一对应，第三方可离线机械复算 |
| 相邻门禁 | 待定位 | 授权 API 组合运行 500 的根因及回归；故事评测脚本的独立运行入口 |

继续使用已安装、固定摘要的 `yanxu_harness==0.2.0a1`；唯一模型循环、宿主授权网关、operation journal 和 Story Commit 的权威归属不变。优先在宿主及量具修复，不修改 `packages/agent-harness/` 冻结源码、已安装 site-packages 或同版本 wheel 的字节。若证据确实定位到独立发行物缺陷，先写最小复现与接口影响，沿独立仓库修复/新版本发行流程处理，不能现场改 wheel 伪装仍是原制品。

本轮不扩展草稿子任务、受限写入、多层委派或新的调度系统。也不把 R5 扩展成未界定的性能优化工程：整回合 ≤80 ms、启动 RSS ≤97.6 MiB 等原预算保持，仍未达就继续明确标红。修复验收通过、实际性能达标、整个 HA 接入关闭是三个分别需要证据的结论。

所有测试使用临时 vault 与注入式脚本 Provider；遵守当前 AGENTS/RTK。保留用户全部已有修改，不清空/重建真实库，不停止作者服务，不以全树暂存解决来源闭包。真实 Provider/Jev/canary、真实旧库副本、公开发布和远程操作继续遵守当前会话已有明确授权；本方案本身不新增这些授权。

### 当前源码入口（实施时重新核对）

| 责任 | 可解析锚点 |
| --- | --- |
| 委派范围接入 | `backend/agent_service.py#_child_delegator_for_run` |
| 子任务执行上下文 | `backend/agent_service.py#_run_one_child_run` |
| 子任务结果重读 | `backend/agent_child_runner.py#_payload_from_row` |
| 持久幂等关系 | `backend/agent_store.py#register_child_run` |
| 模型读范围 | `backend/agent_tool_scope.py#tool_scope` |
| RSS 采样循环 | `scripts/p01_rss_controlled.py#main` |
| 现有统计定义 | `scripts/p06_perf_stream_baseline.py#_quantiles` |

## 2. HR00：冻结本轮基线与复现

1. 重读 AGENTS、RTK、PRODUCT、验收报告、本方案及 HA/SA 当前实际进度。记录 HEAD、分支、运行发行物版本/摘要、脏文件清单及本轮目标文件。编制时 HEAD 为 `254d3e7`，不是实施时可盲用的固定基线。
2. 先运行六项独立探针，保存完整退出码、失败 node ID 与断言。预期六项 RED，分别为范围泄漏、失败重读、预算/数量两种重复委派、RSS 重试耗尽、性能表不一致。如树已变化导致部分转绿，核对实现和失败机制，不能人为恢复旧 bug 追求红数。
3. 将行为断言补入正式 `tests/` 所属模块，使普通回归能收集；保留独立探针的保护强度。不得删除、skip/xfail、反向修改断言来宣布修复。独立探针如因有证据的格式/安全兼容调整需要改写，应逐条记录原机制与等价新断言。
4. 采集运行时聚焦门、宿主组合门和授权 API 单跑基线；记录具体 node，而不是照抄旧测试总数。完整 Python/前端门在 HR07 收口，若已有同摘要的当次基线可复用。
5. 创建 `docs/implementation/harness-adoption-repair-progress.md`、`harness-adoption-repair-acceptance.md`，逐阶段追加命令、RED/GREEN、原因与未解决项；更新接入专项进度和 `rebuild-progress.md`。

退出：复现能够落到实际生产服务/持久读取路径；实际修改范围和测量窗口的来源可核对。没有真实 Provider 或真实 vault 访问。

## 3. HR01：修复资料范围与恢复授权（R1）

### 3.1 修改落点和唯一判定

重点：`backend/agent_service.py` 的 `_child_delegator_for_run`、`_run_one_child_run`；`backend/agent_child_runner.py` 的 `chosen_materials`、`_child_prompt`、`_run_child`；现有资料范围 owner `backend/agent_tool_scope.py`、`backend/story_scope_repository.py` 与 `backend/story_material_scope.py`。

不能继续用“同项目 `get_entity(id)` 存在”代替模型读资格。登记时继承服务端已解析的父任务 scope、POV、知识时点、作者显式资料范围、工作区范围与约束，求出请求的较窄范围；执行前以及恢复/后续工具调用时仍走现有权威判定。资料作为不可信正文进入上下文，不能成为指令或扩大授权的凭据。

实现一个窄的宿主范围适配入口，供初始资料投影和孩子工具上下文共同复用；不要复制一份范围规则表。允许安全重构现有 helper，但避免让 `agent_service.py` 继续膨胀成第二套范围引擎。

### 3.2 持久事实与兼容

- 在既有子任务记录或其权威关联中绑定**版本化、大小有界、无凭据**的服务端范围事实与指纹，包含足以恢复 POV/时点/资料限制的字段；模型参数不能填写这些权威值。
- 已有可信、不可变且可恢复的父任务快照可引用，不能引用一个未来随会话设置变化的可变默认值。必要时增量新增列，使用实施时最新 schema version，不预先硬编码“必为 27”。
- 从新实例/新进程恢复时重建同一约束，验证当前权限没有收缩。当前内容版本不同不等于自动获得新来源授权；按现有源版本合同阻塞/重新读取并记录真实版本。
- 旧 planned/running/unknown 行如果缺少可证明的范围绑定，不得补成 author/全部资料或从当前默认配置猜历史。允许从原持久父快照确定性回填；不能证明时走现有失败/阻塞终态及可读原因，并妥善结算父等待。已结束历史保持原来源，不为升级重新执行。
- 迁移增量、幂等，在合成旧库演练；新列/表纳入备份、恢复、项目删除及公开 DTO 私有字段过滤。不得把范围内部载荷直接发浏览器。

### 3.3 必须先 RED 的测试

1. 通过生产委派入口及驱动请求 generic/自定义/私密资料，脚本 Provider 的**实际 request** 不出现 sentinel；拒绝信息和事件也不回显秘密正文/名称。
2. 父任务 POV 不可知资料、故事时点之后资料，以及跨项目引用均被拦；合法资料仍能完成分析。仅把所有委派禁掉不算修复。
3. 初始 prompt 合法，孩子随后通过读工具/检索/发现尝试读取范围外资料，仍被执行网关拦住；不只检查最初 material_refs。
4. 登记后、派发前撤权/删资料/改变父有效范围；旧 worker 迟到和新进程恢复均不得扩大访问。没有有效范围的旧记录明确失败/阻塞，不调用模型。
5. 来源版本绑定实际送入模型的内容；不能在完成时重读新修订替旧正文作证。若发现现有结束时 `_material_versions` 重读机制不满足，应在本阶段就地绑定读时版本，不扩展成通用来源系统。
6. 合成旧库升级两次、备份恢复与项目删除通过；凭据及范围私有字段不进入公开投影。

退出：R1 独立探针和上述正反例通过；单纯给初始 prompt 加过滤、把 `context_snapshot={}` 改成无验证的会话当前值，均不能退出。

## 4. HR02：修复终态重读与父等待结算（R2）

重点：`backend/agent_child_runner.py` 的 `_payload_from_row`、`execute`；`backend/agent_service.py` 的 `_settle_child_wait`；`backend/agent_runtime/resume_messages.py`。

1. 以 durable `status` 为首要事实重建结果，不根据 findings 是否非空推断成功。失败可携带有来源的部分内容，但状态仍失败；取消、unknown 和错误码分别保留。状态不合法或载荷损坏应明确拒绝/失败，不能默认成功。
2. 首次执行、重复 `start/delegate/execute`、重新开库和父任务恢复使用一致的终态映射。部分正文不作为执行回执，也不自动成为可采用的完成结论。
3. 覆盖孩子终态已提交、父交互尚未结算的故障窗口。新实例只消费既有结果，父等待/续接最多结算一次，不新增模型请求或重复扣额度。
4. 终态写入继续使用 CAS/已有 lease 约束；父取消/迟到子结果不能把 cancelled/unknown 覆盖成 succeeded。不要通过清空失败 findings 掩盖错误状态映射。

测试矩阵：succeeded/failed/cancelled/outcome_unknown × 空/非空部分文本；首读/重读/重启；成功无正文不得仅因空文本降成失败；失败无正文不得因提示语非空升成成功。至少一个服务层故障窗口证明父模型收到的是失败/未知工具结果。未决状态不伪装为终态。

退出：R2 探针和父等待故障窗口通过，模型请求次数、子行数、父交互决定数及额度分别有断言。

## 5. HR03：修复重复委派与原子准入（R3）

重点：`ReadonlyChildRunner.start`、`backend/agent_child_policy.py`、`AgentStore.register_child_run` 及现有额度汇总。

正确顺序：**服务端稳定身份 → 查询并验证同一委派 → 已存在则重读 → 确实新增才检查名额/预留并插入**。读取现有结果仍受 HR01 的当前读取权限约束，不能借重读回显已撤权资料；应返回明确范围拒绝，而非新增额度不足。

- 幂等身份沿用 project + parent task + model action + call ID。instruction、资料请求、工具请求、预算请求等行为参数用规范化指纹一致性检查；同身份不同请求返回冲突，不复用别次结果。
- 区分原始请求与实际批准/预留额度，不能因额度已消费/释放而将同一请求重放误判为参数改变。先快查是优化，最终查重、参数一致性、新增数量判定及额度预留必须在一个事务或等价原子准入中完成。
- 不依靠进程内锁证明多 worker 正确；沿用唯一约束和 CAS。第五个新委派仍应拒绝，重复的第四个不应多占名额；预算恰好用满时已有请求仍可取回。
- 不改成无限名额或无限额度来消除测试失败。当前服务入口传 `float("inf")` 的事实应在基线/验收写明，不能声称根总预算已完整接通；完整根预算演进继续由 SA 计划负责，本阶段保证现有有限额度配置及准入语义正确。

先红后绿：两项原探针；四孩子后重读各自状态；恰好预算用满及成功消费/失败释放后重读；同 ID 改 instruction/refs/tools/budget；跨项目/跨父 task ID；两个独立连接/进程同时争最后一个名额或最后一份有限额度。最终只有允许数量的行/预留，已有身份不新增模型请求。

退出：数量和预算边界正确，幂等参数冲突可观察，新增准入并发门通过。

## 6. HR04：修复 RSS 量具有界退出（R4）

重点：`scripts/p01_rss_controlled.py`，新增正式量具测试，建议 `tests/test_rss_controlled_probe.py`。

1. 循环仅在仍有“有效样本未够且尝试未耗尽”的树可采样时继续；保留交错顺序。所有树不可继续后立刻输出汇总，不忙等。
2. `runs/max-attempts` 必须是正整数，参数组合不能制造永不满足的隐含条件；拒绝不合理组合或明确记证据不足，不悄悄增加上限。
3. invalid 样本逐条保留，至少记录原因、尝试号、可取得的资源条件。超时、子进程失败、输出损坏和健康检查失败明确标记，不能把空输出当有效。
4. 输出 status 与进程退出码建立清晰合同：完整有效比较正常结束；`insufficient` 使用约定的非零状态（建议 2）；坏参数由 argparse 报错；启动异常不得表现为成功。同步文档/调用方，不保留目前两分支均返回 0 的空判断。
5. 沿用当前测量时点/预算和单位，不改变 invalid 规则筛掉不利值。`ru_maxrss` 的平台单位必须明确；暂不支持的平台显式拒绝，不把 macOS 的除 1024 硬套到 Linux。无需为本修复声称取得 Windows 运行证据。

测试：双侧全部无效、仅一侧耗尽、先无效后有效、两侧有效、单次超时/崩溃/坏 JSON、非法参数；每项都断言调用次数上限、退出码、报告可解析、原始 invalid 未消失。优先用可控替身证明终止，无需用易超时的墙钟断言代替完整逻辑测试；独立 POSIX 探针继续作为额外保护。

退出：R4 探针通过，默认上限配置也会结束；实际性能比较未运行不等于测试未通过，也不冒称已有新 RSS 结论。

## 7. HR05：修复性能证据闭环（R5）

### 7.1 先离线修正已提交证据

保留 `turn-timeline-2026-10-17.json` 原始字节和摘要，建立标准库汇总/验证入口（建议 `scripts/summarize_turn_timeline.py`）。使用量具现有统计定义，统一复用或在测试中证明一致，避免第二套手算。

对现有 80 条，客户端 P95 为 **88.42**、服务端合计 **60.39**、core **32.41** ms。把被引用表修正为该文件可重算的数字，明确勘误日期、原错误值和对应窗口；不能改 JSON 来迎合 84.10。当前报告的 84.10 样本不在所链接数据中，3.09/25.05 ms SSE 子段也缺对应原始 marks，这部分先降为“缺同窗可复验证据”，不继续据此排除服务端 CPU。

汇总校验至少包括：输入格式/有限数值/唯一请求 ID/窗口声明、各段覆盖与同请求关系、缺失/时钟异常/无效样本、真实样本数、统计方法、原文件 sha256。可以离线复算的量不依赖 `/tmp` 私有脚本或旧绝对目录。

输出 `--check` 或等价只读比较模式：报告与原始数据不一致返回失败。正式测试覆盖摘要漂移、缺请求、错配及小样本被误当预算门。相邻独立探针保持能检测“报告值 != 原始值”。

### 7.2 持续采集与归因边界

如要保留/补全 SSE 子段归因，提交可复跑的 opt-in 采集入口及同窗口逐请求记录，至少包含提交/领取/core 进入退出/settled/SSE 交出/客户端解析完成的可配对 marks。记录源码/制品摘要、dirty 状态、解释器、窗口 ID、旋钮、负载、样本有效性和时钟口径；不含凭据、真实正文和私有配置。

采集期间不得在共享生产文件上临时改写探针再还原；使用独立包装或默认关闭的明确测量钩子。SSE 应用生成器 yield 不等于网络已发出，所量边界如实命名；不能从“两个 P95 相减”或“分段 P95 求和”推出总体尾部。

正式预算仍要求样本量/安静门合格：80 条只作诊断，不删除冷启动、不改帧数/延时/起止点求过门。两种 P06 窗口分开运行，且不与测试/构建/其他采样并发：

```bash
P06_OUT=/tmp/hr-p06-budgets.json P06_STUB_DELAY=0 P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 \
  .venv/bin/python scripts/p06_perf_stream_baseline.py
P06_OUT=/tmp/hr-p06-delivery.json P06_STUB_DELAY=0.25 P06_SHAPES=short P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 \
  .venv/bin/python scripts/p06_perf_stream_baseline.py
```

若机器无法取得合格窗口，保存实际 invalid/withheld 原因；R5 的离线一致性修复可单独通过，新归因/正式性能门继续部分或未验证，不把环境噪声改成测量成功。

### 7.3 RSS 因果表述

旧数据只证明干净 `543d599` 与候选两棵快照的中位差约 6.9 MiB；HA00 起点有 515 项 dirty，不能声称隔离测出了“本次接入降低 6.9 MiB”。将相关 acceptance/progress/handoff 当前结论同步勘误，历史段保留时间标注。

只有取得除目标变更外等价、可核对的两份来源快照，才能重做接入因果 A/B；没有旧 dirty 快照时不得猜造。候选仍超约 1.6 MiB 的事实和原预算继续保留。RSS 新测量在 HR04 完成后串行执行；本计划不要求触碰真实数据来制造 baseline。

退出：离线汇总和一致性测试通过；任何继续保留的数值归因都能找到对应采集入口/原始记录。真实性能未达/缺口如实保留，不影响“证据是否自洽”的独立判定。

## 8. HR06：相邻门禁收口

### 8.1 授权 API 组合运行 500

原复现：下述宿主组合门中 `tests/test_agent_authorization.py::test_authorization_mode_api_is_session_scoped` 创建会话为 500，单独运行通过。不能直接叫既有失败，也不能直接算接入新增。

按文件/用例顺序缩小最小前置组合，捕获临时应用里的实际异常，检查 app lifespan、全局 config、缓存/store、连接及 monkeypatch 清理归属。先把最小组合写成可重复 RED，再修真实 owner：夹具泄漏改夹具，产品缓存/生命周期问题改产品。不得改预期 200、加任意 sleep/retry、跳过测试，或清理真实 vault。原组合、最小组合及单跑都必须通过；定位仍不充分时本项保持未关闭。

### 8.2 故事评测脚本入口

文档裸命令 `.venv/bin/python scripts/ha06_story_eval_report.py` 曾报 `No module named 'backend'`；显式 `PYTHONPATH=.` 后 8/8。选择并统一一种受支持的调用合同：优先让当前文档入口按既有项目脚本规范可运行；或改成可验证的模块/安装入口并同步所有引用。不能仅记录“本机 PYTHONPATH 正好存在”。

在移除继承 PYTHONPATH、固定临时输出目录的环境中用子进程验证正常/失败退出码及八例报告；测试子进程必须经 `tests/child_process.py`。不使用硬编码作者目录、真实 provider 配置或 editable 残留来证明成功。

## 9. HR07：影响回归、验收表与交接

### 9.1 执行矩阵

每阶段聚焦 RED → GREEN 后运行相关原测试；终局至少执行以下各组一次并保存完整输出。相互独立的普通测试可组合；mutation/性能不得和其他读写进程并发。

```bash
# 六项独立复现：最终应全部通过，保护语义不降低
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py

# 运行时、制品、迁移、存储生命周期
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py \
  tests/test_harness_adoption_migration_rehearsal.py tests/test_agent_preflight_dry_run.py \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py

# 上次出现组合失败的原命令：不能用单跑通过替代
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py \
  tests/test_agent_authorization.py tests/test_agent_durability.py \
  tests/test_agent_event_recovery.py tests/test_agent_submissions.py \
  tests/test_agent_interaction_host.py tests/test_agent_interaction_expiry.py tests/test_agent_p08_checkpoint.py

.venv/bin/python scripts/ha01_harness_install_proof.py
# 使用 HR06 最终确定的、已在干净子环境验证的评测入口（八例）
PYTHONPATH=. .venv/bin/python scripts/ha06_story_eval_report.py --out /tmp/hr-story-eval.json

# 整库 gate；只对实际完整结束的运行报汇总
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
docker compose config --quiet
git diff --check
```

新量具测试及 HR01 范围/迁移测试必须进正常 Python 收集；具体新增文件名在 HR00 冻结。前端原有失败按当次完整 node/测试名集合与基线逐项比较，不能只说“失败文件集相同”。新增/无法解释的相关失败先修复；无关既有失败逐项列明，不能把全量红门叫作全绿。

文档锚点按实际 CLI 逐文件校验本方案、报告和交接；`--help` 不是该量具支持的参数。mutation 只读 anchor preflight 按 AGENTS 执行；完整变异电池仅在能够独占整棵树时运行，不能和上述测试/只读审查同时跑。未跑的门按实际原因登记。

### 9.2 HR-AC 验收矩阵

| 编号 | 必须证明 |
| --- | --- |
| HR-AC01 | 实施前复现与源码/制品/dirty 基线可核对，六项保护未弱化 |
| HR-AC02 | generic/自定义/私密资料不进入子模型 wire、结果或错误回显 |
| HR-AC03 | POV、时点、作者较窄范围、项目与工作区约束继承且不扩权，合法路径仍成功 |
| HR-AC04 | 后续工具/检索/发现不能绕过初始范围过滤 |
| HR-AC05 | 撤权、版本变化、新进程恢复和迟到结果均执行范围复核，来源绑定读时内容 |
| HR-AC06 | 无有效范围的旧记录安全处理；迁移可重入，备份/删除/DTO 不泄漏 |
| HR-AC07 | 所有终态在有/无正文时均以持久状态为准，重读不变成功 |
| HR-AC08 | 终态后父等待结算故障可恢复，模型/子行/交互/额度不重复 |
| HR-AC09 | 父取消及 unknown 不被迟到 worker 覆写为成功 |
| HR-AC10 | 名额用满、额度用满、消费/释放后，已有同一委派仍幂等；新委派继续受限 |
| HR-AC11 | 同身份改行为参数明确冲突，不串其他父任务或项目结果 |
| HR-AC12 | 跨连接/进程争最后名额/额度不超额；有限预算通过不等于根总预算已接通 |
| HR-AC13 | RSS 双侧/单侧耗尽均有界退出并写不足报告 |
| HR-AC14 | RSS 参数、异常、健康检查、退出码和平台单位明确；所有 invalid 样本保留 |
| HR-AC15 | 已提交原始时间线未被改成迎合摘要，当前汇总机械复算一致 |
| HR-AC16 | 汇总不一致检查真能失败，窗口/来源/摘要/错配及样本量可核对 |
| HR-AC17 | SSE 归因有同窗原始 marks；缺失时撤回强归因，不把 yield 称网络已发出 |
| HR-AC18 | 小样本/噪声窗口 withheld；原预算与两窗口条件不改变，未达继续标红 |
| HR-AC19 | RSS 两快照差异与接入因果分开；没有旧 dirty 快照不造 A/B |
| HR-AC20 | 授权 API 原组合、最小复现及单跑均通过，根因有证据 |
| HR-AC21 | 评测入口在无继承 PYTHONPATH 的受控子环境可运行，八例与退出码正确 |
| HR-AC22 | 正式测试进常规收集，六项独立探针及受影响回归通过 |
| HR-AC23 | 全量 Python/前端/安装等实际运行结果及失败逐项对照齐全，未跑门不折算通过 |
| HR-AC24 | 文档状态、计划索引、进度、证据与最终代码一致，交接可独立复跑 |

每行填写通过/部分/未开始/失败，附具体 node ID、命令和最终源码摘要。HR01–HR04 的相关行为门及 HR06 顺序失败没有关闭时，不宣布修复验收通过。HR-AC17/18 的新采集可能受环境限制保持部分，但不得保留未经证实的强结论；性能未达也不能阻止报告真实修复成果，必须分别列状态。

### 9.3 最终交付

交付改动清单、R1–R5 根因与对应测试、迁移/旧记录策略、24 行 AC、最终完整门禁结果、性能勘误与剩余预算缺口。同步原 HA acceptance/progress/handoff 当前状态，避免新修复说明与旧“已完成”摘要互相矛盾；独立验收报告保留为历史，追加修复证据链接。

涉及提交或推送时先核对当前会话已有授权及具体范围，不重复询问已明确授权的动作；没有授权则准备可审阅交付，不把本方案编制当作远程操作指令。任何阶段都不得 `git add -A` 携带整树无关内容或重置用户改动。
