# 章末回顾与正典提案

## 后端回归

使用临时项目运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_settlement_resync_proposals.py -k 'staged_settlement_rechecks or http_settlement_propose'`。

最初 5 例失败。正文在磁盘上已改、缺失，作者另存了新版回顾，或旧回顾缺少来源指纹时，原待审提案仍会写入正典。验证接口也未提供对应章名和每条操作的对象名称。真实资料库访问检查通过。

保留历史提案原有标识和不可变回顾行。提案生成、校验和采用事务都核对回顾是否生效、章节修订和磁盘正文，校验后按已有可见范围补齐目标名。过期提案可驳回。运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_settlement_resync_proposals.py`，18 例通过，真实资料库访问检查通过。

## 从回顾到审阅

分别运行 `npm --prefix frontend test -- src/features/blueprint/ChapterSettlementPanel.test.tsx src/features/blueprint/ChapterContinuitySection.test.tsx` 和 `npm --prefix frontend test -- src/features/version/SettlementProposalReview.test.tsx`，最初各有 4 例按预期失败。两处回顾共用操作，显式带上展示的回顾 ID，版本面板按所选提案完整展示事实和故事线变化，支持转回本章、采用、驳回、核对未知回执。首次合跑 15 例通过。

补充先复现了同一回顾重复生成已采用事实、重叠提案重复落地、预览后冲突提示消失、服务端结果未知缺少只读核对入口。按回顾原始条目识别已采用的内容，过期提案不允许部分静默写入。冲突后由作者决定是否重新读取。前端在确认采用后广播本项目的故事变更，采用或驳回后刷新提案和章末盘点。

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_settlement_resync_proposals.py tests/test_story_chapter_settlements.py tests/test_story_engine_api.py tests/test_story_engine_apply.py tests/test_story_engine_recovery.py tests/test_story_engine_changes.py` 通过 71 例，真实资料库访问检查通过。
- `npm --prefix frontend test -- src/features/blueprint/ChapterSettlementPanel.test.tsx src/features/blueprint/ChapterContinuitySection.test.tsx src/features/version/SettlementProposalReview.test.tsx src/features/version/VersionWorkspace.test.tsx src/features/story/StoryMaterialWorkflowPanel.test.tsx src/features/blueprint/BlueprintEditor.test.tsx` 通过 76 例。

## 一般修稿与对话草稿

运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_chapter_workflow_applied_settlement.py`，最初 3 例失败，普通修稿写入后仍只看见旧回顾，普通智能体草稿正常写入或在写入后中断都缺少待回顾记录。

普通修稿、对话草稿和剧情图写入复用同一登记逻辑。登记只使用保存回执中的本项目真实章节、已提交的修订和完整正文指纹。预览不登记，重放不重复登记，不启动模型。普通非章节文件保留原写入和磁盘异常处理方式。

运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_chapter_workflow_applied_settlement.py tests/test_plot_applied_settlement.py tests/test_agent_artifacts_apply.py tests/test_draft_apply_race.py tests/test_narrative_director.py tests/test_plot_draft_candidate.py tests/test_plot_chapter_replacement.py tests/test_plot_dispatch.py`，147 例通过，真实资料库访问检查通过。本次改动涉及的后端文件通过 Ruff 检查，前端文件通过 ESLint 检查。`git diff --check` 对相关跟踪文件未报错。

## 批量采用

旧审计入口还可在同一事务里同时选择两份相交的提案。先运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_settlement_resync_proposals.py -k overlapping_settlement`，确认批量采用未按预期拒绝。增加事务内检查，重复条目在任何设定写入前返回冲突。运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_settlement_resync_proposals.py tests/test_story_chapter_settlements.py tests/test_story_engine_api.py tests/test_story_engine_apply.py tests/test_story_engine_recovery.py tests/test_story_engine_changes.py tests/test_review_api.py tests/test_review_backup.py`，86 例通过，真实资料库访问检查通过。
