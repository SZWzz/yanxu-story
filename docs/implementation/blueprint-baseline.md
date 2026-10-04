# 蓝图工作区实施基线（B00）

采集时间：2026-10-04（本轮执行会话开始）。依据 [蓝图与创作能力融合实施方案](../superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md) 的 B00。本文只记录**当次实测**的环境、基线和工作树状态；不复制 DEV-035 的历史 99/19 数字，也不把环境差异当成产品行为结论。

## 1. 工作树与 HEAD

```
git rev-parse HEAD
e7ac8e8af095996ab29eb21b399c137ab83be4db

git status --short
 M AGENTS.md
 M PRODUCT.md
 M RTK.md
 M docs/DEVELOPMENT.md
 M docs/superpowers/plans/2026-10-04-ai-novel-writer-integration-luna-plan.md
 M docs/superpowers/plans/2026-10-04-frontend-workflow-entry-luna-plan.md
 M docs/superpowers/plans/README.md
?? docs/superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md
?? docs/superpowers/specs/2026-10-04-blueprint-workspace-design.md
```

- HEAD 与方案自称的编制基线 `e7ac8e8` 一致。
- 作者未提交修改**全部保留**，未做任何 Git 暂存/提交/推送/回滚。除方案提到的 `AGENTS.md`/`RTK.md` 外，实际还有 `PRODUCT.md`、`docs/DEVELOPMENT.md`、`README.md` 索引和两份旧计划；已按 Global Constraints 逐条登记。
- 旧融合 I01–I06 与旧前端 F01–F09 的计划文件仍在工作树，但**均未实施**：下方基线套件与 `backend/`、`frontend/src/` 中不存在 `story_blueprint_*`、`agent_tool_blueprints`、`story_chapter_workflow`、`story_workflow_sources`、`features/blueprint/`、`state/candidateReviewDrafts.ts`、`state/chapterReadVersions.ts`、`state/workspaceLocation.ts`、`http/routers/blueprints.py`。本方案的新文件不是既有 API。
- 本方案与设计合同为本次编制新增（`??`），其余 `M` 为作者既有 WIP。

## 2. 执行环境（与 AGENTS/RTK 的偏差）

| 项目 | AGENTS/RTK 约定 | 当次实际 | 影响 |
| --- | --- | --- | --- |
| Python 解释器 | 仓库 `.venv/bin/python`（3.12） | 仓库**无 `.venv`**；本次在 `$TMPDIR` 建 conda 环境 `py312` = CPython **3.12.14** | 无行为偏差；仅路径不同，所有命令以此解释器执行 |
| 第三方版本 | `requirements.txt` 锁定 | 按 `requirements.txt` 安装：pydantic 2.12.5、cryptography 41.0.7、bcrypt 4.1.2、markdown 3.5.1、uvicorn 0.24.0、itsdangerous 2.1.2、python-multipart 0.0.6；`fastapi>=0.115`→0.142.2、`starlette>=0.46`→1.7.0、pytest 9.1.1 | 与锁定值基本一致；fastapi/starlette 取的是区间上限 |
| Node/前端依赖 | `npm --prefix frontend ci` | 仓库卷对 shell **只读**，无法在仓库内写 `node_modules`；改为把 `frontend/` 复制到 `$TMPDIR/bw/frontend` 后 `npm ci`（vitest 3.2.7、node v24.15.0） | 前端测试在工作副本中运行，源码由仓库同步，测试语义不变 |
| 写权限 | — | shell 只能写 `$TMPDIR`（`/tmp/agents`）；仓库编辑经编辑工具写入 | 因此 pycache/缓存/临时库均落在 `$TMPDIR`，不改仓库 |

命令前缀（后文所有后端命令的实际形态）：

```bash
cd /Volumes/shenzy/vibe_coding/StoryIDE
PYTHONDONTWRITEBYTECODE=1 TMPDIR=/tmp/agents HOME=/tmp/agents \
  /tmp/agents/py312/bin/python -m pytest -q -p no:cacheprovider <tests...>
```

前端命令（工作副本，运行前从仓库同步 `src/` 与配置）：

```bash
rsync -a --delete --exclude node_modules /Volumes/shenzy/vibe_coding/StoryIDE/frontend/ /tmp/agents/bw/frontend/
cd /tmp/agents/bw/frontend && HOME=/tmp/agents npm_config_cache=/tmp/agents/npmcache TMPDIR=/tmp/agents npx vitest run <files...>
```

### 2.1 环境发现（不属本方案范围，但影响 RED/GREEN 判读）

系统里只有 Python **3.14.7**（homebrew）时，`backend/agent_store.py`、`agent_tool_schemas.py`、`provider_contracts.py`、`story_state.py` 中已提交的 `@classmethod` 叠加写法在 3.14 上抛
`TypeError: 'classmethod' object is not callable`（叠加 `@staticmethod` 不受影响）。同一套件在 3.12 上全绿。
**这是解释器版本差异，不是蓝图缺陷，也不在本方案职责内修改**；后续一律用 3.12 采集证据。

## 3. 聚焦基线结果

### 3.1 Python（CPython 3.12.14）

```
$ ... /tmp/agents/py312/bin/python -m pytest -q -p no:cacheprovider \
    tests/test_narrative_director.py tests/test_draft_apply_race.py tests/test_chapter_sequence.py
....................................................................  [100%]
68 passed in 5.83s
exit 0
```

- 与方案 B00 指定的三份套件一致，无失败、无 skip。
- 对照：3.14.7 下同一命令为 `4 failed, 64 passed`，失败名 `test_card_set_is_deterministic_and_project_scoped`、`test_staged_candidate_working_copy_uses_content_and_chapter_cas`、`test_latest_review_report_is_project_scoped_compact_and_freshness_bound`、`test_draft_apply_serializes_story_context_writers_with_chapter_write`，原因均为 §2.1 的 classmethod 差异。

### 3.2 前端（vitest 3.2.7）

```
$ npx vitest run src/features/agent/DraftCandidateReview.test.tsx \
    src/features/agent/ChapterTaskPanel.test.tsx \
    src/shell/useAutosave.test.tsx src/shell/ProjectShell.test.tsx
 Test Files  4 passed (4)
      Tests  54 passed (54)
exit 0

$ npx tsc --noEmit -p tsconfig.json
exit 0
```

- 与方案 B00 指定的四份测试文件和 typecheck 一致，无失败。
- **未运行**：项目级 browser gate、全量 pytest/vitest、`scripts/p10_install_start_proof.py`、真实 Provider canary。这些分别属于 B14 或明确未授权范围。

## 4. 给后续任务的基线结论

1. 起点是**干净的聚焦门**：B01–B14 每个任务第一轮的 RED 必须是目标行为缺失导致的失败，不能拿 §2.1 的解释器差异或缺失依赖充当 RED。
2. B00 不修改生产行为；本节只登记现状。
3. 现存 WIP（7 个 M + 2 个 ??）在实施期间保留；本方案的文档改动是其中一部分，不与其他 WIP 混合提交。
