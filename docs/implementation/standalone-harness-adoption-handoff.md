# 独立 Harness 0.2.0a1 接入：交接说明

日期：2026-10-17（Asia/Shanghai，最后一轮更新）。发起计划：
[后置接入规划](../superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md)。
配套：[基线](standalone-harness-adoption-baseline.md)、[契约差异表](standalone-harness-adoption-contracts.md)、
[专项进度](standalone-harness-adoption-progress.md)、**[AC01–AC20 验收记录](standalone-harness-adoption-acceptance.md)**、
[C4 决策页](standalone-harness-adoption-c4-decision.md)、[HA03 迁移计划](standalone-harness-context-migration-plan.md)。

当前状态（2026-10-18）：**HR 修复已交付，HA05 子 Agent 仍部分完成，HA 整体验收未关闭**。本次 HR 定向复核 67 passed；不据此宣称子运行产品首版完成。下一步按[修订 SA00–SA09 方案](../superpowers/plans/2026-10-17-story-subagent-implementation-plan.md)与[DeepSeek 交接提示](story-subagent-deepseek-handoff.md)接续，先补独立运行/租约、根预算、单槽等待、单孩子取消及真实进程恢复，再验收只读协作。只读/一层是策略限制，后续草稿、受限写入、多层委派有明确分期。C4 与既有已验收部分保留；下文 2026-10-17 数字为历史快照，性能新证据与勘误以 HR 验收记录为准。

## 1. 运行时只认这一份发行物

| 项 | 值 |
| --- | --- |
| 分发名 / 导入名 | `yanxu-harness` / `yanxu_harness` |
| 版本 | `0.2.0a1`（本地 alpha，未发布到任何索引） |
| 制品 | `vendor/harness/yanxu_harness-0.2.0a1-py3-none-any.whl`（500,978 bytes） |
| wheel sha256 | `e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a` |
| 来源提交 | `20731b1d0a5476588fc0a4662ec6d50a03b2b6db`（独立仓库 `yanxu_harness`，构建时工作树干净） |
| 本地副本（不入库） | `build/harness-0.2.0a1/artifacts/`（与 `vendor/harness/` 同一份制品，摘要逐字相同） |
| pin | `scripts/harness_artifact_pins.py`（版本、文件名、digest、来源提交） |
| 安装入口 | `scripts/build_harness_wheel.py`（**校验 + 投放**，不再现场打包旧源码） |
| 依赖声明 | `pyproject.toml` / `requirements.txt` 均为 `yanxu-harness==0.2.0a1` |
| 容器 / CI | `Dockerfile` 与 `.github/workflows/quality.yml` 都从 `vendor/harness/` 取制品（不从任何索引拉） |
| 旧源码 | `packages/agent-harness/` 只作冻结历史与对照，不再被生产 imports / Docker / CI / 打包脚本选中（门：`tests/test_harness_artifact_lock.py`） |
| **运行时门** | `backend/agent_runtime/harness_runtime.py`：`CoreHarness` 起跑前核对**版本 + 宿主依赖的 12 个模块 + 14 个符号**，不符即 `HarnessRuntimeMismatch`（装错 wheel 不再随机 `TypeError`，也不再静默改语义） |

`backend.agent_core` 仍是旧路径别名：9 个子模块与 `yanxu_harness.core.*` 是**同一模块对象**
（`tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation`）。

## 2. 故事台仍然拥有的东西（本次没有交出）

作者授权与审批链、operation journal、Story Commit、project_id 隔离、POV/资料范围/知识时点、
产品事件与 SSE 游标、面向作者的文案、界面。包只提供通用执行内核；适配层的边界与所有权写在
契约差异表 §5 与 §9。

## 3. 已交付的分片与证据（当次读数）

