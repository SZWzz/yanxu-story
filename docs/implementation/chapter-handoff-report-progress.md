# 第二章交接第三章 · 报告与待办

- 会话恢复时，事件游标可以越过离线期间的工具结果。已让历史分页、增量切回、强制快照按实际收到的事件序号更新对应章节面板。实时完成帧前有缺帧也会刷新，随后补拉同一事件不会重复处理。只要求面板重读服务器记录。
- 验证 `npm --prefix frontend test -- src/features/agent/useAgentStream.test.tsx src/state/agent.test.ts`。新增 2 个回归用例修复前均失败，修复后 79 项通过。
- 章末回顾只在当前有效且未过期时关联该项目、该章节、该回顾的设定提案。读取接口返回提案编号、状态、尚未采用的项数，部分采用仍可继续整理。旧回顾、其他项目均不带入。
- 验证 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_settlement_resync_proposals.py tests/test_story_chapter_settlements.py tests/test_http_chapters_router.py --tb=short`。先确认两个 HTTP 用例原先失败，修复后 32 项通过，未触及真实库。
- 设定提案可在章末回顾里直接审阅、采用或驳回。实际变更逐项展示，后端仍在作者确认时复核来源。对话暂存、采用、驳回会同步待审列表与回顾，采用后还会刷新依赖设定的报告。
- 复现第二章改稿后第三章两章盲读仍显示有效、待办回落到旧版提醒的问题。已按实际读者可见的章节窗口复核，衔接检查同时复核两章。读不到旧跨章报告的依据时提示重读。报告与提醒一并提交，模型运行中改稿或提醒写入异常都不会覆盖已有报告。待办先选每章各类最新报告，再检查是否有效，避免其他审稿记录挤掉本章结果。盲读界面恢复该次章数，保留作者未运行的调整。
- 验证 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_blind_reader.py tests/test_story_seam_review.py tests/test_drafting_cadence_and_digest.py tests/test_review_api.py tests/test_review_backup.py tests/test_settlement_resync_proposals.py tests/test_story_chapter_settlements.py tests/test_http_chapters_router.py tests/test_plot_successor_review.py --tb=short` 通过 104 项。使用临时库和测试模型响应，真实库保护检查通过。
- 验证 `npm --prefix frontend test -- src/features/blueprint src/features/version src/features/agent/useAgentStream.test.tsx src/state/agent.test.ts` 通过 36 个文件、426 项。`npm --prefix frontend run typecheck`、相关文件 ESLint 和 `git diff --check` 通过。
- 剧情图预填请求追加「准备按蓝图整章重写」又提到相邻章节开头、结尾时，原先会被当作局部片段请求，回退到续写。已优先识别独立、明确的整章重写要求，排除否定、提问、引用与讨论。只修改新建剧情图的模式预选，仍需作者确认后才能起草。已生成的剧情图不自动变更。
- 验证使用虚构章节《第三章 风筝来信》。两批新增用例修复前各有 7 项、3 项失败。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_chapter_plot_host.py tests/test_agent_blueprint_intent.py tests/test_plot_dispatch.py tests/test_agent_plot_tools.py --tb=short` 修复后 192 项通过，未触及真实库。
- 交付回归修复。跨章报告缺少原始正文依据或正文已变时，预检曾把已核实的章节范围扩大到全书。现保留衔接、盲读报告的实际范围，两章内的错误继续拦截，选第三章时列作范围外提醒，范围无法核对时仍拦截。未调整原断言。
- 重现 2 项既有失败和新增的上一章改稿失败后，`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_delivery_scope.py --tb=short` 通过 12 项，真实库保护检查通过。
- 扩展交付回归 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_delivery*.py --tb=short` 通过 56 项。
