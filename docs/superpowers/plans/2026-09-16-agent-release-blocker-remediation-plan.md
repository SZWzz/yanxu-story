# Agent 发布阻断项修复计划

> 日期：2026-09-16  
> 状态：已完成（确定性门槛通过；真实 Provider canary 按授权单独执行）  
> 范围：`backend/` Agent Runtime、Provider 连接、授权执行、Skill Runtime、Agent UI 交互  
> 关联：`2026-09-15-agent-release-hardening-plan.md`、`2026-09-15-agent-review-remediation-luna-plan.md`

## 1. 目标

将当前 Agent 从“多数路径可运行”提升到“可发布、可恢复、可解释”的状态，重点解决：

1. 正典写入过程中崩溃、租约过期或连接中断后，操作变成无法处理的 `unknown`。
2. Provider 凭据状态被全局环境变量污染，导致错误的“已配置”或把 key 发给错误 Provider。
3. Provider 模型目录请求阻塞 Agent 主事件循环，造成 SSE、取消和心跳看起来卡住。
4. `run_bash` 在完全访问模式下仍可读取项目内隐藏文件和凭据文件。
5. 授权、候选草稿、审阅、正典写入之间存在两套并行工作流，模型和用户无法判断最终状态。
6. Agent 没有真正按 Provider 上下文预算工作，静态循环上限无法识别收敛、振荡和发散。

## 2. 发布原则

- 正典变更必须有可追踪的 Story Commit、revision 和 operation id。
- `unknown` 是需要恢复的明确状态，不能自动假设成功，也不能盲目重放写入。
- 完全访问只改变授权提示，不绕过路径安全、项目隔离、payload 限制和敏感信息保护。
- Provider key 只能按 Provider 解析和使用；key 不进入项目数据库、备份、事件、对话历史或 Bash 环境。
- Agent 生成内容在获得作者授权前不能进入正典；但产品统一为“授权后直接写入正典”，不再保留无明确价值的候选/审阅分叉。
- 保留现有用户改动，不恢复旧的平行 runtime，不通过清库或重置数据解决迁移问题。

## 3. 优先级与验收门槛

### P0：发布前必须关闭

| 阻断项 | 验收结果 |
| --- | --- |
| `write_chapter` 的未知结果不可恢复 | 能通过当前文件 revision、内容 hash、Story Commit 和 operation id 判断“已应用/未应用/仍未知”；未知时禁止普通重试，并提供安全恢复动作 |
| Provider key 串用或状态误报 | 切换 Provider 后只显示当前 Provider 的真实状态；离线 Provider 不会因通用环境变量显示已配置 |
| Provider 目录请求阻塞 Agent | 模型列表超时、失败或取消不阻塞 Agent 的 SSE、心跳、停止和工具执行 |
| `run_bash` 隐藏路径绕过 | `.env`、`.git/config`、`.storyide/`、SSH/cloud 凭据及 symlink 逃逸均按策略拒绝或要求明确的安全授权，且结果不落入日志/历史 |

### P1：发布前必须有明确产品决策和测试

- 授权模式的会话快照、待确认交互和“完全访问”的生效边界一致且可解释。
- `stage_*`、候选草稿、提案/审阅入口要么下线，要么明确标记为非正典流程；默认 Agent 只能走“授权后正典写入”。
- 历史 pending proposal/session 能被确定性迁移，不依赖 prompt 让模型自行修复旧状态。
- Skill Runtime 只把模型实际可见的工具作为 `available_tools`，避免技能宣称可用却无法调用。

### P2：发布质量提升

- 上下文预算包含系统提示、工具 schema、当前输入、历史、输出保留量和安全余量。
- 引入动态收敛/振荡/发散检测、重复调用熔断和优雅降级。
- 失败消息可区分 Provider、模型、状态码、请求 id、超时和额度问题，且不泄漏凭据。
- Skill 删除使用可恢复方式，避免高风险操作直接永久删除。

## 4. 实施阶段

### Phase 0：建立 RED 基线（只加测试）

先为每个阻断项写失败测试，确认测试能捕获真实缺陷，再进入实现：

