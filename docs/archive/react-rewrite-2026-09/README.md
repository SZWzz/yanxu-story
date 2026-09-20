# React 重写计划（计划 1 / 2 / 3A）— 已作废归档

**作废时间**：2026-09-20。**由所有者裁定**：后续前端方案有大变化，现有 React 重写实现与
未完成的计划一并停用。归档而非删除，是为了保住里面**与前端实现无关的实测结论**。

## 代码去了哪里

| 内容 | 位置 | 复原方法 |
| --- | --- | --- |
| 全部已提交的前端（含旧版 `app.js` 15,376 行 / `index.html` 10,914 行、门禁脚本、oracle、新版 `src/` 114 个文件） | tag `archive/pre-frontend-reset-2026-09-20` → commit `e1c7414` | `git checkout archive/pre-frontend-reset-2026-09-20 -- frontend` |
| 磁盘上的整个 `frontend/`（486M，含 git 未跟踪的 `vendor/` 215M、`public/` 32M、`node_modules`、`data/` 的本机 sqlite） | `~/.qoder-cn/projects/-Volumes-etx-coding-StoryIDE/backups/2026-09-20-frontend-reset/frontend` | 直接 `mv` 回来（是移出、不是删除） |
| 未提交的 Task 3 WIP（5 个未跟踪文件 + 5 个改动） | 同目录 `uncommitted-worktree.tar.gz`（11 项） | `tar xzf` |
| 本机写作数据库 | 同目录 `frontend-data/.storyide`（`integrity_check=ok`，108 个项目目录） | 拷回 `frontend/data/.storyide` |
| SDD 过程台账（进度账、逐 Task 报告、评审报告、两份自研脚本） | 同目录 `superpowers-sdd.tar.gz`（105 项）；`.superpowers/sdd/` 原件仍在仓库根（gitignored） | 解包或原地取用 |

删除动作本身是 commit `1299b42`（208 个跟踪文件）。**这份归档没有丢任何字节**：
所有非跟踪内容都在仓库外那份目录里。

## 仍然值得复用的结论（都不依赖 frontend 是否存在）

- **故事域后端事实**（全部控制器实测）：没有 409，CAS 冲突是 **HTTP 400 + `detail` 含
  `revision conflict`**（`app.js:5860-5868`、`main.py:1088-1090`）；
  `GET /api/story/project` 在缺 `project_id` 时会**写库**（`main.py:1253` → `story_state.py:577-585`）；
  旧版一次进项目并发 **10 条** `/api/story/*` GET（无 `/api/story/state` 路由）；
  `POST /story/commits` 非幂等、restore 不要求 confirm。
- **词条不齐平**：以 `zh-CN` 为基准，`en-US` 缺 6 个键且**全是故事域的**（含 CAS 提示用的
  `story.chapter_revision_conflict`）；12 个 locale 各自缺约 960 键 → 任何 UI 层测试都必须钉
  「缺 key 的回退形态」而不是手抄译文。`t()` 是三档：当前 locale → `en-US` → 露 key。
- **locale/ICU 坑**：不带 locale 参数的 `localeCompare` 会让断言随运行环境翻面
  （Node 与浏览器 ICU 不同形；`unset LANG` ≠ `C.UTF-8` ≠ `zh_CN.UTF-8`）。
  测试数据**不得用中文串当排序键**——这条曾经红过一次，是真实回归而不是环境噪音。
- **行为覆盖面台账仍在原地**：`docs/implementation/behavior-inventory.md`
  （2,187 条 / 2,255 次出现 / 12 条未归属，按 `index.html` 物理行提取）、
  `behavior-contracts.md`（`BC-0001`–`BC-0122` 语义契约）、`behavior-coverage.md`（切片归属）。
  旧版 UI 已从工作树移除，这三份文本成为它**唯一的行为记录**。
- **oracle 机制的教训**：请求序列比对用的 `request-trace.mjs` 只记 `{method, path}`，
  **不记 body 也不记状态码** → 状态码级别的契约只能放在服务层单测里。
- **多 lane 并行的流程教训**：写在计划文档里的 prose 规则会腐烂，能机械化的必须配脚本
  （`slice-map --check` 锁区间、覆盖认领核对器锁「不重不漏」）；并行 lane 的测试条数**不能混引**，
  终态数字必须来自同一棵 HEAD 的干净克隆。

## 已知连带破坏（全部控制器实测，不是推测）

1. **整个应用起不来**：`backend/main.py:549` 把 `frontend/` 当静态目录，`main.py:576` 的
   `app.mount("/static", VersionedStaticFiles(directory=static_path))` 在**导入期**就抛
   `RuntimeError: Directory '…/frontend' does not exist`。实测 `.venv/bin/python -c "import backend.main"`
   → **exit 1**。不是「/ 返回 404」，是后端进程起不来。
2. **Python 测试整套失效**：`.venv/bin/python -m pytest -q` → **collection 阶段 12 个 ERROR、
   `Interrupted`、exit 2**，354 条一条没跑（同一个导入期异常所致，`tests/` 里凡 import
   `backend.main` 的文件全挂）。另有 `tests/test_021_branding.py`、`tests/test_032_branding.py`
   直接断言 `frontend/index.html` / `frontend/app.js` 的内容——即使上面两条修好，它们仍需处置。
3. `Dockerfile` 第 1 阶段是前端构建（`COPY frontend/…`、`npm ci --prefix frontend`、
   `npm run build`、`esbuild frontend/app.js`）→ `docker build` 现在必失败。
4. `AGENTS.md` 的「Verification commands」里 4 条 `npm --prefix frontend …` 命令已无对应物。
5. 已核对**没有**被牵连的：`locales/` 在仓库根（12 个 json，跟踪中，完好）；仓库根无 `.env`；
   `docker-compose.yml` 不单独引用 `frontend`（只在 Dockerfile 里）。