| 分片 | 内容 | 证据 |
| --- | --- | --- |
| HA00 | 宿主基线与新旧契约差异表 | 契约差异表 §2–§6；`scripts/ha00_harness_contract_probe.py` |
| HA01 | 固定制品、安装/构建/Docker/CI 切换、运行时门 | `tests/test_harness_artifact_lock.py` 6；`scripts/ha01_harness_install_proof.py` **11/11**（含运行时门的版本/模块/符号两项，跑在**源码树外**的一次性解释器里） |
| HA02 | 账本强契约（observe/admit/promote）、调用身份、取消边界、统一运行期限 | `test_host_ledger_recovery.py` **24**；`test_run_deadline.py` **9** |
| HA03 | C1 口径对照 / C2 分段 / **C3 投影换入口** / C5 圆环 / C6 摘要期限；**C4 未切换** | 契约差异表 §11、§20–§22；上下文/事件/诊断/DTO 族 **186 passed**；`test_summary_deadline_budget.py` **4** |
| HA04 | 合成旧库重开演练、**dry-run 报告（含 Agent 库）**、回滚矩阵、运行时门 | `test_harness_adoption_migration_rehearsal.py` **3**；`test_agent_preflight_dry_run.py` **4**；产物 `evidence/ha04-dry-run-report.json`（`source_unchanged=true`）；备份/删除/隔离/schema 族 **52–73** |
| HA05 | 只读子任务：策略 **13** / 存储 **6** / 执行器 **12** / 驱动 **6** / 模型工具与投影 **4** / 唤醒（`resume_batch_contract` 的 `child_wait` 三态）；长任务：章节草稿映射（含 `bind_writing_task` 草稿归属、`draft_version` 冲突）**12**、story job 进度与来源 **7**；界面 `frontend/src/features/agent/ChildRuns.tsx` | 专项进度「HA05 逐句覆盖对照」：目标 item 7 逐句 → node ID，当次 **53 passed / 0 failed** |
| HA06 | 故事台评测协议（8 份冻结夹具 + 独立验收器 + 版本比较） | `test_story_eval_protocol.py` **12**；`scripts/ha06_story_eval_report.py` **8/8 PASS**（真实模型质量未验） |

整库当次：**32 failed / 4671 passed / 20 skipped**（7:52）。这 32 项是**接入开始前那 34 项的严格子集**，
少掉的 2 项各有来源：一条是测量层自己写死的死行号（本轮修掉），一条是"Dockerfile 只拷贝干净检出里有的
文件"（只因工作树当时有未暂存文件，`git add -A` 后转绿）。

前端当次（**本轮四门都复跑过**）：typecheck ✅ / build ✅（347 文件过 map 检查）/
unit **1632 passed·21 failed**（失败**文件集**与基线 1624·21 相同）/
browser **184 passed·34 failed·2 did not run**（基线 182·33·2）。复跑与上次快照的**失败集合摘要相同**
（`sha256(sorted spec:line:col) = 892c2ae8e3a00118…`，34 条逐条相同）：两份记录
[evidence/browser-gate-2026-10-17.txt](evidence/browser-gate-2026-10-17.txt)（上次）与
[evidence/browser-gate-2026-10-17-rerun.txt](evidence/browser-gate-2026-10-17-rerun.txt)（本轮），
摘要用 `scripts/browser_gate_summary.py` 生成。

## 4. 尚未完成（下一段接手从这里开始）

### 4.1 HA03 C4：已按作者决定落地（B 新表 + W1）

作者 2026-10-17 拍定：**B 新表 + W1 执行时定形**，保留量 `head=16_000 / tail=1_500 / max_chars=18_000`，
最终长度含提示/元数据/引用。落地清单：