- `write_chapter`：模拟写入后进程中断、lease 过期、hash 不一致、重复 reconcile；验证不会重复生成 Story Commit。
- Provider：设置一个通用环境变量并切换多个 Provider，验证不会污染其他 Provider 的 `has_api_key`；验证 key 不出现在 DTO、事件和日志。
- Provider catalog：注入慢、超时、取消和 500 的模型目录请求，验证 Agent 主循环仍可收发事件并响应停止。
- `run_bash`：覆盖隐藏文件、隐藏目录、`.git/config`、`.env*`、`.storyide`、SSH/cloud 凭据、绝对路径、symlink 和 `..` 组合。
- 授权：覆盖 request approval、auto、full 三种模式，验证写入型工具的确认行为、旧 turn 的授权快照和新 turn 的授权变更。
- 工作流：验证 Agent 不再把已授权的正典写入转成候选提案；遗留提案的迁移和恢复路径可重复执行。
- Skill：验证隐藏工具不会被技能能力判定为可用。
- Harness：用小上下文窗口验证 budget preflight、工具 schema 开销、循环熔断和部分结果保留。

### Phase 1：正典写入可靠性与未知结果恢复（P0）

1. 为 `write_chapter` 建立 durable operation 记录：目标章节、写入前 revision/hash、预期 revision/hash、Story Commit id、幂等 operation id。
2. 增加 chapter 专用 reconcile：读取当前章节、revision、内容 hash 和 Story Commit，按证据判断已应用或未应用；证据不足则保持 `unknown`。
3. 禁止对未知写入执行普通 retry；提供“确认已应用”“安全重试未应用部分”“导出诊断”三类明确动作。
4. 处理晚到的工具结果、旧租约和重复回调，保证一次 operation 最多产生一个正典提交。
5. Agent UI 展示影响范围、当前证据、下一步恢复动作，不再只显示“运行失败”。

验收：对章节写入进行故障注入后，服务重启、SSE 重连和重复点击都不能造成内容回滚或重复提交。

### Phase 2：Provider 凭据、模型目录与上下文元数据（P0）

1. 统一 `config.json`/Provider 配置读取路径；每个 Provider 独立保存 endpoint、model、key 引用和上下文元数据。兼容旧配置时只在“当前激活 Provider”范围内使用旧环境变量，并标记迁移告警。
2. 删除“所有 Provider 都读取同一个 `STORYIDE_API_KEY`”的隐式行为；公开设置 DTO 只返回当前 Provider 的 `has_api_key` 和脱敏状态。
3. 将同步模型目录请求移出 asyncio 主循环（优先 `asyncio.to_thread`，同时设置连接/读取超时、取消和短 TTL 缓存）；目录失败不能影响 Agent run。
4. Provider 选择模型后，优先使用模型目录中的 context window、最大输出和能力字段；未知时显示来源和保守 fallback，不能伪造精确值。
5. 增加安全诊断：Provider、model、endpoint host、HTTP 状态、request id、错误分类；禁止记录 Authorization、完整 URL query、key 和响应中的敏感字段。

验收：切换 OpenCode Go、OpenAI 兼容 Provider、离线 Provider 后，key 状态和模型上下文各自正确；模型目录超时不再让 Agent 卡住。

### Phase 3：`run_bash` 与统一敏感路径策略（P0）

1. 抽取共享 `SensitivePathPolicy`，由 `read_file`、`write_file`、`run_bash`、Skill 资源管理共同使用。
2. 默认拒绝项目内隐藏路径和已知敏感路径：`.env*`、`.git`、`.storyide`、密钥/证书、SSH、cloud credentials 等；对符号链接做 realpath 后再校验边界。
3. 将“工作区边界”和“敏感资源边界”分成两层，完全访问不能绕过后者。
4. `run_bash` 继续使用结构化 argv/安全环境；明确 shell 是否允许、工作目录、输出上限、超时、取消和信号回收语义。
5. 失败结果只返回最小必要诊断，敏感路径和敏感输出不能进入 Agent 历史、事件或前端。

验收：安全测试覆盖普通、完全访问和并发调用三种场景；没有任何路径变体可读取项目凭据或逃逸项目目录。

### Phase 4：授权与工作流收敛（P1）

1. 固化产品规则：Agent 先提出意图；写入正典属于写入型工具；按授权模式确认；授权后直接产生 Story Commit。
2. 隐藏或迁移 `stage_story_setting_candidates`、旧 proposal/review 入口及不再使用的候选草稿 UI。若保留，必须明确说明其非正典性质和唯一提交入口。
3. `stage_semantic_refactor` 要么改成可审计的正典事务，要么降级为明确的预览/补丁，不允许出现“工具成功但正典没变”的模糊状态。
4. 待确认交互绑定 turn/operation id；授权模式切换时明确“仅新任务生效”或提供安全迁移按钮，不让旧 pending interaction 静默失效。
5. 为旧 turn、旧 proposal 和旧授权字段增加确定性迁移/兼容层，并记录迁移结果。

