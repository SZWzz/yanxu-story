# Agent 状态验证与发布阻塞修复计划

日期：2026-09-16  
范围：Agent Harness、工具生命周期、编辑器/任务栏状态、Provider 上下文预算  
目标：消除“写入已发生但 Agent 被判失败”的错误终态，并让一次运行的授权、预检、执行、验证、UI 状态和上下文预算保持同一条事实链。

## 已确认的问题

1. `write_file`、`apply_patch`、`manage_skill` 和多数 StoryIDE 写入工具在服务端已经完成 preview、哈希校验和 operation journal 落库，但 Harness 的最终检查仍要求模型额外发起一次读取；模型没有重复读取时，整轮被标记为 `agent_plan_phase_violation`，用户看到失败，重试还可能重复写入。
2. 写入前的 server-owned inspection 只覆盖 `write_chapter`。其他带 preview 的写入工具仍受“必须先由模型读取”的全局门槛影响；“完全访问”只解决授权，不应该改变安全预检，但也不应被一个可由服务端完成的预检误拦截。
3. LoopGuard 的 verification 目前会把任意 read-only 返回当成写入验证，缺少目标/操作绑定；这会产生假阳性，不能作为发布级的完成依据。
4. Agent 失败、等待确认、等待回答等状态没有完整映射到编辑器状态条和任务栏，页面仍可能显示“写作中/等待 Agent 提问”，与 Agent 面板的失败事实冲突。
5. Provider 返回的上下文窗口元数据已能自动获取，但 Agent 运行上下文没有完整暴露“有效输入预算、输出预留、来源”，UI 和实际 Harness 预算之间缺少可核对的契约。

## 实施顺序

### Phase 0：先写红测，锁定发布阻塞

- 增加真实 operation journal 场景：已批准的 `write_file`/`apply_patch` 执行成功后，即使模型没有额外 read，运行也不能被误报为失败。
- 增加所有带 preview 的 mutate 工具的 server preflight 场景，确保服务端能完成 bounded inspection 后进入授权/执行流程。
- 增加 LoopGuard 目标绑定回归：无关 read 不能伪造 mutation verification；已落库且结果与 preview 一致的 operation 可以完成验证。
- 增加前端状态回归：Agent failed/waiting 状态必须覆盖静态章节提示；恢复/重试后状态可回到运行态。
- 增加上下文预算回归：运行 snapshot 同时包含 provider 原始窗口、有效输入字符预算和输出预留，且与实际 model settings 使用同一算法。

### Phase 1：修复写入生命周期与验证语义

- 将 operation journal 的 `applied` 与结果/preview 校验视为服务端验证事实；写入工具成功落库后标记 LoopGuard 为 server-verified，避免要求模型重复读取。
- 保留没有服务端成功事实时的保护性失败；`outcome_unknown`、超时、哈希不匹配、租约失效仍不得伪造成功。
- 移除任意 read-only 返回自动完成 mutation verification 的行为；read-only 只完成 inspection，验证必须由目标操作的服务端 postflight 或目标绑定的验证结果完成。
- 保持重试幂等：operation 已 `applied` 时返回已保存结果，不再次执行物理写入。

### Phase 2：统一写入前服务端预检

- 对所有有 bounded preview 的 mutate/author action，在 LoopGuard 检查前执行对应 preview，并记录 server inspection；覆盖文件、Skill、章节、typed Story 操作和受 allowlist 约束的 `run_bash`。
- 预检仍遵守路径、哈希、版本、allowlist 和项目隔离，不改变 ask/auto/full 授权边界。
- 对没有 preview 或 preview 失败的工具保持原有保护性阻止，并给出明确错误码/恢复建议。

### Phase 3：同步编辑器与任务栏状态

- 将 Agent 当前运行、等待确认、等待回答、失败、成功映射为统一的 workspace state。
- 编辑器状态条、任务栏标题和提示优先反映 Agent 的真实终态；只有没有 Agent 运行事实时才回退到章节静态提示。
- 为失败状态提供重试/恢复输入框的可发现提示，避免用户误以为仍在写作或等待提问。

### Phase 4：统一 Provider 上下文预算

- 使用同一套 `context_token_budget` 计算 provider window、effective input budget 和 output reserve。
- 将这些字段写入本次 Agent context snapshot/诊断信息，UI 展示来源和实际生效预算；不把 provider 的原始窗口误当作单次请求可用输入。
- 保持未知窗口的保守 fallback，并覆盖 OpenCode Go 及其他 OpenAI-compatible provider。

### Phase 5：发布验证与服务重启

- 运行 focused Python、全量 Python、前端 typecheck/build/unit/browser、`git diff --check` 和 Docker 配置检查。
- 更新本文件的实施结果、验证命令和环境阻塞。
- 重启本地服务，确认 `/`、Agent 状态接口和模型设置接口可用；不自动重放会修改用户正典的历史 Agent 任务。

## 完成标准

- 写入成功不会再因缺少模型二次读取而显示失败，且失败/未知结果仍然诚实可追踪。
- 任意带 preview 的写入不会被“模型尚未 read”误拦截；授权模式仍有效。
- 无关读取不能伪造写入验证，已应用 operation 可幂等恢复。
- Agent 面板、编辑器状态条、任务栏对同一运行显示一致事实。
- Provider 上下文窗口来源、有效预算和运行时使用值可在测试与 UI 中核对。
- 全量回归通过，服务已重启并可访问。

## 实施结果（2026-09-16）

已完成本轮修复：

- `ToolLoopGuard` 不再把任意 read-only 结果当作写入验证；operation journal 进入 `applied` 后由服务端明确标记 postflight verification，并保留已应用结果的幂等返回。
- 所有带 bounded preview 的写入工具统一执行 server-owned preflight，覆盖工作区文件、Skill、章节、typed Story 操作和 `run_bash`，不再因为模型没有重复 read 而误拦截。
- 编辑器状态条、章节上下文和任务栏会反映 Agent 的运行、等待确认、等待回答、成功、失败、取消、过期和结果未知状态。
- Provider settings、Agent context snapshot 和 `get_current_context` 现在暴露同一套有效输入预算、输出预留、字符预算及来源；OpenCode Go 当前运行时探活返回 `context_window=1000000`、`context_window_source=models.dev`、`effective_input_tokens=987712`、`effective_output_tokens=8192`。
- 新增真实文件写入、LoopGuard 验证语义、上下文预算和 UI 状态回归；不自动重放历史正典写入。

验证结果：

- `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q`：290 passed，1 warning。
- `npm --prefix frontend run typecheck`：通过。
- `npm --prefix frontend run build`：通过。
- `npm --prefix frontend test`：3 passed。
- `npm --prefix frontend run test:browser`：42 passed。
- `docker compose config --quiet`：通过。
- `git diff --check`：通过。
- Rust 检查未执行：当前 checkout 不存在 `frontend/src-tauri`。
- 本地服务已重启为单个 `uvicorn backend.main:app` 进程；`GET /` 和 `GET /api/story/model-settings` 均返回 200。
