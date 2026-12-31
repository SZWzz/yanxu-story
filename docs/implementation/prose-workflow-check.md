# 2026-12-31 章节、审读与协作复核

## 本次检查

作者可能会在同一章先发起剧情图审查，再单独邀请审读专家，改稿后又回去追问。每一步都要说明核对对象、版本、已读来源和完成情况。

| 入口 | 核查结果 |
| --- | --- |
| [本章对话与文字点名](prose-routing-audit.md) | 保留按需与指定。可以同时点两位，拒绝某一位后仍能请另一位。已核实的章节标题与选段不会成为点名授权。 |
| [本轮协作菜单](prose-picker-audit.md) | 取消最后一位点名回到按需。失效邀请可以取消，关闭菜单后仍提示。切换文档、会话、工作流时不跨目标沿用。 |
| 按需派遣与追问 | 依据保存的作者指令过滤可选角色，执行时再次校验，防止模型调起明确排除的人。 |
| 选段与来源 | 同一任务追问沿用实际回放的选段。文件名、指令、被拦截的读取、空白正文均不能证明引文。右栏列出可核对的章名或原选段，另列未读到的正文。 |
| [指定协作的超时](creative-timeout-audit.md) | 排队超时、运行超时、主动取消、临近时限提交部分结果分别记录。按时提交的结论可用，过期回复不提交。 |

## 实际作品的只读检查

通过运行中的应用查询章节工作流、剧情图、带原会话的上下章核对，并比对磁盘正文摘要。第二、三章的第 2 版图和最新正文候选均已应用。第三章图审查完成 2/2，共 6 条建议，当前没有超时角色。第二章图没有本版自动审查记录。第二章原会话与上一章的对话核对仍对应当前稿，上章的图关联已过期。与第三章的对话核对对应旧稿。二、三章之间有相似句提醒。图审查、对话意见、正式承接核对和自动提示各有自己的来源及有效期。

本次没有发起付费生成、替作者确认建议或重写正文。复现和回归使用隔离库，不在记录里保存作品片段、会话编号或模型设置。

## 复现

- 先运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_prose_review_integrity.py`。第一批 3 项复现追问失去选段以及指令、文件名混入引文。第二批 3 项复现没有章名、空正文误列已核对以及受限内容误证实引文。
- `tests/test_agent_expert_dispatch.py` 新增 6 项，先复现未指定偏好和按需两种模式下，模型可能重新派遣已拒绝的角色。
- `npm --prefix frontend test -- src/features/agent/ChildRunInspector.test.tsx -t '来源区能'` 先复现选段来源展示内部编号。修复后与 `src/shell/DocumentDock.test.tsx` 一起运行，69 项通过。

## 验收

后端使用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` 并分别加下列文件。第一次合跑期间修改了后端代码，启动检查返回 503。代码稳定后分组复跑，保持就绪判定不变。

- `tests/test_agent_plot*.py tests/test_plot*.py tests/test_story_plot*.py tests/test_story_chapter_workflow*.py tests/test_chapter_workflow*.py tests/test_agent_author_workflow*.py tests/test_chapter_plot_host.py tests/test_chapter_summary_workflow.py tests/test_http_story_workflows_router.py tests/test_story_workflow_sources.py`，576 项通过。
- `tests/test_backend_bootstrap.py tests/test_creative_team*.py tests/test_agent_expert_dispatch.py tests/test_agent_creative_team.py tests/agent_runtime/test_prose_review_integrity.py tests/agent_runtime/test_expert_profiles.py tests/test_readme_docs.py`，202 项通过。
- `tests/test_expert_skill_*.py tests/test_agent_skills.py tests/test_skill_readiness_agent_service.py tests/test_story_skill_consolidation.py tests/test_agent_settings_v2.py tests/test_agent_session_metadata.py tests/test_frontend_api_paths.py tests/test_story_state.py tests/test_story_api.py`，240 项通过。
- `tests/agent_runtime/test_child*.py tests/agent_runtime/test_read_first_batch_readiness.py`，310 项通过。四组共 1,328 项，真实库访问守卫均无告警。

前端运行 `npm --prefix frontend test -- --maxWorkers=3`。首轮开始页有 3 项失败，单独复查通过，完整复跑通过 291 个文件、3,307 项。`npm --prefix frontend run build` 包含类型检查，构建通过，保留既有的 theme-boot.js 非模块警告。

运行 `npm --prefix frontend run test:browser -- creative-team.spec.ts automatic-experts.spec.ts expert-skills.spec.ts child-conversation.spec.ts chapter-agent-handoff.spec.ts chapter-plot.spec.ts plot-audit-retry.spec.ts artifacts.spec.ts`。首次测试端口 4173 在使用中，释放后重跑。16 项通过，另 1 项定位「失败」时同时匹配侧栏「失败了」和结果卡。两个用到同一定位方式的用例现在都在本轮结果卡中核实完整状态文字。浏览器实测包含第二章继续第三章、草稿仅写入一次、指定两位专家、子任务续问、超时仅补审一位角色、刷新恢复和保留待审稿。

修正定位后 `npm --prefix frontend run test:browser -- agent-workspace.spec.ts artifacts.spec.ts` 全部 10 项通过。两组浏览器去重后覆盖 24 项。改动文件的 Ruff、ESLint 以及 `git diff --check` 均通过。

本地服务在确认无活动回合、尝试、子任务、故事任务和剧情图审查后重新加载，`/health/ready` 返回 200，源代码未过期。前后两次只读查询返回的章节摘要、最新应用状态、剧情图版本和审查统计一致。
