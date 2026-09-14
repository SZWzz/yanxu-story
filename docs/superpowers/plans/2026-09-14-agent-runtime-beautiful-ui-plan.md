# StoryIDE Agent Runtime + Beautiful UI 融合实施计划

日期：2026-09-14  
状态：已实施（目标模式，2026-09-14）  
对应规格：`docs/superpowers/specs/2026-09-13-pydantic-ai-agent-runtime-spec.md`  
对应基础计划：`docs/superpowers/plans/2026-09-13-pydantic-ai-agent-runtime-plan.md`  
参考仓库：`/Volumes/etx/coding/beautiful-ui`，固定参考版本 `ff0f74d`

## 1. 计划结论

以原 PydanticAI Runtime 计划作为后端主线，把 `beautiful-ui` 作为 Agent 交互和视觉语言参考，先补齐此前评审发现的 3 个 P1，再实施 UI 融合。

本计划不把 Beautiful UI 迁移成第二套前端运行时。StoryIDE 继续使用当前的静态 HTML + Alpine 风格状态模型 + `frontend/app.js`，后端继续使用 StoryIDE Runtime API、持久化事件和作者审批边界。

实施顺序：

1. Runtime 终态和事件语义正确性；
2. Agent UI 状态模型与恢复行为；
3. Design tokens 和 Agent surface 视觉重构；
4. thinking/tool/approval/context/composer 交互融合；
5. 浏览器回归、响应式、可访问性和 canary；
6. 保持 legacy 默认，完成验收后再评估切换。

本轮实施已完成 Phase 1–5 的核心交付：Runtime lease/终态事务、显式安全事件语义、Agent 状态投影与 source 清理、Beautiful UI 视觉适配、无障碍/响应式门禁，以及独立 PydanticAI browser fixture。真实 provider canary 仍按发布边界保留为后续动作；默认 runtime 没有切换。

## 2. 参考范围与明确不复制的内容

### 2.1 采用的 Beautiful UI 模式

| 参考组件 | StoryIDE 采用方式 | 目标事件或区域 |
| --- | --- | --- |
| `ThinkingState.tsx` | 折叠/展开的阶段时间线，active shimmer，完成后保留可回看状态 | `run_queued`、`run_started`、`context_ready`、`model_started`、安全 `model_progress` |
| `ToolChips.tsx` | 紧凑的工具请求/执行/结果行，优先显示名称、状态和 bounded summary | `tool_requested`、`tool_started`、`tool_finished` |
| `ApprovalCard.tsx` | 内联预览、影响范围、风险和作者决策区 | `approval_required`、`approval_resolved` |
| `ContextCards.tsx` | 可收起的来源/上下文摘要，显示来源数量和 fingerprint，而非原始内容 | `context_ready`、当前故事上下文 |
| `PromptBar.tsx` / `ChatComposer.tsx` | 底部固定 composer 的层级、model picker、附件入口和发送状态 | `#agent-input`、model/reasoning controls |
| `TaskRows.tsx` | 只借鉴紧凑任务行的间距和状态 marker，不引入独立任务系统 | retry/cancel/unknown action |
| `AgentScreen.tsx` | 暂不迁移；浏览器画面不是本阶段 StoryIDE Agent Runtime 的目标 | 后续 browser-agent 能力另立计划 |

### 2.2 明确不复制

- 不把 Next.js、React、Tailwind v4、`motion` 或 Beautiful UI 的 component registry 引入 StoryIDE。
- 不引入 `@central-icons-react`。参考仓库 README 明确说明该图标包有商业授权检查，StoryIDE 使用现有图标资产。
- 不复制远程 `AgentScreen` 占位图或任何外链媒体。
- 不复制 harness 中的 fake streaming、fake provider 或本地假数据作为生产状态来源。
- 不展示原始 hidden Chain of Thought。UI 只能展示 StoryIDE allowlist 事件和安全摘要。
- 不复制参考仓库的条纹背景、装饰性渐变或深色主题作为默认视觉。参考仓库的 body `repeating-linear-gradient` 只作为反例保留在分析中。

## 3. 目标设计方向

### 3.1 场景句

作者在章节编辑器中写作，Agent 在右侧协助检索、分析和提出修改；工作区应像一个安静的编辑桌面，状态信息密度高但不打断正文，只有真正需要作者决定的审批和风险才提高视觉权重。

### 3.2 Token 映射

以 Beautiful UI 的 cool near-white、hairline、单一蓝色 accent 和语义色为参考，但映射到 StoryIDE 已有 tokens，不建立平行命名体系。

