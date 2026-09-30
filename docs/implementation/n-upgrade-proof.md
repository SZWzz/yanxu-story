# N09 升级预检、安装版 CLI 与负载证明

日期：2026-09-30。阶段：N09 已交付；N10 正在验收。数据来自隔离临时 vault，报告不表示访问过真实用户 vault。

## 实现范围

- `backend.schema_versions` 集中声明 Story schema v2 与 Agent schema v9。`StoryStateStore` 在任何目录创建或 DDL 前只读检查 Story/Agent marker；Agent 形状预检也在 Story 首次写入之前运行。
- `backend.upgrade::diagnose_database` 以 SQLite read-only 连接识别 schema，不创建 Store。`backend.upgrade::preflight_upgrade` 把一致 SQLite 快照放进临时目录，完整运行当前 Store 初始化器，并比较源文件 hash、WAL 指纹、schema 与逐表逻辑行指纹；结果为 `new_vault`、`up_to_date`、`upgrade_required`、`manual_review` 或 `unsupported_schema`。磁盘不足、形状不完整、迁移异常或测量期间源数据库变化均不报告可升级。
- `backend.upgrade::upgrade_vault` 只发布新的目标 vault：先用 SQLite backup API 生成并校验单文件旧 schema 数据库快照，再把源 vault 的文稿副本与该快照组成 staging vault、运行迁移，最后将目录原子改名到一个不存在的新目标。源 vault 不被写入或替换；目标发布失败时清理 staging 并保留源与已验证快照。命令要求维护窗口，因为数据库/WAL 指纹无法冻结正在服务的 Markdown 文件。
- `backend.cli::cli_main` 提供显式 `diagnose`、`preflight`、`upgrade` 与 ZIP `restore`；不带子命令的已安装 `storyide` 仍启动服务。`backend.sqlite_support::open_readonly` 允许无 sidecar 的 ZIP 恢复数据库以只读模式打开，不留下 WAL/SHM。

示例（优先停掉 StoryIDE，再执行升级）：

```sh
storyide diagnose --vault /path/to/vault --project-id alpha
storyide preflight --vault /path/to/vault --project-id alpha
storyide upgrade --vault /path/to/vault --project-id alpha \
  --target /path/to/vault-upgraded --backup /path/to/recovery/pre-upgrade.sqlite3
storyide restore /path/to/project-backup.zip \
  --target /path/to/restored-vault --project-id alpha
```

`--vault-root` 与 `--vault` 等价。省略 `--vault` 时读取当前配置；省略项目 ID 时使用配置项目，显式 vault 下则取 `STORY_PROJECT_ID` 或 `default`。升级目标和预升级快照必须是新路径，快照须位于源 vault 外。`.sqlite3` 是**数据库恢复快照**，不是项目 ZIP；`restore` 命令只处理 StoryIDE 项目 ZIP。升级前的原 vault 保持可用，操作者应保留它作为整体回退副本；不要让旧引擎打开已迁移的新目标数据库。

## 判据与实测

### 聚焦测试

先加未知 Story/Agent schema、预检只读、备份与中断恢复、坏输入/空间不足、CLI 显式路径和 ZIP 恢复用例；实现前 `tests/test_upgrade_workflow.py` 有 **7 项预期失败**。实现后的聚焦命令：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q \
  tests/test_upgrade_workflow.py tests/test_backend_cli_entrypoint.py \
  tests/test_backup_restore_gates.py tests/test_project_backup_service.py \
  tests/test_agent_durability.py --tb=short