| 项 | 位置 |
| --- | --- |
| 新表（Agent schema **25 → 26**，同属项目库，随迁移/备份/恢复/删除） | `backend/agent_store_schema.py#create_tool_output_tables` |
| 读写（内容寻址、按 `(project, session)` 隔离、`ON DELETE CASCADE`） | `backend/agent_store_artifacts.py#put_tool_output/get_tool_output/holds_tool_output` |
| 包的 `ArtifactStore` 适配器 + 按上限缩放的视图 | `backend/agent_runtime/tool_output_store.py` |
| **执行那一刻**先存原文再换视图（两处上限判定） | `backend/agent_tools.py#_offloaded_tool_result` |
| 读回工具已进生产目录（store 由调用时会话现造） | `backend/agent_tool_registry.py` + `artifact_read_tool.py#session_artifact_read_tool`；路由能力行 `context.artifact` |
| 降级守卫 | 按"列是否齐全"区分迁移中途崩掉与完整新库被调低版本号 |

证据：`test_tool_output_offload.py` 6、`test_artifact_read_tool.py` 8、`test_artifact_store_contract.py` 7、
`test_c4_bounded_view_budget.py` 3；`tests/agent_runtime` + 授权/耐久/备份/删除/迁移/preflight/tasks/artifacts
族 **1334 passed / 1 skipped**。决策页保留了"为什么不是 A/C、为什么不是 W2"的分析。

### 4.2 性能：缓存后两条达标、整回合仍超 9.8%

按作者决定做了**静态声明缓存**（`tool_exposure.py` 的声明记录走 `tools.args_schema_for_projection`
——全进程唯一的 schema 缓存入口、返回深拷贝；可见集/授权资格每轮现算、不缓存）。复测：

| 指标 | 预算 | 缓存前 | 缓存后 |
| --- | --- | --- | --- |
| 进度事件交付 P95（n=416） | ≤ 50 ms | 65.2 / 61.3 / 60.9 | **37.35 ✅** |
| 首事件 P95（n=104） | ≤ 40 ms | 34.05 / 34.20 | **35.82 / 36.55 ✅** |
| 帧间隔 P95 | ≤ 12 ms | 0.076 / 0.069 | 同量级 ✅ |
| 3,120 字符整回合 P95 | ≤ 80 ms | 111.58 | **87.88 ✗（超 9.8%）** |

按作者的分支判断：交付延迟已从 61–65 降到 37.35（≤50），**不再阻塞事件循环**，所以本轮**不加入让渡**
（让渡只会略微增加墙钟）。整回合那 9.8% 重新插桩后**不在 `CoreHarness.run` 里**（曝光 8.70 ms、
曝光→循环 6.92、循环本体 11.93，P50 n=12），而在宿主回合服务侧（准备/账本/落库）与桩的帧节流 ——
如实记为未达，未放宽门槛。逐格数字与样本路径：
[evidence/p06-adoption-perf-2026-10-17.md](evidence/p06-adoption-perf-2026-10-17.md)。

### 4.3 环境与执行面（需要作者配合）

1. **Docker 镜像未构建**：本机 `docker info` 报
   `failed to connect to the docker API at unix://<HOME>/.docker/run/docker.sock: connect: no such file or directory`（守护进程未运行）；`docker compose config --quiet` 通过只是静态校验；
2. **远程 CI 未实跑**：`.github/workflows/quality.yml` 已含量具门与 `ha01_harness_install_proof.py`，
   但本机没有能跑 Actions 的通道（YAML 用解析器验过）；
3. **真实 Provider canary 未运行**（需作者显式授权）：所以**真实模型的写作质量未验证** —— 脚本流只证明
   协议与产物正确性；
4. **真实旧数据副本演练未做**（合成旧库已做；真实副本需作者提供并授权）；
5. **跨平台未验证**：Linux/Windows、Python 3.10/3.11 都没跑过（静态门有：`test_agent_core_boundaries.py`
   的 3.11+ API 扫描与 `test_delivery.py` 的 `requires-python`↔矩阵一致性）。

### 4.4 小项

- 等待环的专门用例：结构上不可能（孩子拿不到委派工具、只允许一层），已有反向断言；
- 子任务"父等待时释放执行槽"由驱动逻辑体现（父回合结束、孩子在另一趟跑），但没有用"并发限额"这类
  观测把它钉住；
