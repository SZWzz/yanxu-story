# 2026-10-19：思考、回答与工具按发生顺序分段展示

作者要求每轮思考独立展示，回答后继续出现下一轮思考，其他工具调用同样按发生顺序显示；整个任务的运行状态仍在最上方。本轮只修改前端投影与展示，没有修改模型循环、审批流程、后端事件或故事数据。

## 实现

- `frontend/src/domain/turnTranscript.ts#projectTurnTranscript` 按持久 sequence 投影思考、回答和工具块，仅合并相邻的同类输出。新模型请求、重试、审批续跑保留边界；传输分块不变成新卡片。
- `frontend/src/features/agent/Timeline.tsx#TurnRow` 在用户消息下保留唯一运行状态，依次渲染各块。每段思考独立折叠，当前段自动展开，手动展开旧段不影响其他段。沿用既有 Markdown 清洗、工具详情和回答操作。
- 工具按 call ID 更新原位置；迟到结果与跨 attempt 的批准后回执不会再在下一段思考下重复出现。读取、搜索、写入、委派沿用同一展示路径。
- 最终聚合回答与已显示的中间回答对齐，避免末尾再重复整段；完成、失败及只剩事件尾段的恢复场景保留行里保存的回答。失败任务保持失败状态，部分回答不标为成功。
- `frontend/src/features/agent/Timeline.tsx#thinkingText` 保留后端批量持久化的大于 512 字符思考 delta，继续保留单段 80,000 字符防御上限（服务端另按 run 限制思考总量）。以前按单个 delta 截为 512 会丢字。

## 验证与边界

按 RED → GREEN：初始 UI 测试确认旧实现只有一个思考块；后续反例分别确认跨 attempt 工具结果漂移、大批思考 delta 截断，以及失败任务事件尾段恢复漏掉已保存的前文。新增投影 7 项、组件 2 项测试覆盖上述行为。

浏览器使用临时 vault 和公开 Timeline / SSE 事件样本，验证 745×836、1280×900 下的思考→回答→工具→思考→回答顺序、独立展开、唯一顶部状态、最终文本不重复、刷新恢复与无横向溢出。未调用真实 Provider，不作为模型端到端质量证明。测试过程中修正了样本的 recovery.timeline 嵌套结构并等待展开动画完成，最终截图人工检查可见正文与思考。

最终验证：

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend test` | 1652 passed / 21 failed（1673 项）；失败与已有 UI 基线逐名比较，新增 0、消失 0。新增 9 项均通过；不能宣称全绿。 |
| `npm --prefix frontend run build` | typecheck 与 Vite 构建通过；产物 map 检查 347 文件、源码摘要 364 文件。 |
| `npm --prefix frontend run test:browser -- turn-transcript.spec.ts` | 最终 2 passed，覆盖两种视口。 |
| `git diff --check` | 通过。 |
| `.venv/bin/python scripts/docs_anchor_check.py docs/implementation/reviews/2026-10-19-turn-transcript-segments.md` | 符号锚点 3/3 通过。 |

本机原始日志为 `/tmp/yanxu-transcript-all-tests-final.log`、`/tmp/yanxu-transcript-build-final.log`、`/tmp/yanxu-transcript-browser-final.log`。基线失败名单取自 `/tmp/yanxu-ui-stash-baseline-unit.log`；本轮修改前的相关套件另有 95 passed / 6 failed 记录，6 项 Timeline 失败同样未新增。RED 记录在 `/tmp/yanxu-transcript-ui-red.log`、`/tmp/yanxu-transcript-approval-red.log`、`/tmp/yanxu-transcript-batch-red.log`、`/tmp/yanxu-transcript-partial-red.log`。浏览器截图由该 spec 输出至 `frontend/test-results/`；页面中的重连提示来自样本 SSE 主动闭流，未将其归因为生产连接问题。

只读请求当前 8765 首页返回 HTTP 200，HTML 的入口脚本与新构建一致（`index-B-K5KEDc.js`），标题为 Yanxu。此次纯前端变更不执行 Python 全量、真实 Provider 或原任务重放。

本次使用 impeccable，仓库相对路径的 context.mjs 缺失（MODULE_NOT_FOUND），改用已安装技能目录的同名脚本成功读取 PRODUCT.md；没有因此改变产品规则或跳过验证。原有工作区改动保留；修改前 Timeline 两文件存于 `.git/codex-backups/turn-segments-20261019/`。未提交或推送，未重试作者原任务，前端构建后刷新页面即可载入，无需重启后端。
