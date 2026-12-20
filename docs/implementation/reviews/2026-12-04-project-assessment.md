# 项目整体评估与下一步（2026-12-04）

- 评估对象：`main` @ `03062373`（工作树有本轮改动，见 §6）
- 方法：读代码与全部计划/审计记录 + **实跑**全部门禁；未改真实 vault、未调用真实 Provider、未重打安装包
- 结论一句话：**产品能天天用，工程资产在上游；上一轮评估的"门禁红着"已经清零，但浏览器门其实已经坏了 3 天没人发现 —— 这才是本轮最重要的发现。**

## 1. 与 2026-12-02 评分卡的差异

上一轮（`d71a1ea8`）的结论是「可自用、不可发售」，扣分主要在 26 条 Python 常红与两道红门。本轮实测：

| 项 | 2026-12-02 | 2026-12-04 实测 | 判定 |
| --- | --- | --- | --- |
| Python 全量 | 5,635 passed / **26 failed** | **5,719 passed / 0 failed** / 20 skipped / 1 xfailed | ✅ P0 已收口 |
| 文档锚点门 | exit 1（25 处文件不存在） | **exit 0** | ✅ 已修 |
| 上游样本门 | 11 个文件假红（写死旧路径） | **exit 0**（`REPO = Path(__file__).resolve().parents[1]`） | ✅ 已修 |
| 3.10 `tomllib` | 顶层 import，CI 必挂 | 已改动态取模块 | ✅ 已修 |
| 前端单测 | 2,042 | **2,058**（197 文件） | ✅ |
| 桌面壳 | 86 | **87** | ✅ |
| 浏览器门 | 371 / 0 | **374 / 0**（修复后；修复前 **283 failed / 5 passed**） | ⚠️ 见 §2 |
| 安装包 notices | 未内置 | sidecar `_internal/docs/licenses` 实测存在 | ✅ 已修 |
| 备份保留策略 | 无 | `prune_story_backups`（keep=14 / 10GB）+ 6 条判据 | ✅ 已修 |
| 授权闸门 | 无 | `backend/licensing.py` + T01–T05 + 4 套判据，`enforce=false` 默认零行为变化 | ✅ 已修 |

**P0 与 P1 的代码部分确实做完了。** 上一轮评分卡列的 9 条新问题里，7 条已关闭。

## 2. 本轮最重要的发现：浏览器门已坏 3 天，且失败信息指错方向

`ec3913a7`（2026-12-03 13:19，"config: require account sign-in in this workspace"）把
`identity.url: "https://yanxu.983226.xyz:8443"` 写进了仓库 `config.yaml`。这是作者本机要登录的
合理需求，但它同时改掉了**所有测试的输入**：

- `playwright.config.ts` 只设了 `AUTHENTICATION_ENABLED=false`，没设 `STORYIDE_IDENTITY_URL`；
- 引擎在 `identity.url` 非空时要求账号会话，于是临时 vault 里每个 `/api/*` 都回 **401**；
- 实测 **283 failed / 5 passed**，而失败信息是
  `TypeError: Cannot read properties of undefined (reading 'projectId')` ——
  它指向 `existing-story-workspace.ts:5`，看起来像 helper 的 bug，实际根因在 200 行外的配置。

这条比"26 条红"更危险：26 条红是**看得见的红**，而这条是**门禁自己坏了却报别处的错**。
如果 CI 在跑，它会在 12-03 就红；但本地没人跑全量浏览器门，于是坏了 3 天。

**已修**：`playwright.config.ts`、`isolatedBackend.ts`、`onboarding.spec.ts`、`perf-budget.spec.ts`
四处显式 `STORYIDE_IDENTITY_URL: ''`；新增判据
`test_the_browser_gate_never_inherits_the_repository_identity_config`，扫描**每一个** `spawn(`
的文件，漏一个就红。修复后 **374 / 0**。

## 3. 第二个发现：浏览器门会改写已提交的证据

评分卡记过这条（第 4 项），本轮实测确认：跑完 374 项后 `git status` 多出 **9 个已跟踪 PNG**
被改（`docs/implementation/evidence/hup/visual/*`、`author-materials-ac-screenshots/*`）。

后果不是"多一步还原"，而是**证据会漂**：提交过的截图被下一次跑覆盖，而文档仍按旧图描述，
谁也不知道哪张是真的。`docs/implementation/evidence/hup/18-gates/README.md:154` 就按文件名
引用这些图。

**已修**：新增 `frontend/browser-tests/evidence.ts#evidenceDir`，默认落
`frontend/test-results/evidence/`（已在 `.gitignore`），只有显式设
`STORYIDE_EVIDENCE_DIR=docs/...` 才写回仓库。6 个 spec 改用它；新增判据
`test_the_browser_gate_does_not_rewrite_committed_evidence` 禁止 spec 里出现
`join(... 'docs' ...)`。修复后跑全量门，`docs/` **零污染**。

## 4. 现在的真实短板

门禁全绿之后，剩下的问题按"离作者多远"排序：

### 4.1 发布工程（唯一挡住"能卖"的一层）