- `p10_install_start_proof.py` 当次 **25 PASS / 1 FAIL**，唯一 FAIL 是"安装证明从干净的 Git 工作树构建"
  —— 作者工作树有大量未提交改动，按设计在作者机器上必红。

## 5. 环境与边界（如实）

- 未触碰真实 `data/.storyide/`（所有门都在临时 vault 里跑，vaultguard 全程 clean）。
- **证据文件不要放 `docs/implementation/fixtures/`**：那个目录被提交夹具完整性扫描当成杂物（踩过两次），
  原始采集件放 `/tmp/…`，对接文档放 `docs/implementation/evidence/`。
- mutation battery：登记 **301** 条（接入轮新增 7 条针对运行时门 / dry-run / `artifact.read`，**点名 7/7 KILLED**）；
  最近一次**整份重跑**是 294 条那一趟：杀死 **286** / 存活 **8** / 还原自证 True，8 条存活全部已归因
  （`K11`/`U2` 双重 owner、`K9` 冗余守卫、`MX39/75/78/117/130` 是 docs 锚点工具自身的守卫）。
- 文档锚点门当次 **2246 OK / 0 缺陷**；接入这一族的 8 份文档已在扫描语料里（此前免检）。

## 6. 复跑命令

```bash
# 运行时来源 / 安装 / 制品
.venv/bin/python scripts/ha00_harness_contract_probe.py          # 应 exit 0
.venv/bin/python scripts/ha01_harness_install_proof.py           # 源码树外一次性环境，11/11 PASS
PYTHONPATH=tests .venv/bin/python -m pytest -q tests/test_harness_artifact_lock.py

# 运行时门（版本/模块/符号）
PYTHONPATH=tests .venv/bin/python -m pytest -q tests/agent_runtime/test_harness_runtime_guard.py

# HA04：dry-run 报告（合成旧库，源库 sha256 前后一致）
.venv/bin/python scripts/ha04_dry_run_report.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_preflight_dry_run.py

# HA05 逐句覆盖对照（目标 item 7）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_agent_submissions.py \
  tests/agent_runtime/test_child_delegation_policy.py tests/agent_runtime/test_child_run_store.py \
  tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_run_driver.py \
  tests/agent_runtime/test_child_delegation_tool.py tests/agent_runtime/test_resume_batch_contract.py \
  tests/agent_runtime/test_chapter_draft_progress.py tests/agent_runtime/test_story_job_progress.py

# C4 已落地的那半（store 契约判据 + 读取适配器 + 尺寸预算）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_artifact_store_contract.py tests/agent_runtime/test_artifact_read_tool.py \
  tests/agent_runtime/test_c4_bounded_view_budget.py

# 故事任务评测报告（脚本 Provider，无真实模型成本）
.venv/bin/python scripts/ha06_story_eval_report.py

# 性能（两扇窗口不许混：预算条件 STUB_DELAY=0；交付条件 STUB_DELAY≥0.25 且 P06_SHAPES=short）
P06_OUT=/tmp/p06-budgets.json P06_STUB_DELAY=0 P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 \
  .venv/bin/python scripts/p06_perf_stream_baseline.py
P06_OUT=/tmp/p06-delivery.json P06_STUB_DELAY=0.25 P06_SHAPES=short P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1 \
  .venv/bin/python scripts/p06_perf_stream_baseline.py

# 整库
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard

# 前端（四门；browser 需先 build）
npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build
npm --prefix frontend run test:browser > /tmp/gate.log 2>&1
.venv/bin/python scripts/browser_gate_summary.py /tmp/gate.log \
  --note "复跑" --out docs/implementation/evidence/browser-gate-<date>.txt   # 失败集合摘要可机械比对
```

## 7. 给下一段的三条提醒

