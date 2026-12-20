# 项目整体评估与下一步（2026-12-02）

> 2026-12-16 注：本仓库许可已切换为 `AGPL-3.0-or-later`；文中买断、授权闸门与商业化建议属于 2026-12-02 的历史评估，不再作为当前计划。当前状态以 [重建进度](../rebuild-progress.md) 与 [计划索引](../../superpowers/plans/README.md) 为准。

- 评估对象：`main` @ `d71a1ea8`（工作树干净、与 `origin/main` 一致）
- 方法：读代码与全部计划/审计记录 + **实跑**六道门禁；未改生产代码、未写真实 vault、未调用真实 Provider、未重打安装包
- 结论一句话：**产品已经是一件能天天用的作品，工程资产在同规模项目里属上游；但"发布工程"没做完，测试基线红着 26 条，所以现在可自用、不可发售。**

## 1. 评分

| 维度 | 权重 | 得分 | 依据（实测，见 §2） |
| --- | --- | --- | --- |
| 产品完成度与可用性 | 25% | 9.0 / 10 | 六个工作面齐全、Agent/正典/图谱/蓝图/交付/RAG/MCP/桌面端均已落地；真实 vault 已有 10 章正文（本轮数 24,302 个非空白字符） |
| 工程质量与自动化 | 20% | 7.5 / 10 | 2,042 前端 + 371 浏览器 + 5,635 Python + 86 桌面用例通过，ruff/ESLint/typecheck/build/compose 全绿；**但 26 条 Python 常红，文档锚点与上游样本两道门自己就是红的** |
| 架构与可维护性 | 15% | 7.5 / 10 | 23 个路由模块、巨石拆分已执行（`story_state.py` 7,887→3,489 行）；仍有 12,322 行 `agent_store.py`、10,407 行 `agent_service.py` |
| 数据安全与可靠性 | 15% | 8.0 / 10 | CAS/Story Commit/检查点/unknown 态/自动补备份都真实存在；11-28 那次误写事故暴露的"修订不存正文"已修；仍有 1 处快照矩阵缺表 |
| 发布与商业化准备 | 15% | 4.5 / 10 | 安装包未签名/未公证、Windows 未真机验证、无自动更新、**安装包未内置第三方 notices**、无授权闸门、无支付 |
| 文档与知识资产 | 10% | 8.0 / 10 | 记录密度罕见（审计会写事故、写反例、写未验证）；代价是 247MB、部分索引已过期 |

**加权总分：76 / 100（B）**

三个观察角度：

| 角度 | 分数 | 含义 |
| --- | --- | --- |
| 作为自用写作工具 | 88 | 可以立刻用它写完一本书；数据路径、导出、备份、恢复都在 |
| 作为工程资产 | 80 | 测试/仪器/差分门比大多数商业产品都厚；扣分在"红着没人清" |
| 作为可售软件 | 52 | 授权、签名、公证、更新、法务 notices、Windows 真机，五件里做完了零件 |

## 2. 实测证据

| 门 | 命令 | 结果 |
| --- | --- | --- |
| Python 全量 | `.venv/bin/python -m pytest -q` | **5,635 passed / 27 failed / 19 skipped / 1 xfailed**，721.55s |
| Python 复核 | 同上 27 条 + 全新 `PYTHONPYCACHEPREFIX` | **26 failed / 1 passed** —— 有 1 条是树内 stale pyc 造成的假红 |
| 前端单测 | `npm --prefix frontend test` | **193 文件 / 2,042 用例全过**，29.8s |
| 浏览器门 | `npm --prefix frontend run test:browser` | **371 passed / 0 failed**，16.7min（含 perf-budget、accessibility） |
| 类型检查/构建 | `npm --prefix frontend run typecheck` / `run build` | 通过；354 个产物，最大 chunk 488KB（MarkdownEditor） |
| ESLint | `npm --prefix frontend run lint` | 0 error / 34 warning |
| ruff | `.venv/bin/python -m ruff check backend` | All checks passed |
| 桌面壳 | `npm --prefix desktop test` | 86 / 86 |
| compose | `docker compose config --quiet` | 通过 |
| 文档锚点门 | `.venv/bin/python scripts/docs_anchor_check.py` | **exit 1：25 处「文件不存在」+ 2 处「符号不存在」**，集中在 2 份 0.6.0 记录 |
| 上游样本门 | `.venv/bin/python scripts/p01_vendor_reference.py --verify` | 11 个文件报「缺失」，但文件都在 —— 根因是脚本把仓库路径写死成 `<REPO>` |

