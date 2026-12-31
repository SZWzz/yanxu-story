# 连写与交付修复记录

## 连写终态和历史

完成判定由队列所绑定的工作图实时推导。最后一章在暂停时应用也会释放占用，新建队列才会在同一事务内归档旧队列。尚有待审稿时保留版本依赖，所有章节都已有稿后回到首个待确认章。已挂载的连写面板随正文应用刷新，可以按原图打开已完成的章，查看历史不会启动写作请求。

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot_batch.py -k 'finished_queue or full_queue'` 修复前 3 项失败。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot_batch.py tests/test_story_plot_continuity.py` 修复后 28 项通过，未触及真实作品。
- `npm --prefix frontend test -- src/features/plot/PlotBatchPanel.test.tsx` 修复前 2 项失败，修复后 4 项通过。

## 选章交付和报告回查

预检和生成共同核对选择范围。单章问题只影响所属章，章间问题核对两端，盲读报告核对其覆盖的全部章节。明确在选区外的发现、过期候选和未决运行列为提醒。涉及选中章、全书或无法判明范围的问题继续阻断。交付预检读取候选时只计算新鲜度，避免读取连带改变未知结果。切换交付范围会丢弃旧裁定，退出项目时清除选章和允许草稿设置。

交付面板在问题附近保留章节和原消息。点击「查看审稿报告」按当前项目回查对应报告并突出原发现，找不到对应项时明确提示。调用「请助手复盘全书」走全书只读任务入口，由工作区处理未发草稿与发送确认。该入口不直接创建交付文件。

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_delivery_scope.py` 修复前 11 项失败。加入既有交付与过期审稿用例后 17 项通过。
- `npm --prefix frontend test -- src/features/delivery/DeliveryPanel.test.tsx src/services/delivery.test.ts src/state/delivery.test.ts` 初次 5 项失败，随后补充并复现跨项目选择残留。修复后 58 项通过。提取共享审稿报告组件后，连同 `src/features/plot/PlotBatchPanel.test.tsx` 共 62 项通过。

## 卷纲与目录

在全书大纲有章标题时可以点「核对卷纲与目录」。面板按服务端的稿件顺序读取完整章节目录。读取不全、游标过期或重名均不会自动判为待建。作者可查看卷内各章、待建章、目录独有章，以及已匹配章节的相对顺序差异。准备建章只传入选定章与所属场景的连续原文，沿用已存在的建章确认步骤。

关联以当前唯一同名标题为准，比较时统一全半角和多余空白。改名后的章节可能分别列为待建和目录独有，作者应在确认前核对。此操作不自动建立持久关联、移动文件、批量建章或写入原稿。

- `npm --prefix frontend test -- src/features/blueprint/OutlineDirectoryCheck.test.tsx` 初次 3 项失败。修复目录读取取消时的上下文绑定后，连同同目录的 `BookOutlineView.test.tsx`、`BlueprintWorkspace.test.tsx`、`OutlineDraft.test.tsx`、`outlineText.test.ts` 共 65 项通过。

## 收尾自检

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot_batch.py tests/test_story_plot_continuity.py tests/test_delivery_scope.py tests/test_delivery_export_formats.py tests/test_narrative_director.py tests/test_review_backup.py tests/test_agent_tool_scope.py -k "plot_batch or plot_continuity or delivery"` 共 71 项通过、142 项未选中，真实作品保护检查通过。
- `.venv/bin/ruff check backend/story_plot_batch.py backend/story_narrative.py tests/test_delivery_scope.py tests/test_story_plot_batch.py`、本轮前端文件 ESLint 与 `git diff --check` 通过。
- `npm --prefix frontend run typecheck` 在交付与连写阶段通过，卷纲阶段复跑时正在并行编写的 `ChapterNext.test.tsx` 报 TS2352，模拟对象缺少 `AgentArtifactRow` 必填字段。交由所属任务处理。此处未运行整库、生产构建或浏览器验收。