1. **先读验收记录的「AC 逐行复核」表**：它写着每一行 AC 引用的测试集合与当次读数（防止"引用还在、
   文件/数量早漂了"）；跨平台/性能这类边界不必重复猜，表里写明哪些是"跑过"、哪些只是"没改 frontend/"。
2. **量具**：父子链路必须在同一事件循环里跑；判断"请求里有没有某个工具"要读声明
   （`get_current_tools`）而不是 `AgentContext.tools`；`waiting_user` 在取消生效前的一瞬也会出现，
   轮询不能把它当终局。这三条都写在契约差异表 §18。
3. **不要半接线**：模型侧委派工具那一版曾经因为 `_core_resume_ready` 不认 `child_wait` 而让模型读到
   挂起占位文本；先跑端到端用例，再宣布"已接入"。同理，C4 的三件事没拍定前不要先注册 `artifact.read`
   —— 没有 store 就没有引用，提前注册等于给模型一个永远读不到的工具。

## 8. 提交与推送（2026-10-17 晚）

作者要求"整理阶段交接、明确未验证项，再按既定顺序核验并推送"。已按**本目标是 scope**提交并推送，
**没有**把工作树里别人的在建改动一起带走：

| 项 | 值 |
| --- | --- |
| 提交 | `4f007f8`（125 个文件，+42,657 / −3,617） |
| 分支 | `codex/heroui-settings-trial` → **新建远端同名分支**（`origin/main` 未动，仍是 `543d599`） |
| 推送方式 | 普通 `git push -u`（新分支，非 force、未打 tag、未改 `main`、未发布任何索引） |
| 留在原状 | 工作树另有 **776 项**已暂存改动**不属于本目标**（`.figwright/` 截图、`.playwright-mcp/` 采集、前端其他在建页面等），按"保护现有未提交改动"的约束**原样保留、未提交** |
| 范围自证 | 提交内容里 `.figwright/`、`.playwright-mcp/` 各 **0** 个文件；`frontend/` 只有 `ChildRuns.tsx` 与其用例（父子任务 Timeline） |

**核验顺序（推送前后各一遍）**：整库 Python **32 failed / 4671 passed / 20 skipped**（32 项 = 接入前既有失败的严格子集，`comm` 双向为空）→ 文档锚点 **2257 OK / 0 缺陷** → 电池锚点体检 **301 条 0 坏** → `ha01_harness_install_proof.py` **11/11**、`p10_install_start_proof.py` **25 PASS / 1 FAIL**（唯一 FAIL 是"干净工作树"，作者机器上必红）→ 前端四门（typecheck/build 绿，unit 1632·21、browser 184·34·2 且**失败集合摘要与上次相同**）。

**仍然未验证（不因推送而改变）**：真实 Provider 的写作质量（canary 未授权）、真实旧数据副本、Docker 镜像构建（守护进程不可用）、远程 CI（配置已含门，未实跑）、跨平台（Linux/Windows、Py3.10/3.11）、启动 RSS 的受控协议、3,120 字符整回合那 9.8% 的超额（已定位在 `CoreHarness.run` 之外）。**因此不宣布整个接入计划验收通过。**

---

**2026-10-18 状态同步（验收缺陷修复轮）**：独立验收发现的 2 个 P1 + 3 个 P2 与两个相邻门禁已在
[HR00–HR07 修复方案](../superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md) 下**全部关闭**
（六项独立探针 6 passed；逐 node 证据见[修复进度](harness-adoption-repair-progress.md)与
[验收表 HR-AC01–24](harness-adoption-repair-acceptance.md)）。本文档上文那条「仍然未验证」清单**不因本轮而改变**：
真实 Provider 写作质量、真实旧库副本、Docker 镜像构建、远程 CI、跨平台仍未验证；
**启动 RSS 与整回合两条预算仍未达标**（见上文预算表与 §5.2/§5.3 勘误），**整个 HA 接入仍未宣布验收通过**。
