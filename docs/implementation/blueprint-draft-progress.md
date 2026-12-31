# 蓝图与大纲共用作者草稿

2026 年 12 月 31 日，当前工作树。

## 回到原句

- 以项目和全书或章节范围查询手工草稿，最新一份直接显示摘录，按保存时间可切换更早的稿件。只读取所选稿件的全文。作者点「继续写」才把草稿带进编辑区。保留旧的手工副本和剧情图同步副本，不把 AI 提案、已采用稿或已拒绝稿当作当前手稿。
- 全书大纲使用全书蓝图的同一份工作草稿，只能保存，采用前回到全书蓝图核对。取消本轮改动回到这份草稿上次保存的内容。普通蓝图编辑时隐藏阅读操作，草稿可用后再显示「采用此版本」。取消六项计数和冲突的「尚未开始」提示。
- 读入前核对范围、草稿版本和内容指纹。手稿所依据的采用版或全书版本已改变时，先对照再另存。未保存输入、处理中操作和结果未知时都不会让另一份草稿覆盖工作区。已采用稿解绑，后续编辑另建草稿。

## 验证

- 红灯。运行 `npm --prefix frontend test -- src/features/blueprint/BlueprintDraftShelf.test.tsx`，7 项失败、1 项通过。旧编辑器没有手稿摘录、继续写、切稿和大纲视图。运行 `npm --prefix frontend test -- src/features/blueprint/editorDrafts.test.ts`，2 项失败、11 项通过。恢复稿缺少依据版本，采用后仍绑定已结算的稿件。
- 绿灯。运行 `npm --prefix frontend test -- src/features/blueprint/BlueprintDraftShelf.test.tsx src/features/blueprint/BlueprintEditor.test.tsx src/features/blueprint/editorDrafts.test.ts`，3 个文件 32 项通过。上述源文件与测试、两个浏览器用例文件定向 ESLint 通过。
- 浏览器用例补充只保存首句、刷新、核对原句、主动打开、显式采用的完整流程。集成构建与隔离浏览器由主任务统一验收。

## 继续编辑与再保存

- 补测剧情图同步副本中的场景原句、采用回执迟到时的项目边界以及离开旧稿后重新从当前版本起稿。还原了二次保存请求走错方法的问题。已有草稿使用 `PATCH /drafts/{id}`，只传内容、操作号和预期修订号。新建仍使用 `POST /drafts`。浏览器用例在采用前先改写原句，等待实际 PATCH 返回成功。
- 红灯与绿灯。增加上述行为断言并以 `src/features/blueprint/services.test.ts` 复现预期 PATCH 而实际收到 POST。修复后运行 `npm --prefix frontend test -- src/features/blueprint/BlueprintDraftShelf.test.tsx src/features/blueprint/BlueprintEditor.test.tsx src/features/blueprint/editorDrafts.test.ts src/features/blueprint/services.test.ts`，4 个文件 45 项通过。

## 切页、输入法与结果核对

- 切项目、切视图、隐藏或离开页面时即时写入最近一次可见输入，平时保留 600 毫秒防抖。撤回到原文时清除恢复稿。同一项目、同一范围内的写入和清理顺序执行，避免迟到的本机写入把已保存的稿件恢复出来。继续输入会清除上一版的保存提示。
- 未完成输入法组合、暂未落盘或操作结果待核对时触发浏览器离开提醒。输入法还未发给浏览器的候选字无法写入恢复稿，是否显示提醒由浏览器决定。关闭时的异步写入不能保证在强制终止后完成。
- 保存或采用的结果未知时，保留原操作号并在刷新后继续冻结。作者点「核对操作结果」只读取原项目、原操作的结果。回执不全或范围不符时不解除冻结，不重发操作。补测大纲保存后回全书查看原句和其他内容，再由作者选择采用。
- 红灯与绿灯。运行 `npm --prefix frontend test -- src/features/blueprint/BlueprintDraftShelf.test.tsx src/features/blueprint/editorDrafts.test.ts`，6 项失败、23 项通过。修复后复跑上节 4 个文件，50 项通过。继续增加保存及采用结果未知时的刷新测试，先观察到 2 项失败、16 项通过，再复跑 4 个文件，53 项通过。定向 `tsc --noEmit --strict`、ESLint 和 `git diff --check` 通过。
- 慢速本机存储完成读取之前，暂缓开放编辑，保护已写的全书内容。另一窗口保存了同一手稿的新修订时，保留当前文字并提供新版摘录和「继续写」。两条补测先失败，修复后运行 `npm --prefix frontend test -- src/features/blueprint/BlueprintDraftShelf.test.tsx src/features/blueprint/editorDrafts.test.ts src/features/blueprint/BlueprintEditor.test.tsx src/features/blueprint/services.test.ts src/features/blueprint/BlueprintWorkspace.test.tsx`，5 个文件 83 项通过，定向 TypeScript、ESLint 和 `git diff --check` 通过。

## 版本管理与助手提案

- 切换项目或提案时，旧的差异和操作立即失效。项目、作用域、提案编号、修订和内容指纹一致时才可核对。采用请求带作者看到的蓝图基线，结果与本次操作不符时先重新读取。已过期的提案可以复制，无法直接采用。
- 复制时由编辑器等待读完本机稿和当前版本。读取失败、未保存文字或待核对操作都会阻止复制并说明原因。原提案保留。过期提案或切换期间版本变动时，先「比较当前版本」，再由作者「基于当前版本另存副本」。这一要求在刷新后仍保留。
- 红灯。版本管理、蓝图草稿与蓝图工作区三组定向测试合计 10 项失败、81 项通过。另用错提案回执、过期提案复制各复现一次失败。绿灯。运行 `npm --prefix frontend test -- src/features/version/VersionWorkspace.test.tsx src/features/blueprint/BlueprintDraftShelf.test.tsx src/features/blueprint/BlueprintWorkspace.test.tsx src/features/blueprint/BlueprintEditor.test.tsx src/features/blueprint/state.test.ts`，5 个文件 113 项通过。定向 TypeScript、ESLint 和 `git diff --check` 通过。
- 在 `frontend/browser-tests/blueprint-workflow.spec.ts` 添加「AI 全书大纲」独立用例。通过隔离后端与本地测试模型核对发送前零调用、发送后暂存提案、仅调整整体结构、保留本机原句及正文。该用例通过定向类型与静态检查，浏览器执行结果由集成验收记录。