| 项 | 状态 | 阻塞原因 |
| --- | --- | --- |
| macOS 签名 + 公证 | 未做 | 需 Developer ID 证书与 Apple 账号（**作者门**） |
| Windows 真机安装 | 未验证 | 需 Windows 机器（**作者门**） |
| Electron 安装包层 | 未跑 `package` | 依赖上面两项 |
| 真实 Provider canary | 报告是 2026-10-30 的 401 | 需一次性 key（**作者门**） |
| 自动更新 | 只有"检查更新"（手动查 GitHub） | 未做下载/安装 |

这五项**没有一项是代码问题**，全是"需要作者提供资源或机器"。这是当前最诚实的边界。

### 4.2 授权闸门已就位但没开

`licensing.enforce=false`，所有能力按免费档开放。T01–T05 已落地、有判据、默认零行为变化。
**开闸门是一个配置改动，不是开发任务** —— 但它会立刻改变产品行为，所以必须由作者决定
"什么时候开始收钱"。

### 4.3 巨石文件

`backend/agent_store.py` 12,341 行、`agent_service.py` 10,407 行。上一轮评分卡给架构 7.5/10
就是扣在这里。但这两个文件**没有 TODO/FIXME**（全 backend 只有 1 处），说明它们是"大而稳"
而不是"大而烂"。拆它们的收益是长期可维护性，风险是动到 Agent 核心 —— **不建议现在动**。

### 4.4 仓库卫生

15 个本地分支（1 个未并入 main）、12 条 worktree 记录（10 条 prunable，目录已不存在）、
`docs/` 247MB、`.git` 204MB。这些不影响功能，但每次 `git worktree list` 都在提醒。

### 4.5 备份目录 1.3GB

保留策略已生效（keep=14 / 10GB），但目录里还有 4 个**非 `auto-*`** 的手工备份
（`pre-audit-fixes-*.zip` 等，共 1.0GB），`prune_story_backups` 刻意不碰它们 —— 这是对的
（手工备份是作者的决定），但作者可能不知道它们还在。

## 5. 下一步建议

### 立刻可做（不需要作者资源，1–2 天）

1. **把浏览器门接进 CI 的必跑路径**。现在 `quality.yml` 有 browser job，但本轮证明"本地不跑
   就发现不了"。建议加一条 pre-push 钩子或 `make check`，让"改配置"这类改动无法绕过。
2. **给 `config.yaml` 的 `identity.url` 加一条注释**，说明"改这里会让浏览器门全红，除非同时
   改 `playwright.config.ts`"。本轮已经用判据兜住了，但注释能省下一次排查。
3. **清理 worktree**：`git worktree prune` + 删 10 条 prunable 记录，回收
   `<VOLUME>/coding/yanxu-h50-frontend` 的 460MB。

### 需要作者拍板（阻塞发布）

4. **签名与公证**：提供 Developer ID 证书与 Apple 账号，或明确"首发就是未签名测试版"。
5. **Windows 真机**：跑一次 `desktop-installers.yml` 的 NSIS job。
6. **真实 Provider canary**：提供一次性 key，把 2026-10-30 的 401 报告换成真实成功。
7. **授权闸门开启时机**：`licensing.enforce` 从 `false` 改 `true` 的那一刻，产品开始按档位
   限制能力。建议先在免费档跑通"30 万字一本"的端到端验收（方案 §3 判据 1）再开。

### 不建议现在做

8. 拆 `agent_store.py` / `agent_service.py`：大而稳，动它风险高于收益。
9. 协作/发布/同步（方案 B1）：等买断有收入再立项。

## 6. 本轮边界

- 改了 15 个文件：登录页扉页（上一轮遗留）+ 浏览器门隔离（本轮主项）。
- **没有**改真实 vault、没有调用真实 Provider、没有重打安装包、没有开授权闸门。
- 跑浏览器门产生的 9 个证据文件改动已按 `HEAD` 字节还原；修复后复跑确认零污染。
- 新增文件 `frontend/browser-tests/evidence.ts` 已 `git add`（`test_release_paths.py` 要求
  Dockerfile COPY 源必须在索引里）。

## 7. 实测命令与结果

| 门 | 命令 | 结果 |
| --- | --- | --- |
| Python 全量 | `PYTHONPYCACHEPREFIX=/tmp/pycache-final .venv/bin/python -m pytest -q` | **5,719 passed / 0 failed** / 20 skipped / 1 xfailed，674.84s |
| 前端单测 | `npm --prefix frontend test` | **2,058 passed**（197 文件），31.42s |
| 桌面壳 | `npm --prefix desktop test` | **87 passed / 0 failed** |
| 浏览器门 | `npm --prefix frontend run test:browser` | **374 passed / 0 failed**，16.7min |
| 类型检查 | `npm --prefix frontend run typecheck` | 通过 |
| 构建 | `npm --prefix frontend run build` | 通过，354 产物 |
| ESLint | `npm --prefix frontend run lint` | 0 error / 34 warning（基线） |
| 文档锚点 | `.venv/bin/python scripts/docs_anchor_check.py` | **exit 0** |
| 上游样本 | `.venv/bin/python scripts/p01_vendor_reference.py --verify` | **exit 0**（11 文件逐字节一致） |
| 浏览器门隔离判据 | `.venv/bin/python -m pytest -q tests/test_browser_spec_isolation.py` | **8 passed** |
| 发布路径判据 | `.venv/bin/python -m pytest -q tests/test_release_paths.py` | **20 passed** |
