# N 能力补齐：N01 基线与合成场景

更新：2026-09-30。本文记录 N01 当前工作树实测、可复用的合成数据形状和后续量测条件。N01 没有修改产品代码、数据库或真实 vault。

## 1. 采样快照

| 项目 | 本轮实际值 |
| --- | --- |
| 日期 / 分支 | 2026-09-30 / `codex/k-context-contract-repairs` |
| HEAD | `792ffd12934536b269593f098005f744c677b9ee` |
| 工作树 | 开工前已有 19 个 tracked path 变更，以及 K/R baseline、审查材料等 untracked 文件；未暂存、未提交、未清理。N01 新增本文件与 [n-contracts.md](n-contracts.md)。 |
| Python / SQLite | 项目 venv Python 3.12.13；SQLite 3.54.0 |
| 主机 | macOS 27.0.1 arm64 |
| 前端工具链观察值 | Node v22.23.1，npm 10.9.8；N01 未改前端或跑前端门 |
| 隔离边界 | pytest `tmp_path` 临时目录；`vaultguard` 结尾报告没有读写 `data/.storyide/` |

工作树中 R 的 Provider 刷新、app factory、project deletion 及其测试仍是未提交现状；本基线是这些改动叠加在 HEAD 上的**工作树基线**，不等于干净 HEAD 基线。原先文档所列 DEV-080 的 1734 passed 是 R 历史验收数，不记作 N01 实测。

## 2. 本轮隔离回归

执行命令：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_agent_durability.py \
  tests/test_agent_artifacts.py \
  tests/test_agent_p08_checkpoint.py \
  tests/test_agent_stream_recovery.py \
  tests/agent_runtime \
  tests/test_agent_authorization.py \
  tests/test_project_backup_service.py \
  tests/test_backup_restore_gates.py \
  tests/test_agent_release_hardening.py \
  tests/test_release_paths.py \
  tests/test_backend_bootstrap.py \
  tests/test_bootstrap_runtime.py \
  tests/test_story_api.py \
  tests/test_story_knowledge.py \
  tests/test_agent_context_scope.py \
  tests/test_agent_memory.py