```

结果 **75 passed, 1 existing Starlette/AnyIO deprecation warning**。同一组以 `-p vaultguard` 重跑为 **75 passed**，vaultguard clean。

未来 schema 首次开启用例分别伪造 Story 与 Agent marker，确认拒绝前后数据库 SHA-256 相同；diagnose 不构造 Store；preflight 对临时源 vault 前后 hash 不变；坏备份、空间不足、非空恢复目标与注入的迁移中断均明确拒绝。中断发生时源数据库仍逐字节不变，预升级快照保留，目标目录未发布。ZIP 恢复用新目标目录读回合成角色“安装态角色”。

### 包外 wheel

`.venv/bin/python scripts/n09_install_upgrade_proof.py` 将 wheel 安装到仓库外临时 `--target`，再从另一工作目录运行安装版 `storyide` entry point、发起 `/health`，停止服务后执行 diagnose/preflight/升级副本/ZIP restore。报告 7/7 claims 成功：wheel `storyide-0.6.0-py3-none-any.whl`；`/health` 返回 200；`backend.main` 解析到临时安装目录；diagnose 为 `supported`；preflight 源 hash 前后同为 `d02cf764fded0867ab5305e94efe0b7b5dab15b9709705f016783a2019e7c9f3`；升级副本发布成功；ZIP 恢复读回“安装态角色”。原始报告为 `docs/implementation/fixtures/n09-installed-wheel.json`（本机忽略文件，不是已提交夹具）。

该 wheel 没有包含前端构建目录，`/health` 显示 `ui_not_built`；本证明覆盖包外 Python 启动和维护命令，不证明 wheel 提供浏览器 UI。

### 1,000 文稿、多项目与恢复

`.venv/bin/python scripts/n09_load_proof.py` 在一次性临时 vault 运行两个 project，各 500 个 UTF-8 中文名 Markdown 文件；写入 100 条消息 / 50,790 字符 history、1,000 个事件，并在两个项目并发完成各 20 次暂停/继续周期，再对 Alpha 做 ZIP 备份与恢复。Provider 调用数为 0，真实 vault 访问为 false。报告 `n09-load-v1`：写 1,000 文件 67.170 ms；追加 1,000 事件 1,924.621 ms；恢复快照 1.166 ms；双项目 40 次暂停/继续 73.043 ms；项目备份/恢复 132.908/180.784 ms；ZIP 197,989 bytes；恢复后 Alpha 文件 500/500；峰值 RSS 48,594,944 bytes。该工具只跑一个样本；N09 没有为这些指标设性能阈值。原始报告为 `docs/implementation/fixtures/n09-load.json`（忽略文件）。

### P06 流窗口与仪器修正

N07 将 SSE `id:` 改成绑定 project/session/epoch/sequence 的 opaque Base64URL cursor，P06 旧配对器误把它当数字行 ID。修正前一趟虽有 936/1,144 个错配，但不作为产品或性能结果；后续判据接受匹配 opaque cursor、拒绝 sequence 不符和 scope 不符，并让 `generation_to_delivery_ms` 校验游标与事件 payload，继续兼容旧数字 ID。N10 发现 StubProvider 原先一次性构造并写完全部响应帧，会让首正文测量包含尾部序列化时间；因此新增可选逐帧写出/flush 模式，并让 P06 窗口明确启用。默认 stub 行为不变。随后发现 P06 收集器在 `assistant_message_completed` 就启动下一条 session，但该事件早于服务端 `finalize_success`、记忆投影与 `run_finished`；已改为等待真正终态，避免相邻样本与上一回合收尾重叠。新增增量传输和终态边界判据后 `tests/test_p06_quiet_window.py` **20 passed，vaultguard clean**；完整 `tests/test_agent_stub_provider.py` **22 passed，vaultguard clean**。

#### N09 历史窗口（保留，不作为当前 N10 判定）

| 窗口 | 条件与安静门 | 主要结果 | 历史判定 |
| --- | --- | --- | --- |
| A（`n09-p06-A-cursorfix.json`） | 4×27 回合、丢首回合、`STUB_DELAY=0`；load1 峰值 1.967，低于 2.0 | short/long 各 104 回合；首事件 P95 34.011/33.282 ms；整回合 P95 86.409/92.642 ms | 长答 **92.642 ms** 超过 80 ms 门；转 N10 复核。 |
| B（`n09-p06-B-cursorfix.json`） | 4×27、`STUB_DELAY=250 ms`；load1 峰值 2.425，安静门失败 | 进度帧 P95 27.264 ms，正文帧 P95 39.273 ms | 不作预算判定，转 N10 合格窗口重测。 |

#### N10 流式 StubProvider 重测

| 窗口 | 条件与安静门 | 主要结果 | 当前判定 |
| --- | --- | --- | --- |
| A（`n10-p06-A-final-serial-20260930.json`） | 4×27、每进程丢 1 回合、delay=0、short+long；峰值 1.405 / 2.0 | short/long 各 104 回合；首事件 P95 28.540/28.832 ms；整回合 P95 72.304/**80.144** ms | long 超 80 ms 门 0.144 ms。 |
| A repeat（`n10-p06-A-final-serial-repeat1-20260930.json`） | 同条件；峰值 1.534 / 2.0 | short/long 各 104 回合；首事件 P95 29.298/29.549 ms；整回合 P95 77.019/**81.877** ms | long 超 80 ms 门 1.877 ms。 |
| B（`n10-p06-B-final-serial-20260930.json`） | 4×27、每进程丢 1 回合、delay=250 ms、short；峰值 1.976 / 2.0 | 104 回合；进度生成→交付 P95 23.864 ms；正文 delta P95 40.398 ms、worst 44.209 ms；0 ID 错配 / 0 时钟异常 | 满足 ≤50 ms 固定交付预算。 |

A 的两个最终串行窗口都过了安静门，且 ID/时钟判据为 0 异常；不是环境阻塞，但 long 整回合仍超过 80 ms。A 的 `STUB_DELAY=0` 不具备生成→交付预算资格。B 是该交付门唯一有效条件并已通过。此前流式报告 `n10-p06-A-streaming-20260930.json`、`n10-p06-A-streaming-repeat1-20260930.json`、`n10-p06-B-streaming-20260930.json` 在收集器边界修正前采集；它们把 `assistant_message_completed` 当成样本终点，保留为诊断值，不用于当前预算结论。第一次沿用整包序列化模式的 N10 结果也保留在嵌套 raw fixture 路径，不用于当前结论。原始窗口位于忽略目录 `docs/implementation/fixtures/p01-perf/`，清理后副本及 digest 位于 `fixtures-for-commit/p01-perf/`。

## 未验证与回退边界

- 当前证明环境为 macOS 27.0.1 arm64、CPython 3.12.13、SQLite 3.54.0。Windows 文件占用/目录发布、Linux、实际磁盘耗尽、断电级中断和生产 vault 均未测试；低空间为隔离用例。
- 升级工具只指纹数据库及 WAL，不锁定 Markdown 文稿。运行维护命令前必须停止 StoryIDE，否则源文稿与数据库可能来自不同时间点。
- 没有运行真实 Provider canary；本地 stub、包启动和 N 确定性评测都不构成真实写作质量结论。未实施 RET 删除。
- 2026-09-30 的串行 P06 A 两个窗口曾超过固定 80 ms 门；该状态由 2026-10-01 的 DEV-20261001-098 更正：末轮性能优化后两趟独立 A 长答 P95 为 79.719/78.385 ms，最终 B 正文 delta P95 为 44.669 ms，均在固定门内。此前窗口仍作为诊断证据保留，不替代最终代码窗口，也不归为环境阻塞。