规模事实：`backend/` 247 个 `.py` / 130,034 行；`frontend/src` 456 个文件 / 111,404 行；`tests/` 407 个文件 / 114,540 行（测试:产品 ≈ 0.47）。407 个路由声明、23 个路由模块；Agent schema v33、Story schema v12。337 个提交、单一作者、2026-09-03 起。真实 vault 2.5GB（`story.sqlite3` 200MB、`agent.sqlite3` 439MB）。`docs/` 247MB。

## 3. 26 条 Python 失败的归因

先做了一次差分：在 `27ff6d8d`（今天更早的许可提交）的只读 worktree 里跑同一批用例 —— **25 条同样失败**，今天后三个提交没有新增产品失败；唯一"新增"的那条是路径依赖的夹具校验（有原件才会红）。所以这是**存量基线**，不是今天的回归。

| 类别 | 条数 | 代表 | 性质 |
| --- | --- | --- | --- |
| 新表/新阶段没登记进守卫 | 4 | `story_state_changes` 不在快照矩阵；`stage_story_changeset` 不在写网关审计；`entity_state` 未进投影期望；commit-restore golden | **最值得先修**：守卫是对的，红着就失去保护 |
| harness 事件序列变了、断言没跟 | 4 | `context_dispatched` 现在排在 `tool_requested` 前 | 测试漂移 |
| 异步准备（`turn` 可为 null） | 3 | 提交还在 `preparing`；202 vs 409 | 测试漂移（conftest 已有 helper） |
| 品牌/文案 | 4 | UA 断言 `StoryIDE/`，代码发 `Yanxu/0.6.0`；错误文案改过 | 测试漂移 |
| 任务策略/attention/模型目录/上下文预算 | 5 | session 页 attention 期望集合、`deepseek-docs` 目录名、必需项被挤掉 | 需逐条判定"产品变还是测试旧" |
| 环境/硬编码路径 | 3 | `p01_vendor_reference.py:41` 写死旧仓库绝对路径 | **真缺陷**，任何非作者机都红 |
| schema 夹具 | 1 | v6 升级用例没有 DROP 掉 v17 才有的表，preflight 正确地拒绝 | 夹具漂移 |
| Python 3.10 兼容 | 1 | 新增 `tests/test_license_posture.py:11` 直接 `import tomllib` | **真缺陷**：3.10 无此模块，CI 的 `python-floor` job 会挂 |
| 文档锚点 | 1 | `backend/agent_core/*` 已随 harness wheel 移出仓库 | **仪器门红了约 6 周** |

## 4. 这次挖到的新问题（前面记录里没有）

1. **CI 必挂**：`tests/test_license_posture.py` 顶层 `import tomllib`。`pyproject.toml` 的下界是 3.10，CI 有 3.10 job；仓库里本来就有专用守卫（`test_no_unguarded_tomllib_import_left_in_the_repo`）在报它，说明守卫有效但没被清。
2. **文档锚点门红**：`v0.6.0-p01-port-matrix.md` 等 2 份记录仍引用 `backend/agent_core/cancellation.py` 等 25 个已删除文件；该门从 harness 移出核心（`1fc0813f`，10-17）起就不成立。CI 跑这门，所以 `quality.yml` 是红的。顺手试了"加 `锚点基准`"这一招，在同一份文档的副本上实测：上游 TS 引用不再走上游树，缺陷 27 → **803**，所以这个门只能用(a)改引用形状或(b)声明免检两种办法清。
3. **硬编码旧仓库路径**：`scripts/p01_vendor_reference.py:41` `REPO = Path("<REPO>")`。仓库已改名 `yanxu-story`，换任何机器/目录该门都假红（2 条用例）。
4. **浏览器门会污染版本库**：`material-acceptance.spec.ts` 等把截图直接写进 `docs/implementation/**`。我跑完 371 项后 `git status` 多了 11 个已跟踪文件被改（PNG + `38-frame-rate.json`），已按 `HEAD` 字节还原。这意味着"干净工作树"永远要额外一步，也解释了历史上"463 个未跟踪文件"的痛。
5. **快照矩阵漏表**：`story_state_changes` 会被"删一条记录"带走、或按 `(record_type, record_id)` 指着它，却不在 `SNAPSHOT_TABLES` 也不在排除清单 —— 删了再粘回会静默少一份变更流水。
6. **写网关审计漏阶段**：`stage_story_changeset` 是耐久 stager，但 `STAGING_EXEMPTIONS` 没登记它，`uncovered` 非空。是"未审计的写路径"还是"该登记为豁免"，需要人判一次。
7. **仓库卫生**：14 个本地分支（除 main 外 12 个已并入 main、1 个 alpha 分支未并）、12 条 worktree 记录（10 条 prunable、目录已不存在），`<VOLUME>/coding/yanxu-h50-frontend` 占 460MB 且其分支已被 main 完全包含。
8. **备份时效**：最近自动备份 `auto-20261201-091909.zip`（12-01 09:19），已超过 24h 阈值；机制是"启动时补"，所以只要不启动应用就不会备份。
9. **备份没有保留策略**：`story_backup.py` 只负责"过期就补"，全仓找不到按份数/总量清理旧备份的代码；`data/.storyide/backups` 现在 6 个条目 **1.1GB**。按每日启动 + 157MB/份估算，一年约 50GB，本地-first 软件不该这样长。