| Beautiful UI | StoryIDE 目标 token |
| --- | --- |
| `--page` / `--canvas` / `--surface` / `--inset` | `--bg-primary` / `--bg-secondary` / 当前 panel/editor surfaces |
| `--ink` / `--ink-2` / `--ink-3` | `--text-primary` / `--text-secondary` / `--text-tertiary` |
| `--line` / `--line-strong` | `--border-primary` / `--border-secondary` |
| `--accent` / `--accent-tint` | `--accent-primary` / `--accent-light` |
| `--green` / `--orange` / `--red` | `--success` / `--warning` / `--error` |
| `--shadow-btn` / `--shadow-card` / `--shadow-overlay` | Agent controls、runtime rows、drawer overlay 的语义阴影 |
| radius 6/8/10/14 | chip / control / card / window 的现有圆角尺度 |

设计约束：

- Agent runtime 以单一 surface + hairline + 状态色为主，不堆叠嵌套卡片。
- 重要状态优先使用图标、marker、背景 tint 和文本，不依赖颜色单独传达。
- 所有新增颜色必须从 StoryIDE token 派生，并提供主题 fallback。
- 动画只用于 trace 展开、状态切换和 composer feedback，必须有 `prefers-reduced-motion` 分支。
- 桌面章节页优先采用“主编辑区收缩 + Agent pane”而不是遮住正文的固定覆盖层；普通页面可以继续使用 drawer。

## 4. Phase 0：基线冻结与参考抽取

### 4.1 先写/补测试与基线

- 保留现有 `tests/test_agent_ui.py`、`tests/test_story_ui.py` 和 browser suite 作为 legacy 基线。
- 新增一个 UI contract 清单，锁定现有稳定 ID：`#agent-panel`、`#agent-input`、`#agent-session-select`、`#agent-fullscreen`、`.agent-tool-result`。
- 保存当前章节页、Agent closed/open、runtime disabled 三张截图作为 before evidence。
- 在测试日志中记录 `beautiful-ui` 参考 commit `ff0f74d`，避免后续参考仓库漂移。

### 4.2 产出

- 新增 `docs/design/agent-beautiful-ui-adaptation.md`，记录 token 映射、采用/拒绝的参考模式和许可边界。
- 将 `beautiful-ui` 视作 MIT 参考；只引用适配后的交互设计，不复制商业图标和远程素材。
- 保持 `STORYIDE_AGENT_RUNTIME=legacy` 默认值不变。

完成标准：参考边界、before screenshots、稳定 selector 和回滚方式已记录，应用代码无行为变化。

## 5. Phase 1：先修 Runtime P1 正确性

本阶段优先于视觉重构，避免 UI 把不可靠状态包装得更漂亮。

### 5.1 失败测试优先

新增/扩展：

- `tests/test_agent_runtime_store.py`
- `tests/test_agent_runtime_executor.py`
- `tests/test_agent_runtime.py`

至少覆盖：

1. supervisor 恢复 `outcome_unknown` 后，迟到 worker 不能写回 succeeded/failed；
2. lease token 不匹配时，attempt 和 run 的 terminal update 都是 no-op/显式冲突；
3. 成功状态、产品 assistant message、`final_message` 缺一时，重启恢复会进入可重放/待核对状态；
4. 取消、超时、provider failure、invalid output 仍保持明确分类；
5. 相同 request_id 不会重复写入产品消息；
6. 所有 final event payload 仍经过 allowlist 和脱敏。

先运行这些测试，确认在当前实现中按预期失败，再实现最小修复。

### 5.2 实现边界

- 在 `backend/agent_runtime_store.py` 增加带 `lease_token`、attempt 当前状态和 project scope 的原子完成方法。
- 在 `backend/agent_runtime.py` 将成功、失败、取消和 unknown 的终态写入收敛到统一 finalize protocol。
- 如果 runtime store 与产品消息 store 无法共享同一 SQLite transaction，则使用 operation journal/outbox：只有产品消息和 final event 可重放确认后才对外宣称 succeeded。
- 保留 `complete_deferred_attempt()` 已有的原子审批路径，并统一普通 terminal path 的并发保护。
- 不以 UI 查询结果作为终态真相来源。

完成标准：lease race、崩溃窗口和 unknown 保护测试通过，现有 Agent API focused suite 不回归。

## 6. Phase 2：统一事件语义和前端运行状态

### 6.1 后端事件合同

- `model_progress` 只发布安全阶段信息，例如 context、tool preparation、finalizing；不写原始思考内容。
- `reasoning_summary` 只在 provider/adapter 明确返回 allowlist 安全摘要时发布；没有摘要时不伪造该事件。
- 为每种 event type 定义 `requested/running/completed/waiting/failed/canceled` 的合法映射。
- `context_ready` 的 fingerprint 默认作为可展开技术信息，不作为主文案。

