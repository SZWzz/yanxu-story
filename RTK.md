# Yanxu Story Repository Toolkit

本文件由根目录 `AGENTS.md` 引用，适用于整个仓库。它定义实现任务的工程边界、常用命令和交付标准；产品方向仍以 `PRODUCT.md` 和当前实施计划为准。

活动计划与历史方案的状态以 [计划索引](docs/superpowers/plans/README.md) 为入口；不要从旧文档的“下一项”推断当前任务。

## 1. 当前权威运行时

- 后端只有一个应用入口：`backend.main:app`。
- 当前后端实现位于 `backend/`；不要恢复 `storyos/`、`storyos_legacy/` 或其他历史目录作为并行运行时。
- 当前浏览器工作区是 `frontend/dist` 提供的唯一 `/` 页面（源码 `frontend/src`）；新前端已按 [0.4.0 Agent 工作区计划](docs/superpowers/plans/2026-09-20-storyide-0.4.0-agent-workspace-plan.md) 完成重建。不要新增第二个 SPA、第二个编辑器或 `/story` 工作台。
- Yanxu Story 是 local-first 产品。Markdown 是作者可读来源，结构化故事状态位于当前 vault 的 `.storyide/story.sqlite3`。
- 所有项目数据、Agent 会话、任务、事件、工具和文件访问必须以服务端解析的 `project_id` 为边界。

## 2. 工具链

