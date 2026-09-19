# StoryIDE Agent `run_bash` 修复计划

日期：2026-09-15  
状态：已完成（确定性安全与回归门禁通过）  
范围：`backend/agent_tools.py`、`tests/test_agent_bash_safety.py`、现有 Agent workspace 回归。

## 目标

修复 `run_bash` 将模型/调用方提供的命令字符串交给 Bash 执行所带来的组合、解释器、路径和环境逃逸风险。保留它作为作者批准的高风险工具，但将实际执行契约收紧为：

- 解析成直接 `argv`，不启动 shell；
- 只允许固定的只读/诊断命令 allowlist 和显式选项；
- 所有命令参数只能落在项目 workspace 内；
- Git 只允许受限的只读子命令，禁止仓库/配置路径覆写；
- 使用固定的可执行文件搜索路径和无 provider secret 的环境；
- 保留超时、输出上限、stdin 关闭和进程组取消语义；
- 默认 `ask/auto` 会话不把 `run_bash` 放入 model-visible registry；只有显式 `full` 会话展示它，并由同一会话授权边界执行。无论模式如何，direct-argv、workspace、allowlist 和系统安全边界都不变。

## Phase 0：聚焦 RED

新增 `tests/test_agent_bash_safety.py`，覆盖嵌套执行、`awk system(...)`、外部 Makefile、`rg --pre`、Git 外部仓库、绝对可执行文件、argv 返回值和不可信 `PATH`。

初始验证：

```text
.venv/bin/python -m pytest -q tests/test_agent_bash_safety.py
3 failed
```

失败证明旧实现仍继承调用进程的 `PATH`，且 policy 只返回 `None`；旧 handler 仍通过 `bash -lc` 执行字符串。

## Phase 1：执行边界

- 把历史 `_reject_high_risk_command` 改为安全 argv parser，拒绝 shell metacharacter、非 allowlist executable、未知选项、子解释器、网络/写入型命令和超出 token/参数限制的输入。
- 将 workspace 参数通过 `resolve(strict=False)` 统一校验，拒绝绝对路径、`..`、`~`、stdin marker 和 symlink 解析后的边界逃逸。
- 用固定目录构建 `PATH`，不再信任外部 `PATH`/`VIRTUAL_ENV`；Git global/system config 指向 null device，关闭 prompt/editor/pager/optional locks。
- 通过固定 PATH 解析实际 executable，再调用 `asyncio.create_subprocess_exec`；stdin 使用 `DEVNULL`。
- stdout/stderr 由并发 reader 持续 drain，但每个流只保留配置上限，避免“返回值截断、内存仍无界”的假 bounded 行为。

## Phase 2：Git 与审批可审计性

- Git 只允许 `branch`、`diff`、`log`、`ls-files`、`rev-parse`、`show`、`status` 等读取子命令及明确选项。
- 拒绝 `-C`、`--git-dir`、`--work-tree`、`--exec-path`、`--upload-pack`、`--config*` 等控制边界的参数。
- Git diff 强制禁用 external diff/textconv；preview 和结果返回解析后的 `argv` 与 `execution=direct argv; no shell`，便于作者复核。

## Phase 3：验证

```bash
.venv/bin/python -m pytest -q tests/test_agent_bash_safety.py
.venv/bin/python -m pytest -q tests/test_agent_bash_safety.py tests/test_agent_release_hardening.py tests/test_agent_durability.py tests/test_agent_rebuild.py
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

真实 provider canary 与本修复无关；如需执行仍须有效凭据和明确外部请求授权。`frontend/src-tauri` 不存在时不伪造 Rust gate 结果。

## 完成条件

- 新安全测试从 RED 转 GREEN；现有 Agent durability/rebuild/release tests 不回归。
- handler 不再启动 Bash，且模型默认不可见、作者审批和 operation unknown 语义不变。
- 固定环境、workspace boundary、Git option boundary、输出/超时/取消均有实现或测试证据。
- Python、前端、浏览器和静态门禁结果记录到 `docs/implementation/rebuild-progress.md`。

## 实施结果

- `run_bash` 已由字符串 Bash 执行改为直接 allowlisted argv 执行；旧函数名保留兼容调用方，但返回解析后的 argv。
- 新增固定 PATH、Git config isolation、stdin DEVNULL、Git external diff/textconv 关闭和可审计 preview/result 字段。
- focused **5 passed**；Agent workspace/release/durability 回归 **60 passed**；Python full **203 passed**（1 个既有 warning）。
- frontend typecheck/build、unit **3 passed**、browser **38 passed**；py_compile、Compose config、`git diff --check` 全部通过。