### 6.2 前端状态模型

在 `frontend/app.js` 增加纯函数式状态映射，避免在模板中散落状态判断：

- `agentRuntimeRunPhase(run, events)`；
- `agentRuntimeEventPresentation(event)`；
- `agentRuntimeIsActive(run)`；
- `agentRuntimeSafeSummary(content)`。

修正：

- queued、pending、ready 不再显示 `Done/✓`；
- waiting approval 使用明确 pending marker；
- `Reasoning summary` 改成“当前进度”，除非确实存在安全摘要；
- 顶部 status 由 session 当前 active run 派生，不再只看 `agentBusy`；
- 发送 202 后仍显示 running/queued，直到 terminal；
- cancel/retry 的按钮在请求中禁用并显示进行中状态；
- 切换 session、chapter、project 前关闭 SSE、停止 polling，并清除旧 session 的 runtime projection；
- completed run 保留一个有界的历史卡片或可展开摘要，不能只剩最终 assistant 文本；
- runtime projection 最多保留最近 50 个 run、每个 run 最近 200 个事件。

完成标准：刷新、SSE 断线、会话切换和项目切换后的 UI 状态与 API 状态一致。

## 7. Phase 3：Beautiful UI 视觉基础适配

### 7.1 文件范围

- `frontend/index.html`：Agent CSS tokens、runtime markup、ARIA 属性和 responsive rules；保持现有单页面架构。
- `frontend/app.js`：状态选择器、session ownership、trace projection 和 action feedback。
- `locales/zh-CN.json`、`locales/en-US.json`：所有新文案和 ARIA label。

### 7.2 视觉实现

1. 将 Agent rail header 改为参考 harness 的 compact header：Agent identity、当前 session、active status、fullscreen/close。
2. 将 runtime card 改为单一 `agent-runtime-run` surface：标题、当前进度、状态 pill、可折叠 trace。
3. trace row 采用 `ThinkingState` 的视觉语言：左侧 marker + 细连接线、阶段标题、短状态、bounded detail；active marker 使用 accent，完成使用 success，错误使用 error。
4. tool 事件采用 `ToolChips` 的紧凑表达，避免每个 tool 变成大卡片；需要详细结果时通过 disclosure 展开。
5. approval 采用 `ApprovalCard` 的内联结构：先给 action summary，再给 source revision、affected、risks，最后放批准/拒绝/永久拒绝；按钮文案使用动词 + 对象。
6. context 使用 `ContextCards` 的来源列表模式，显示“本次上下文”与来源数量，默认不展开大段正文。
7. composer 借鉴 `PromptBar`/`ChatComposer` 的底部结构：输入区占主位，附件/上下文动作次级，model/reasoning 放进低干扰 control row，发送按钮保持明确的 disabled/loading/active 状态。
8. 桌面章节编辑器中，让 editor 主区为 Agent pane 让位；宽度不足时切换为 drawer；移动端 Agent full-screen，并处理 safe-area。

### 7.3 必须避免

- 不复制 Beautiful UI 的 body stripe background；
- 不添加渐变文字、玻璃卡、超大圆角、重复相同卡片网格；
- 不使用 16px 以上模糊阴影与边框叠加；
- 不把 provider/model/fallback 等技术信息塞进主标题，使用 metadata row 或 disclosure；
- 不用“thinking”去暗示未公开的模型 CoT，统一使用“工作进度/工具执行/等待审批”等产品语义。

完成标准：浅色主题下 Agent surface 与 StoryIDE shell 统一，所有 runtime 状态仍可被文本和键盘识别。

## 8. Phase 4：可访问性、响应式和 i18n

失败测试优先，在 `tests/test_agent_ui.py` 和 browser suite 增加：

- runtime run 有唯一可定位的 accessible name；
- active run 使用 `aria-busy`，状态变化通过一个低噪声 live region 告知；
- trace list 的 label 来自 locale，不写死英文；
- dialog open 时背景 inert，关闭后焦点回到 toggle；
- Tab 循环不离开 Agent panel；
- approval controls 支持键盘和 disabled/loading 状态；
- 390px、768px、1024px、1280px 下没有横向 overflow；
- reduced motion 下不依赖动画才能看到内容。

实现时删除重复的静态/动态 `aria-label` 和 `title`，补齐 `agent_runtime_*` locale keys，所有错误和 unknown 文案可翻译。