优先使用项目虚拟环境，避免调用机器上的其他 Python 环境：

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m py_compile backend/*.py
```

如果 `.venv` 不存在，使用：

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
```

前端使用 `frontend/package-lock.json` 锁定的 Node 依赖（2026-09-20 T03 起该目录已重建，以下五项都是可用门禁，结论仍以当次实测为准）：

```bash
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
```

不要手工编辑 `frontend/dist/`。浏览器供应资源由 `scripts/vendor_assets.py` 和 `scripts/vendor_lock.json` 管理。

## 3. 实施工作流

任何功能或行为修改都按以下顺序进行：

1. 阅读相关产品说明、当前计划、现有实现和测试。
2. 写一个聚焦的失败测试，运行并记录预期失败（RED）。
3. 实现使该测试通过的最小改动。
4. 运行聚焦测试（GREEN），然后运行受影响的回归套件。
5. 检查公开 API、持久化迁移、失败状态、项目隔离和前端恢复行为。
6. 更新 `docs/implementation/rebuild-progress.md`，记录实际命令、结果和环境阻塞。

测试通过不能替代代码审查。尤其要检查并发、重启、迟到结果、未知结果、跨项目访问和大小上限。

## 4. 数据和迁移

- SQLite schema 变更必须是增量、幂等和可从现有数据库升级的；禁止通过删除数据库或重建 vault 完成迁移。
- 写入同一业务终态的状态、产品投影和最终事件应在同一事务中提交。
- 需要并发控制的状态变化使用数据库条件更新、版本 CAS、唯一约束或 lease；进程内锁不能作为持久化正确性的唯一依据。
- `queued` 表示尚未产生外部副作用，重启后可以安全重新领取；`running` 的过期执行进入 `outcome_unknown`，除非能够证明可以安全恢复。
- `outcome_unknown` 不得被普通 retry、迟到 worker 或无新证据的 reconcile 覆盖。
- 备份和项目删除必须覆盖后来新增的所有 project-scoped 表，并验证恢复后的项目身份和运行状态。

## 5. Agent 不变量

开源拆分已落地（2026-10-17 更新）：独立包 `yanxu_harness` 已成为 Yanxu 消费的**唯一运行时** —— 发行物随仓库提供在 `vendor/harness/`，版本与 digest 钉在 `scripts/harness_artifact_pins.py`，安装入口 `scripts/build_harness_wheel.py` 只校验并投放已验收的那一份，不再现场打包。工具/技能/可选决策协议通用化，故事服务、数据库和授权语义继续由宿主适配；运行中不产生第二模型循环或双操作账本。固定版本切换、宿主适配与旧数据迁移按[后置接入规划](docs/superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md)推进，当前基线与契约差异见 `docs/implementation/standalone-harness-adoption-baseline.md`。

维护决策（作者于 2026-10-14 明确）：**Agent Core 后续由 Yanxu 自主维护，不再跟随或依赖 pi 上游演进**。当前行为以作者授权、PRODUCT.md、本文件及项目自己的规范/回归测试为准；不为保持上游同构而限制必要修复或新增能力，也不自动同步上游提交。移植来源、版权/许可证及冻结参考证据继续保留。历史对照只用于溯源，不是现行行为的裁判；新的构建、运行和发布验证不得要求 pi checkout、npm pi 包、上游联网或重新生成移植矩阵。已有对照检查先盘点并用项目自己的合同覆盖后分类保留/归档，不能把安全、恢复或协议测试一并删掉。具体工作并入 [Agent Core 修复计划](docs/superpowers/plans/2026-10-14-agent-core-repair-luna-plan.md)。

规划说明（2026-09-21 写、2026-09-22 按 P09/P10 的切换证据更新）：[0.6.0 Python pi-agent-core 重写计划](docs/superpowers/plans/2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md) 已取代旧分层/Node sidecar 排期，并已实施完毕：**生产路径现在跑的是对照移植的 Python core，PydanticAI 模型循环已移除**（`pydantic-ai-slim` 与 `httpx2` 既不 import 也不声明）。本节条目因此是现行运行时的说明，不再是「切换前」的存档。不变的那一条仍然成立：**每个会话只有一个权威模型循环**。

- 唯一活动模型循环是**已安装发行物** `yanxu_harness` 的 `yanxu_harness/core/agent_loop.py`（可执行的 wheel 随仓库提供在 `vendor/harness/`，版本与 sha256 钉在 `scripts/harness_artifact_pins.py`；项目内的冻结副本只是迁移期历史与对照，不再被生产 imports、Docker、CI 或构建脚本选中，门见 `tests/test_harness_artifact_lock.py`）—— 旧路径 `backend/agent_core/` 不是第二份实现，它的 `__init__.py` 只把同名模块对象注册回旧路径，`backend.agent_core.agent_loop is yanxu_harness.core.agent_loop`，由 `tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation` 钉住。Yanxu 侧的宿主适配在 `backend/agent_runtime/`（Provider 适配器、工具网关、事件投影、历史 codec、checkpoint、引擎判据）。会话绑定哪个引擎由服务端判据 `backend/agent_runtime/selection.py` 决定并一次写死：**已绑 core 的会话走 core，带未迁移旧状态的会话走迁移/阻塞，HTTP、浏览器与关键词路由都不能选择或执行模型工具**。运行中的服务里不存在第二个模型循环。
- Provider、base URL、model、timeout 和密钥必须来自同一份服务端配置快照。浏览器不能提交 provider 权威字段。
- 新 Provider 品牌走 `backend/ai.py:60 register_provider`（原子：验证全过才落三张表）登记，再由服务端配置选中；实现经 `AgentService(stream_fn_factory=...)` 注入，`agent_loop` 只看见一个 `stream_fn` 参数。加品牌不许改模型循环——`tests/agent_runtime/test_provider_registration.py` 在整回合前后比对 `agent_loop.py` 的哈希，并证明请求真发到了线上。
- `fake`/`test` 模型只能通过测试依赖注入启用，不能由生产 HTTP 请求选择，也不能显示为真实 provider 成功。
- Provider 密钥不得进入项目数据库、备份、事件、工具参数、日志、Bash 环境或公开 API。
- 原始模型 message history、provider payload、headers、thinking 签名与工具私有帧不得进入浏览器 DTO。模型提供的 `ThinkingContent.thinking` 文本是作者可查看的回合内容，由 `backend/agent_runtime/event_projection.py` 单独投影为 `assistant_thinking_delta`；每次运行上限 80,000 字符，服务端缓冲后按 512 字符或 50ms 冲刷持久化，遇到后续文字、工具或终态事件时先冲刷以保持顺序。不能把 `assistant_message_event`、`thinking_signature` 或完整 provider message 转发给浏览器。中立历史 envelope 也不得被旧引擎读取（读不懂就显式阻塞，不猜）。
- `assistant_thinking_delta.payload.thinking_delta` 必须经 Timeline 的折叠思考区展示；不能只保留 activity 标记或在公共 DTO 清洗时删掉正文。兼容只有 activity 标记的旧记录：完成后显示耗时状态，不显示空白详情展开或调试占位文案。
- 生成的方向、提纲、正文草稿和诊断必须保持 staged/reviewable；新会话默认 `auto`，作者当前明确要求创建或更新结构化故事资料时可直接写入并记录 Story Commit。只有作者明确要求提案/候选/待审时才暂存资料；删除、创建自定义资料字段、命令和其他高风险操作仍保留单独审阅。正文等文稿正典写（`write_chapter`/`manage_chapter`/`refactor_story_semantics`）在 `ask` 与 `auto` 下都需要作者对具体预览的确认，`full` 也不能越过服务端路径、命令和系统安全边界。
- 作者要求整理、补全、创建或更新关系时，必要的项目关系类型新增属于该请求的普通配套写入：先查目录并复用等价启用类型，Auto/Full 使用会话授权，Ask 保留具体定义审批；结果说明新增类型和已确认保存的关系。只读/只候选/不要入库不允许借此写入类型目录，新增扩展字段仍按原高风险政策处理。
- `write_chapter` 写入的是完整章节正文；较长正文应分段写入会话草稿，服务端校验段序与哈希后汇总，最后仍通过 `write_chapter` 展示版本绑定的差异预览并等待作者审批；大差异可按界面上限截短，但审批必须绑定完整正文哈希，不能拼接残缺工具参数。作者确认后，正文、非归档章节的 `completed` 状态及 Story Commit 在同一个版本校验写入中提交。归档章节继续保持归档。交付预检仍检查章节状态，正文文件存在本身不代表状态已完成。
- 交付只打包已完成章节的正文；待审故事提案没有进入这份正文，不应阻止导出，只在预检提醒作者。交付不得顺带采用或拒绝提案；章节状态、正文可读性等实际交付条件仍由服务端阻断检查。
- 工具可见性分四层：部署政策（注册/配置/宿主）决定哪些能力可声明；规则与 Jev 只决定首批加载哪些 schema（`profile` 不再是资格）；回合内发现只看部署政策，`request_tool_capabilities` 不执行工具、不授予批准，同批申请下一批才生效；执行网关只看服务端证据（会话模式、具体预览、args hash、记录的目标版本/提案版本、operation 幂等）。不得把 profile/规则命中、Jev 置信度或模型自述当作批准凭据；执行器必须检查“该工具属于本回合声明的批次”，并把作者显式约束（只候选/不要入库/不要写）传到执行层。
- Deferred approval/question 必须持久化，按 tool call 绑定，支持幂等决定、过期、取消和重启恢复。
- 有副作用的 operation 必须具有稳定 operation ID、参数 hash 和明确的 unknown/reconcile 语义。
- Assistant 完成消息、conversation history、usage 和终态事件必须一致；失败、取消和未知结果不能伪装成成功回答。
- Agent 上下文预算统一服从 `backend/agent_context_policy.py`：使用服务端当前 provider/model 的窗口 W、真实输出预留 R 与固定安全余量 S；完整输入超过 `W-R-S` 才整理，等于阈值可以发送。未知窗口保持未知，不能用 384 KiB/512 KiB、480,000 字符或 1,000 条消息触发对话历史裁剪；512 KiB 只继续约束其原本负责的控制 envelope 与其他 story job。完整原始历史留在项目隔离的 transcript archive，模型请求使用不可变 snapshot/checkpoint 投影，摘要无写权限且不生成 Story Commit。Composer 上下文圆环以对应 `model_request_id` 的后端 `context_state` 为基准；只把其后连续可见的持久事件投影进占用，缺事件或无法对应请求时显示未知，不累计多次 attempt 的账单 usage，不混入 output/摘要 usage，也不以 max-input 替代当前占用。provider usage 只能校正它对应的请求；压缩生效后旧占用立即失效，直到新请求状态到达。

## 6. 工具安全

- 文件工具只接受相对当前项目 workspace 的路径；拒绝绝对路径、隐藏路径、符号链接逃逸和解析后的 workspace 越界。
- 审批 preview 必须绑定实际执行参数和目标版本。文件变化后必须重新 preview/approval，不能执行过期 diff。
- 工具参数模型默认 `extra="forbid"`，服务端权威字段不得出现在模型 schema 中。
- 所有大小限制按序列化后的总字节或总字符计算，不得只对每个叶节点分别截断。
- 通用 shell 不是工作区沙箱。除非运行在只挂载项目目录、禁用网络且不暴露宿主文件系统的隔离环境中，否则不要把 `run_bash` 描述为 workspace-scoped，也不要默认向模型开放。
- 字符串黑名单只能作为附加提示，不能作为 shell 隔离或 destructive-command 防线。

## 7. 前端约束

- Agent 任务对话为默认主工作区；编辑器位于按需展开的右侧文稿区，内部提供完整 Markdown 文件树管理，支持调整宽度和最大化。收起不得丢失草稿，人工编辑不依赖模型可用性。
- 浏览器只发送自然语言、稳定 `request_id` 和有界上下文；不发送工具名、函数参数、provider 权威字段或确认之外的权限字段。
- 每个打开的 Agent session 只维护一个 session-scoped stream，并用 `project/session/generation` 阻止迟到事件污染当前页面。
- SSE 使用持久 sequence 去重；heartbeat 不写入产品事件表。前端和后端都必须对 timeline/event 数量设硬上限并支持分页或 cursor。
- 模型 Markdown 必须在进入 `x-html` 前经过 DOMPurify；若 sanitizer 不可用，回退为纯文本，不得回退到未清理 HTML。
- loading、reconnecting、waiting、failed、canceled 和 outcome unknown 必须有文本状态、键盘操作和合理的 ARIA 语义。

## 8. 验证矩阵

按改动范围执行最强可用验证：

```bash
# Agent 聚焦
PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_agent_rebuild.py

# Story 核心
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py

# Python 全量
.venv/bin/python -m pytest -q

# Frontend
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser

# 静态与打包
.venv/bin/python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

真实 provider canary 只在存在有效、临时且明确授权的凭据时执行。凭据、网络或额度不可用应记录为环境阻塞，不能用 fake provider 代替真实 canary 结论。

## 9. Git 与交付

- 保留用户已有修改；不要使用 `git reset --hard`、`git checkout --` 或其他破坏性恢复命令。
- 不要顺手格式化或改写与当前阶段无关的文件。
- 每个阶段应形成小而可审查的差异，提交信息说明行为变化和新增测试。
- 交付时报告：改了什么、为什么、测试命令与结果、未解决风险、真实 provider 或环境阻塞。
- 如果计划中的不变量无法同时满足，停止扩展功能，记录证据并请求作者决策；不要以静默降级或伪成功绕过。
