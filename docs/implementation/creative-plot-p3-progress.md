# 剧情图与分支推演改造验收记录

2026-12-31 · [协作创作计划](../superpowers/plans/2026-12-31-blueprint-creative-collaboration-plan.md#plot) · [作者操作指南](../guide/chapter-plot.md)

## P0　先验证原有行为

- 服务测试先因缺少 `preview_alternatives` 等入口失败，HTTP 测试在只读预览端点返回 405。测试从真实隔离作品取得本地模板结果，禁止客户端提交任意图内容。
- 编辑器与投影测试先暴露手工分叉改变了选中路线、缺少场景对照入口、整份推演只保留一场。补充测试验证共同起点、汇合、键盘焦点和旧版只读摘要。
- 章节回写测试先暴露直接保存缺少两份场景清单。另有三项失败复现了模板文字重复、未知结果只查部分导入路线、章节草稿未核验对象版本的问题。
- 一次团队邀请预填测试先失败。补齐预填请求的作品、章节、会话和场景范围后，普通试写不再带入原图编辑请求或团队邀请。

## P3　作者可以停在任意一步

| 动作 | 会发生什么 | 如何核对 |
| --- | --- | --- |
| 从一场开始 | 默认下一场汇合，也能指定更远的汇合点或到章末。锁定和作者勾选的内容保留 | 只按同一场景的编号合并前后文。同名、独立路线不会伪造汇合。窄屏逐条切换 |
| 留作备选 | 保存在本轮推演记录，可以取消保留并从历史取回 | 图版、选用路线、确认记录、正文不动。查看、试写预填都不派发章节起草 |
| 编成路线 | 先看差异。确认后服务端从指定作品、章节和推演重新读取各条走向，按顺序导入完整场景 | 再次核验图版、选中路线、区间、依据、容量、操作号与预览摘要。任何一项不匹配时整笔停止 |
| 选用路线 | 只有显式选用才切换。已确认、正在起草、有待审修改的图导入到独立副本 | 原路线和保护场景保留。共享场景的文字默认不可改，可复制为本线专属场景或明确一起修改 |
| 带回章节构思 | 按指定路线分别预览追加、替换。确认后保存独立草稿 | 同一事务写入蓝图与剧情图回执。保留采用版、其他草稿和正文。未知结果只查回执、对象和版本 |

场景字段带回标题、类型、首位人物、动作、结果、情绪和潜台词。场景来源保留原编号、可用的钩子和故事线节点信息，其他人物和路线关系仍留在原图。新场景按叙述顺序排列，只有两个端点都共享的原线关系才沿用。界面提示核对汇合处人物的认知与处境。每图最多 8 条路线、64 场、160 条关系，章节草稿按合并后的总数检查 16 场上限。

只有梗概或不能核对旧依据的推演可以阅读。超限、范围已变、图版过期均不直接导入。连写队列中的图需先另存独立图，避免改变连写依赖。没有已采用构思且没有图时，首次明确成图会保留空白主线，待作者选用。

## 恢复与移除作品

`tests/test_story_plot_alternatives.py#test_kept_team_branch_survives_backup_copy_and_project_removal` 先复现恢复副本沿用原推演编号。第二次失败复现了保留标记的局部编号与作品记录编号相同时被一起改写。修复后使用临时目录生成真实 ZIP，恢复原作品，再把备份导入存在原作品的同一库并删除副本。

- 原作品恢复后仍能读取保留标记、团队走向来源、完整路线和场景映射。恢复不会自动执行原图的待起草请求。
- 项目副本重映射推演编号、章节和故事线节点引用。保留分支局部编号、钩子原文和图内路线编号。原版本依据按快照保留，副本的图需重新核对，原确认与会话授权不会迁移。
- 删除副本清除该作品推演和图记录，不影响原图确认和已保留走向。既有测试同时检查 Agent 数据库表的项目删除、协作控制表备份恢复、其他项目材料裁切和审查不会重发。

## 验证

| 检查 | 本次结果 |
| --- | --- |
| 后端剧情图、分支、助手编排与派发 | 新增备份测试前 281 项通过 |
| 增补恢复、副本和项目移除后复测 | 31 项通过，含新备份测试和全部 16 项分支导入及回写测试 |
| 前端剧情图与蓝图分支面板 | 14 个文件，130 项通过 |
| 独立浏览器 | 2 项通过，使用临时构建目录、随机端口和临时作品库 |
| 作者文档 | 11 项通过 |
| TypeScript、局部 ESLint 和 Ruff | 通过 |

Python 检查均加载 `vaultguard`，未触及受保护的作品库。测试没有使用真实模型。浏览器用本地模板，团队来源测试采用隔离的已有结果样本。浏览器覆盖 1440、1280、768、390 像素宽度、键盘切换及焦点恢复、保留和历史取回、导入前零改图、追加与替换、深色触屏从无图到建图及明确选线。以下仅列本阶段聚焦验证，全量回归由整体验收记录汇总。

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot*.py tests/test_plot_dispatch.py tests/test_agent_plot*.py tests/test_branch_sandbox*.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_story_plot_lifecycle.py tests/test_branch_sandbox_history.py \
  tests/test_story_plot.py::test_project_copy_remaps_references_without_rewriting_plot_prose_or_reusing_requests \
  tests/test_plot_audit.py::test_restored_audit_does_not_resend_or_transfer_to_another_project \
  tests/test_agent_p08_checkpoint.py::test_every_agent_table_is_covered_by_backup_and_project_deletion \
  tests/test_h50_control_store.py::test_the_project_backup_carries_the_control_tables \
  tests/test_backend_review_fixes.py::test_c4_scope_agent_snapshot_prunes_harness_control_tables \
  tests/test_backup_restore_gates.py::test_a_project_backup_carries_no_rows_from_another_project \
  tests/test_backup_restore_gates.py::test_deleting_one_project_removes_only_its_pending_approval \
  tests/test_story_plot_alternatives.py tests/test_project_backup_service.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_readme_docs.py
.venv/bin/python -m ruff check backend/story_plot_alternatives.py backend/story_plot_backup.py tests/test_story_plot_alternatives.py backend/http/routers/plot_graphs.py backend/story_plot.py backend/project_backup_service.py --output-format concise
npm --prefix frontend test -- src/features/plot src/features/blueprint/BranchSandboxPanel.test.tsx
npm --prefix frontend run typecheck
(cd frontend && ./node_modules/.bin/eslint src/features/plot browser-tests/plot-alternatives.spec.ts)
```

浏览器用例为 `frontend/browser-tests/plot-alternatives.spec.ts`。本轮在仓库构建目录之外运行 `vite build --outDir`，以 `STORYIDE_RESOURCE_ROOT` 指向临时资源目录，单进程 Playwright 只运行该文件。常规门禁在前端构建后可运行 `npm --prefix frontend run test:browser -- plot-alternatives.spec.ts`。

## 并行编辑期间的只读复查

另跑 `npm --prefix frontend test -- src/features/agent/Artifacts.test.tsx` 时，成果卡组件和用例正在外部编辑。前后观察到 8、4、1 项失败，最后一次 19 项通过，余下残稿续写后状态提示未保留。在该时点，残稿版本变化会重新挂载卡片，可能丢失本次操作的临时提示。本阶段未改动成果卡与其测试。该次读数仅用于定位，应以并行改动结束后的统一复跑为准。
