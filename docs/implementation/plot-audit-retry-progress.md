# 剧情图超时与补审

2026-12-31。作者授权排查本地测试作品和实际模型链路。本文只记录时序、角色、状态和验证结果，不保存作品正文、原始回复、凭据或任务编号。

## 排查与两处复现

- 逻辑审查在两轮补充读取之后，第三次模型请求触及本机 300 秒执行期限。另一位审查员 235 秒完成。没有证据将第三次请求的等待单独归因到服务排队、网络或推理时间。见[执行与超时结算](plot-reviewer-progress.md)。
- 测试复现了超时没有分角色记录、旧接口无法指定要重试的报告，以及候选生成后同一版图从超时变成过期。新版会保留分工和可读建议，部分结果不包含可采纳的改稿。仅将输入摘要、角色进度和重试来源放入现有审查范围记录，旧记录仍可读。操作号重放不重复计量，跨会话、旧报告、结果未知和迟到更新都不能绕过检查。
- 补审固定原始父回合，先验证上下章、角色分工、场景和审查输入。旧版只有完成数时，核对归档子任务的项目、会话、父回合、身份、权限、材料摘要和完整发布结果，重新校验 JSON 后再复用。服务重启只重领排队中的任务。实际执行中断且结果未知时不会暗中重发。
- 现场进一步发现作者已在 15:21 采用候稿。当前正文与原请求不一致。从该章写入前一版修订恢复正文结尾后，两位审查员的历史输入摘要都匹配。原图来源、当前文件、直接前一版关系、蓝图和前后章仍须可验证。补审不用新正文，禁止重新读取当前章，不能改图或写正文。补审中断后从最近一次超时的有效角色继续，结果未知除外。
- 界面跟踪见[UI 同步记录](plot-audit-ui-progress.md)和[隔离库浏览器验证](plot-audit-browser-progress.md)。补审完成后保留可收起的回看入口，收起仅作用于同一报告。

## 验证

- 后端首批 6 项失败，修复后通过。再补已应用图的真实写入链路，首次夹具直接改回合状态造成领取冲突，改为正常提交对话，再复现已写入图错误过期与取消后补审入口失效。最终 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_plot_audit_retry.py` 7 项通过。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_{agent_plot*,plot*,story_plot*}.py tests/test_backend_bootstrap.py tests/test_frontend_api_paths.py --tb=short` 首轮并行修改后端时 readiness 检查返回 503，源码稳定后全部 487 项通过，真实库保护检查通过。
- 前端先复现审查进度与过期状态问题，最后补测完成后回看和收起，两个断言先失败，修复后 26 项通过。构建含类型检查，Vite 仍提示传统主题脚本及分块超过 500 kB。相关文件 ESLint、Ruff 和 `git diff --check` 通过。
- `npm --prefix frontend run build`、`npm --prefix frontend test -- --maxWorkers=3` 最终 289 个文件 3266 项通过。标准浏览器验收 `npm --prefix frontend run test:browser -- plot-audit-retry.spec.ts chapter-plot.spec.ts chapter-agent-handoff.spec.ts` 两轮均 8 项通过。
- 扩展运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_state.py tests/test_story_api.py tests/test_agent_session_metadata.py tests/test_agent_expert_dispatch.py tests/test_delivery_scope.py tests/test_review_backup.py tests/test_release_paths.py --tb=short`，169 项通过。另有 1 项发布检查 `test_dockerfile_only_copies_files_a_clean_checkout_has` 失败。当前开发工作区 Docker COPY 路径有 132 个未纳入 Git 索引的文件，涉及既有开发文件和这次新增文件。未修改发布判据或暂存工作区。

## 真实模型复测

- 通过原对话已应用图点「重试超时审查」。原记录通过归档找回 5 条人物与设定建议，仅新增一位逻辑审查员。刷新后页面恢复 1/2，未重发。首轮补读约 99 秒，第二轮模型仍未在剩余时间内交付。审查和子任务均明确超时，5 条建议可读。已补测完成的空报告也能在多次超时后复用。
- 根据这次复现，保留初审可集中补充取材的设置。超时后补审改为只核对绑定的图和现有证据，最多一次模型请求，只列关键问题，不给模型新的读取工具。未调整服务时限。旧版先有 5 个行为用例失败，最初移空授权范围还导致任务无法登记，现保留正常的授权检查，通过一次请求的收尾规则限制实际工具。界面先复现 2 项缺少范围说明，修复后 `npm --prefix frontend test -- src/features/plot/PlotAudit.test.tsx` 32 项通过。
- 最新版后端按相同守卫命令重新运行，通过 488 项，包括连续两次超时后保留空报告。真实库 16:00:35 再次通过界面补审，16:03:17 逻辑审查员交付。约 163 秒，计量 1 次，人物与设定没有重复提交。审查进度变为 2/2，逻辑意见 1 条、复用 5 条，共 6 条。只表示审查完成。一次过往任务的旧记录只写了取消，保留该记录，当前补审和新超时记录分别显示已完成、审查超时。
- 逐字节核对第二、三章与排查开始时一致。第三章图版、内容摘要、确认、候稿标识和已应用状态都未动。前端最后一次构建期间，工作区的协作任务组件同步调整，短暂出现 creativeReport 和 reportedChildIds 导入不匹配。保留并行改动，待接口齐备后重新构建通过。重新打开原会话，点击「已应用 · 补审完成」和「6 条建议」，验证 6 个意见区块、无采纳按钮，未再产生审查请求。
- 工作区协作组件更新后复跑 `npm --prefix frontend test -- --maxWorkers=3`，当前 289 个文件、3249 项全部通过。浏览器构建检查发现 useChildDock 等文件比产物新，重新执行 `npm --prefix frontend run build`，再跑上述三组浏览器用例，Playwright 报告 8 项全部通过（1.5 分钟）。测试结束后的外层 zsh 包装命令误用只读变量 status，已从各自的原始输出确认构建和用例结果。
