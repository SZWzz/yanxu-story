# 蓝图手稿与原位建议核对

## P0 / P1 手稿

新增 CreativeReview 与 editorDrafts 用例。首轮 9 个行为测试在旧版本失败，追加的“恢复原手稿修订号”和“大纲超限保留全文”也已验证旧实现失败。大纲和全书设定共享同一份编辑内容，章节可直接写。返回阅读不清稿，放弃修改显示范围并二次确认。本机写入完成后显示状态，失败可重试和复制。手动采用先核对完整差异，正文保持不变。基础变化须重新比较，草稿修订冲突可另存。

- `npm --prefix frontend test -- src/features/blueprint/CreativeReview.test.tsx src/features/blueprint/editorDrafts.test.ts -t 'P0/P1|restores the last edited|overlong'` 首轮 7 项通过。

## P2 提案查询

范围和提案编号在查找和截断前筛选，只返回所选作品符合条件的待审建议。保留原全局查询。已验证新增后端两个测试与前端一个测试先失败、修复后通过。

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_blueprint_pending_proposals.py tests/test_story_blueprint_api.py -k 'scoped_review or pending_proposals_http'` 2 项通过，真实作品库防护无触发。
- `npm --prefix frontend test -- src/features/blueprint/services.test.ts` 11 项通过。

## P2 原处审阅

新增测试先验证旧行为无法精确打开建议、保留前一条差异的风险、驳回与收起未分离、版本页能绕过未保存稿，以及写入回执校验不足。现已复用同一份建议、比较器和决策逻辑。大纲、场景、设定和扩展字段显示可读的完整变化。采用和驳回前记录作用域、对象版本和操作号，回执不匹配时只可核对。通过原处「继续改」创建独立手稿，遇到旧版或用户未保存内容可另存项目草稿。明确驳回需要确认。

- `npm --prefix frontend test -- src/features/blueprint/CreativeReview.test.tsx src/features/version/VersionWorkspace.test.tsx src/features/blueprint/BlueprintEditor.test.tsx src/features/blueprint/BlueprintDraftShelf.test.tsx src/features/blueprint/editorDrafts.test.ts src/features/blueprint/services.test.ts` 6 文件 114 项通过。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_blueprint_pending_proposals.py tests/test_story_blueprint_api.py` 16 项通过，真实作品库防护无触发。pytest-asyncio 提醒尚未设置默认 fixture 事件循环范围。
- 仅对上述测试及对应前端源码运行 `tsc --noEmit --strict --noUnusedLocals --noUnusedParameters --target ES2022 --module ESNext --moduleResolution bundler --skipLibCheck --jsx react-jsx --types vite/client,node` 和 ESLint，通过。
- 已调整浏览器恢复与交付历史验收的编辑、折叠、核对、阅读入口，浏览器套件由主任务统一执行。

## P5 剧场、群聊和文稿

先补测试重现缺失的剧场带回、群聊建议定位、切作品后的旧回包、文稿起草与审稿入口。四项均已验证先失败。演绎只能勾选公开发言，带回原话、发言者及剧场来源，进入章节「换个走向」作为假设。剧场的节拍提案和主执笔预填保留。群聊按提案编号查询所属章节，不从名称推断。文稿定位章节后，可以打开原有起草、回顾和审稿步骤。

- `npm --prefix frontend test -- src/features/simulation/SimulationStageWorkspace.test.tsx src/features/simulation/GroupChatView.test.tsx src/shell/DocumentDock.test.tsx` 三文件 66 项通过。
- 对上述文件、界面组件、AgentWorkspace、ProjectShell、DockedSectionPanel 及迁移的两份浏览器用例做局部严格 TypeScript、ESLint 检查通过。
- 独立临时目录复制 backend 并使用仓库 venv，运行 `node_modules/.bin/vite build --outDir <临时根>/frontend/dist`。Playwright 启动独立测试库，使用内部接口录入虚构的剧场片段、群聊提案和正文，无模型调用。未覆盖工作区的 frontend/dist。
- `blueprint-delivery-polish.spec.ts` 与 `blueprint-recovery.spec.ts` 在临时目录共 11 项，首次 9 项通过，另 2 项仍找旧「走向说明」。调整为可见名称「这一章会发生什么」后复跑 2 项通过。
- 首轮实测剧场在 1440 和 390 均可带回选段。初次文稿桌面检查碰到重名的目录按钮，改用章节目录区域。群聊窄屏先打开折叠的任务侧栏，按真实入口定位。

## P2 补充历史恢复

原历史按钮会直接调用恢复接口并采用旧版。在版本页增加先失败的测试，覆盖预览切换、取消、复制及禁止直接恢复。改为从当前已核对的历史内容另起本机草稿，复用本机恢复核对、基础版本检查和完整手稿比较，再由作者决定采用。兼容恢复 API 保留。上列 6 个前端测试文件共 114 项复跑通过。历史组件、编辑器及新增的浏览器文件局部严格 TypeScript 和 ESLint 通过。

最新临时构建下，`playwright test creative-collaboration-handoff.spec.ts` 7/7 通过（17.6 秒）。1440 与 390 宽度均覆盖剧场勾选、文稿动作和群聊建议。历史恢复从两次已采用的全书版本中选中旧版，复制、核对、返回修改后，版本编号、版本列表均未变化。窄屏截图复核可见“来自剧场的假设”、场次、人名与所选原句，未选中的内容没有带入。该组检查在阅读、预填或核对期间断言无相关写请求。

补充两项先红后绿的本机安全测试。读取本机副本失败会保留未读记录并提供重读入口。环境仅有内存恢复时显示「仅当前窗口保留」，避免暗示刷新后可找回。全量任务并行经过本次红灯，最终同组六文件 116/116 连续两次通过，局部严格 TypeScript 和 ESLint 通过。浏览器恢复测试改为等待「本机已记下」，独立构建复跑 `blueprint-recovery.spec.ts` 9/9 通过（26.3 秒）。