```

第一次在默认沙箱权限下启动：loopback provider fixtures 因 `PermissionError: [Errno 1] Operation not permitted` 无法绑定 `127.0.0.1`，报告 58 failed；失败都发生在 socket bind 阶段，不能作为产品断言结果。获准启用本地 loopback 后，**同一命令重跑：531 passed, 1 warning in 75.86s**；`[vaultguard] clean: no test touched .../StoryIDE/data/.storyide`。唯一 warning 是现有 Starlette/AnyIO `BlockingPortal` 弃用提示。未发现未解释的 Agent、backup、bootstrap、release、K/R 基础回归红项。

该组合覆盖 Agent durable attempt/retry/unknown、artifact、checkpoint/history、SSE 恢复、core/provider/runtime、authorization、项目 backup/restore、启动与 app 隔离、CLI/wheel release path、story API、K context/knowledge/memory。它不是 Python 全量或前端/browser 全量门。

## 3. 可重复的合成种子

以下身份和文字只用于测试，不对应真实 vault 内容。N02 切片应先把它固化为可执行 pytest fixture；本表是 N01 冻结的数据形状与预期判据。

| 夹具 | 固定输入规模 | 必须观察的结果 | 未来覆盖 |
| --- | --- | --- | --- |
| `project-alpha` / `project-beta` | 2 个 project；每个 project 有独立 Agent session。两边各放一个显示名相同的“第一章”，底层 `chapter_id` 不同 | 任务按 target ID 找到目标；同名不回落；beta session/item 不得由 alpha 查询、更新、备份或游标读取。N02-B 已用合成 session 验证关联时项目不串线 | N02、N04、N07 |
| 多目标任务 `task-alpha-1` | N02-A/B/C 已执行 3 个 item：`chapter-a1@rev-a1`、`chapter-a2@rev-a2`、`document-a1@sha256:…`；ordinal 0/1/2；2 个同项目 session，授权模式 ask/full 不同；摘要/决定引用合成 turn 与 artifact 版本 | item ID 与顺序稳定；关联显式持久化；新 session 不吸收旧 transcript 或 authorization；旧 base version 在运行前冲突。turn.version 或 artifact.artifact_version 改变后，summary/decision 显示 `stale` 且不可接受。N02-B 已验证 session 历史与授权独立 | N02、N03 |
| 目标歧义 | `chapter-a1` 与 `chapter-a2` 展示标题完全相同，但 ID、revision 不同 | 只执行 request 中绑定的 ID/revision；不得通过标题、路径尾段或“当前章节”猜测 | N02 |
| 长 history | UTF-8 合成 message 序列分别达到 120,000 chars（当前 run cap）、480,000 serialized chars（当前 durable Agent history cap）、1,200,000 chars（当前 envelope cap）的 80% / 100% / 101%；混合 ASCII 与 CJK | 每一层按自己的既有上限拒绝或裁剪，失败有显式状态；不能将字符数报告成字节数；项目恢复后原边界不放宽 | N02、N08、N09 |
| 多字节 payload | N02-A 已运行 32 个目标的 emoji/CJK 合成请求；task JSON cap 40 KiB UTF-8；N02-C 已运行 20,000 emoji summary 请求，summary/decision JSON cap 78 KiB UTF-8；超限均为 413 且不落候选 | 新 payload cap 按 `len(serialized.encode("utf-8"))`；既有 `serialized_size` 口径继续作为字符数观察，不静默改变旧 API | N02、N05、N06 |
| 部分结果与重试 | 3 item；item 1 成功、item 2 provider 失败后新 attempt 重试、item 3 等待 | 成功 item 不重写；retry 是新 attempt；usage 不重复加总；整体状态显示部分结果而非全成功 | N03、N04 |
| 事件与恢复 | 单 session 依次写 1,000 / 10,000 条合成 sequence，另开一项目相同 sequence 范围 | 断线从 cursor 恢复不漏/重放；跨 project/session cursor 不可用；event sequence 不复用；snapshot watermark 与投影一致 | N07 |
| 文件压力 | 2 project，各 500 个短文件，总计 1,000 文件；另加长 Agent history 与 3 item task | 记录扫描/启动/备份/恢复时间、峰值内存和数据库增长；数据不得串项目 | N09 |

跨项目试图引用 session、item、artifact、cursor 或 backup 内容，一律用相同的不可探测 404 预期；不会在夹具里复用真实项目 ID、真实章节正文、Provider 凭据或真实 vault 路径。

## 4. 性能条件与阈值来源

### 已有测量，可作比较基线

| 量具 / 条件 | 样本与结果 | 解释 |
| --- | --- | --- |
| DEV-080 P06 A | `P06_PROCESSES=4`、`P06_TURNS=27`、每进程丢 1 个、`STUB_DELAY=0`、short+long；每种形状 n=104。重跑 peak load 1.863/2.0；首事件 P95 26.159/26.700 ms；整回合 P95 69.764/77.837 ms | 与 R 当前 Provider 刷新路径同一脏工作树；固定门为 peak ≤2.0、首事件≤40 ms、整回合短/长预算≤100/80 ms。零延迟窗口不用于生成→交付预算。失败安静条件窗口 2.122 原样保留为排除样本。 |
| DEV-080 P06 B | 4×27、每进程丢 1 个、`STUB_DELAY=0.25`、short；104 turns / 416 对进度样本。peak 1.999/2.0；进度交付 P95 25.014 ms；生成→交付 P95 38.193 ms、worst 41.989 ms | 当前固定生成→交付预算 ≤50 ms；无 ID/时钟异常。N01 未重复运行这两个已归 R 验收的昂贵窗口。 |
| K10 context/记忆 | DEV-080/R→N handoff 所列 K01 五轮中位数仍在 K10 固定预算内；1,000/10,000 记忆条建立/探测约 3.50 s/596 ms 与 32.92 s/4.70 s | 历史 K 数据，不冒充 N01 重测；N08 复用 fixture 和硬判据，N 不实现第二套上下文策略。 |

详细 P06/K 原始与净化报告保留在现有 `docs/implementation/fixtures*` / baseline 材料；N01 未重写它们、未更改 digest manifest。新报告继续遵守原始 fixture 忽略、净化副本外置 pin 的规则。

### N 新指标：量法先冻结，未知阈值只报告

| 指标 | 规模/样本计划 | 阈值来源与当前结论 |
| --- | --- | --- |
| 创建/更新 3-item task、跨 session link、列表/详情 | 每种正确性断言固定 2 project / 3 items / 2 sessions；CAS 竞态至少 30 次并发配对 | 计划已有“至少三项目标”和项目隔离硬条件。latency 没有既定门，先报告 P50/P95，不可宣称达标。 |
| task item pause/resume/restart | 3 items、在 item 1 的授权操作安全边界停住；重复 pause/resume 与 restart 各覆盖 | each-once、unknown/approval 不被改写是正确性硬判据；绝对耗时阈值未定，只报告。 |
| admission/backpressure/fairness | 1、2、4 并发尝试；2 个 project 交替排队；队列满、取消、重启分别注入；计时每条件 5 个窗口 | P06 的 4×27 只校准本机回合与流，不代表支持 4 workers。N 默认仍单 worker；N05 先确定 row-count cap 与正式阈值，之前数据只报告。 |
| event snapshot/restore | 每 session 1,000 与 10,000 events；对 snapshot/新事件/清理崩溃各 30 次注入；整库增长记录原始 bytes | 没有既定磁盘上限或 retention 天数，空间和耗时只报告；不可凭分页长度宣称磁盘有界。 |
| 安装/升级压力 | 1,000 文件、2 project、长 history、task/artifact/event 数据；功能场景至少重复 5 次 | 1,000 文件来自 N09 计划；完整升级/恢复 hard gates 来自 N09；新增 wall-time/内存阈值未批准，先给分布和条件。 |

所有计时报告写明代码指纹、OS/Python/SQLite、样本数、预热/丢弃样本、输入规模、延时模型、临时 vault、失败/skip 名称及数据哈希。硬门只采用计划或作者已固定的预算；没有阈值的 N 指标保持 report-only，不能用单次最快值或跨条件中位数宣告通过。

## 5. N01 样本边界与下一项

- 当前实测：上表 531 项隔离回归通过，vaultguard clean；P06 A/B 和 K10 数字是明确标注的 DEV-080/K 历史基线。
- 未做：未跑 Python 全量、前端、browser、P06 新窗口、真实 Provider、mutation battery 或 wheel 安装；未读写真实 `data/.storyide/`；未创建生产数据迁移。
- N01 退出：B05 每项均有当前 owner、测试计划和数据影响；聚焦正确性门无未解释红项；N02 fixture/指标口径明确。N01 关闭，后续进入 N02。