完成标准：现有焦点恢复和 inert 测试通过，新增 viewport assertions 通过，中文/英文不会出现裸 fallback key。

## 9. Phase 5：Runtime Browser Fixture 和视觉验收

### 9.1 独立浏览器场景

新增 `frontend/browser-tests/agent-runtime.spec.mjs`，不要把所有旧测试强制切到 pydanticai。使用独立的 runtime browser config 或显式环境变量：

- `STORYIDE_AGENT_RUNTIME=pydanticai`；
- fake/offline provider 只在 browser test 进程启用，禁止网络；
- fixture 能 deterministic 地产生 queued/running/approval/succeeded/failed/outcome_unknown；
- fixture 可模拟 SSE 断开，让 polling 接管；
- fixture 可模拟刷新和 session switch。

至少验收：

1. 发送消息后立即出现 runtime card，而不是空白或假成功；
2. thinking trace、tool chip 和安全摘要按顺序出现；
3. approval card 显示 revision/affected/risks，作者批准后生成新的 attempt；
4. failed 可 retry，unknown 只出现 reconcile，不出现自动成功；
5. terminal 后刷新仍可回看 bounded trace；
6. SSE 断线后事件不重复，序列号和状态正确；
7. 章节页桌面 pane、普通页 drawer、移动端 full-screen 都无溢出。

### 9.2 验证命令

```bash
python -m pytest -q tests/test_agent_runtime_store.py tests/test_agent_runtime.py tests/test_agent_runtime_executor.py tests/test_agent_api.py tests/test_agent_ui.py
python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
git diff --check
```

如果新增独立 browser config，再补充对应的 runtime browser command，并记录环境变量和 fixture 来源。

## 10. Phase 6：分阶段发布与回滚

### 10.1 发布顺序

1. legacy + 新 CSS/静态 UI，验证不会改变旧 Agent 行为；
2. pydanticai + fake provider，验证全状态浏览器场景；
3. pydanticai + offline/unavailable，验证显式失败而不是伪成功；
4. 选定 provider 的小范围 canary，检查 requested/effective effort、headers、usage 和错误分类；
5. 只有所有 P1、browser fixture、恢复演练和 provider contract 通过后，才评估默认切换。

### 10.2 回滚

- 任何 runtime correctness 或 provider contract 回归，立即把 `STORYIDE_AGENT_RUNTIME` 保持/恢复为 `legacy`；
- UI 回归只回滚 Agent CSS/markup projection，不回滚已验证的持久化迁移；
- 不删除 runtime event/history 表，保证审计和恢复数据可继续读取；
- 每次前端 markup/CSS 发布都递增 `ui` cache-buster，避免 Service Worker 继续提供旧 `app.js`。

## 11. 推荐提交边界

1. `test(runtime): cover lease race and terminal finalization`
2. `fix(runtime): make terminal writes lease-aware and replayable`
3. `test(agent-ui): define runtime event presentation contract`
4. `refactor(agent-ui): derive active state and clean session sources`
5. `feat(agent-ui): adopt compact trace and approval surface`
6. `feat(agent-ui): align composer and context presentation`
7. `test(browser): cover pydanticai runtime states and responsive drawer`
8. `docs: record beautiful-ui adaptation and rollout criteria`

每个提交保持可单独验证；不提交 `/Volumes/etx/coding/beautiful-ui/node_modules`、`.next` 或本地截图缓存。

## 12. Definition of Done

- [x] P1 lease race、终态崩溃窗口和 event semantics 已有失败测试后修复。
- [x] Runtime browser fixture 覆盖 queued/running/ready/succeeded 的安全 trace、刷新恢复、SSE 投影入口和移动端；approval/failed/unknown/reconcile 由 Python runtime/store/API 回归覆盖。
- [x] completed runtime trace 可有限回看，session/project switch 不泄漏 source。
- [x] Agent UI 使用统一 token、紧凑 trace、tool chips、approval card、context disclosure 和 composer hierarchy。
- [x] 不暴露原始 hidden CoT，不引入商业 icon 或远程资源。
- [x] 中文/英文文案、键盘焦点、inert、aria-live、reduced motion 和移动端无溢出门禁通过；更宽断点沿用既有响应式回归。
- [x] Python、frontend、browser、build、diff check 全部通过。
- [ ] 真实 provider canary 有明确记录；当前未提供临时凭证，因此默认 runtime 仍为 legacy。
- [x] `docs/implementation/rebuild-progress.md`、`docs/audits/0.4.20-agent-tool-audit.md` 与 `docs/design/agent-beautiful-ui-adaptation.md` 已记录阶段、命令、结果和阻塞。