验收：从 Agent 发起一次写入，用户只需处理一个授权点；成功后能在文档、Story Commit 和 Agent 工作过程看到同一个结果。

### Phase 5：Harness 上下文与动态执行控制（P1/P2）

1. 建立 context budget preflight：扣除 system prompt、工具 schema、当前请求、历史和输出 reserve 后再决定可用历史；Provider 只提供 window 元数据，不把 window 当作可直接发送的 token 数。
2. 为不同 Provider/model 记录预算来源、估算器版本和裁剪原因，超预算时发出结构化事件。
3. 在现有静态上限上增加动态信号：状态 fingerprint、连续相同工具参数、连续空结果、错误率变化、工具结果振荡和无进展步数。
4. 收敛时提前结束；振荡/发散时熔断并保留诊断；达到硬上限时可执行一次有界的总结生成，但必须标记为 partial/failed，不能伪造成功。
5. 对复杂写作任务采用“轻量计划 + 执行约束”逐步落地；先用指标验证是否减少模型请求，再决定是否引入额外 planner 模型调用。

验收：小窗口、慢 Provider、重复工具、工具错误和部分成功场景下，Agent 都能给出可解释的结束状态，不会无限循环。

### Phase 6：Skill Runtime 与删除/迁移安全（P2）

- `available_tool_names` 来源改为本次请求实际暴露给模型的工具集合。
- Skill 的 frontmatter、资源读取、大小/深度限制继续保持；Skill 不能自行扩大授权或突破敏感路径策略。
- Skill 删除先进入项目级可恢复区或生成可审计变更，再提供永久删除。
- 增加通用 skill fixture：无工具、只读工具、写入工具、隐藏工具和损坏 frontmatter。

## 5. 验证顺序

每个 Phase 遵循“失败测试 → 最小实现 → focused suite → 回归 suite → 更新进度记录”：

```text
python -m pytest -q tests/test_agent_*.py tests/test_ai.py tests/test_story_api.py
python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

真实 Provider canary 只在明确提供凭据和执行授权后进行；验证 OpenCode Go 时记录请求 host、模型、上下文来源和响应分类，不记录 key。每个阶段完成后更新 `docs/implementation/rebuild-progress.md`，写明测试命令、结果和环境阻塞项。

## 6. 完成定义

- 所有 P0 通过故障注入和回归测试。
- P1 的授权/候选/审阅产品决策已落到代码、UI 和迁移测试，不再存在两套默认写入路径。
- Provider key、上下文窗口和模型目录行为在设置页与 Agent Runtime 使用同一份配置来源。
- Agent 的成功、失败、取消、需要确认、部分完成和未知结果均有稳定的 API 状态与 UI 表达。
- 全套验证通过，或在进度记录中明确列出无法执行的命令和原因；未满足以上条件不得标记为发布级完成。

## 7. 实施结果（2026-09-16）

本计划已完成代码实施和确定性回归门槛：

- `write_chapter` 采用 durable operation、revision/hash/Story Commit 证据和 operation marker；未知结果不会普通重试，Agent UI 提供 reconcile/retry/recovery 入口。
- Provider registry 以同一份用户级 `providers.json` 保存各 Provider 的加密 API key 与非敏感 profile（endpoint、model、timeout、context window、metadata source）；UI 和 Agent runtime 通过同一读取链路消费，SQLite 仅保留兼容镜像和当前激活 Provider。
- OpenCode Go 请求头、models.dev context/output 元数据、缓存/降级、请求诊断和 provider/model/request-id 安全错误信息已接入；诊断不会回显 Authorization、key 或完整响应体。
- `run_bash` 使用直接 argv、固定环境、workspace/sensitive path/symlink 边界和取消/超时回收；完全访问不绕过敏感路径策略。
- Agent 授权、正典写入、旧提案/候选/审阅兼容、Skill Runtime、动态循环控制、上下文预算和 Agent UI 问题/失败/未知结果卡片均完成收口。

最终门槛结果：Python **286 passed，1 warning**；前端 typecheck/build/unit **全部通过（3 passed）**；Playwright **42 passed**；`py_compile`、Docker Compose 配置检查和 `git diff --check` 全部通过。真实 Provider 请求未自动执行，仍需作者明确授权、有效凭据、额度和网络条件。