## 5. 下一步

### P0 —— 本周内（约 1–2 天），把门禁恢复成"绿=真绿"

1. `scripts/p01_vendor_reference.py:41` 改成 `Path(__file__).resolve().parents[1]`（预期 2 条 reference_integrity 转绿）。
2. `tests/test_license_posture.py` 给 `tomllib` 加 3.10 兜底（仓库已有手写解析可复用），**这是 CI 现在的真断点**。
3. 文档锚点门：**不要**用"加 `锚点基准` 一行"糊过去 —— 本轮在副本上实测过，一加基准，上游 TS 路径就不再走上游树，缺陷从 27 涨到 **803**。正确修法二选一：(a) 把两份记录里 **25 处** `backend/agent_core/*` 引用改成符号/叙述形式（这些模块已随 wheel 移出仓库，本来就不该再当活锚点）；(b) 把这两份明确标为"历史档案"并从 `scripts/docs_anchor_check.py#DEFAULT_DOCS` 移出、写明理由（有 `k01-contract-inventory.md` 免检先例）。另外 1 处符号已改名：`test_an_orphaned_running_child_is_requeued_after_the_grace_period` → `test_an_orphaned_running_child_is_reclaimed_with_a_new_attempt`。验收：`docs_anchor_check.py` exit 0。
4. 三条"新东西没登记"的守卫：`story_state_changes` 决定进 `_RESTORE_ORDER` 还是写进 `MATRIX_EXCLUSIONS` 并给理由；`stage_story_changeset` 进 `STAGING_EXEMPTIONS`（先确认它确实非正典+幂等）；`entity_state` 与 commit-restore golden 确认是有意新增后更新期望。
5. 11 条"契约变了测试没跟"逐条判定后修：**不许只把断言改松**，要给判定理由（和仓库既有口径一致，比如"语义真的变了"才改假设）。
6. 给 CI 加落棘轮：把剩余已知红进 `tests/known_failures.txt`，套件与名单比对，**只许减不许增**。否则下一次改动的 agent 还要像我这次一样开 worktree 跑差分手算。

### P1 —— 两周内，把"能卖"补齐

7. 授权 T01–T02（`backend/licensing.py` + `GET /api/license` + `/api/config.licenseState`）：默认全免费、零行为变化，是唯一可独立合入的商业切片。随后 T03–T05（403 `license_required`、前端锁定态、离线签发 CLI）。
8. 安装包合规：Electron `extraResource` 与 PyInstaller `datas` 都把 `docs/licenses/` 带进去 —— 现在两处都没有，分发即侵权（方案 §10 自己也点了这条）。
9. 发布工程：Developer ID 签名 + notarytool 公证；`desktop-installers.yml` 在 Windows runner 上真跑一次 NSIS；至少做"检查更新"。
10. 备份保留策略：保留最近 N 份 + 总大小上限；删前先验证 zip 完整、只删 `auto-*`，并给作者一个"立即备份/恢复"的可见入口。
11. 真实 Provider canary 复跑（需要你的 key 授权）：现有 `canary/p10-provider-canary.json` 是 10-30 的 401，**不能当作"生成质量已验"**。

### P2 —— 一两个月，增长

12. 免费档跑通"30 万字一本"的端到端验收（方案 §3 判据 1 自己写的发版门）。
13. 协作/发布/同步（方案 B1 章节认领）等买断有收入再立项。
14. 启动 RSS 预算（历史一直未达）与无遥测前提下的崩溃诊断。

## 6. 需要你拍板

- 买断首发价 / 正式价（方案建议 ¥199 / ¥399）。
- 本地 RAG 与 MCP 留在买断，还是下放免费（建议保留在买断）。
- 单章审阅是否留免费（建议留，它是转化钩子）。

## 7. 边界（没做什么）

- 没有调用真实 Provider；没有跑 P02 变异电池（会逐条改写生产文件）；没有重打安装包；没有在真实 vault 上做任何写操作。
- 没有修任何代码或测试；本次只读 + 跑门禁 + 记录。跑浏览器门产生的 11 个证据文件改动已按 `HEAD` 字节还原，工作树回到干净状态。
