# Luna 实施方案：技能可用性、授权说明与读取工具首批命中

日期：2026-10-18（Asia/Shanghai）。状态：**已实施；验收结果见[进度](../../implementation/skill-readiness-routing-progress.md)与[SR-AC01–24](../../implementation/skill-readiness-routing-acceptance.md)**。范围仅对应作者确认的反馈 1–3；不执行第 4 条 stage/write 合并，不新增 dry_run 写入协议。

交接：[可复制 Luna 指令](../../implementation/skill-readiness-routing-luna-handoff.md)。关联：[现行工具路由方案](2026-10-08-agent-tool-routing-plan.md)、[UI 恢复记录](../../implementation/ui-restoration-2026-10-18.md)、[子 Agent 最终缺陷验收](../../implementation/reviews/2026-10-18-story-subagent-budget-acceptance.md)。本方案是现行路由/技能合同的修复增量，不替代已通过的权限与子 Agent 合同。

## 1. 目标与当前事实

作者提出正文写作流程中技能不可用、高风险边界不清，以及简单查阅需要额外发现工具。应交付：

1. 内置技能完整，正文指导可发现、可加载，缺依赖时能明确说清原因；生成正文实际经过匹配的技能流程。
2. 模型收到的授权说明与服务端决策一致，不要求模型猜高风险，不增加第二次审批。
3. 常见只读任务首批获得够用的最小读取工具；漏选时同一作者任务内发现并继续，小窗口放不下时明确收敛。

编制时观察为 `main` / HEAD `bcec821` 加未提交 HR/SA 修复和刚恢复的 UI。**不能切到干净 HEAD 开始覆盖这些成果，也不能整份应用旧 stash。** 唯一运行时仍为安装的 Harness 0.2.0a1，wheel/pin 不变。

### 1.1 已实测的缺陷与需校准的反馈

| 项目 | 当前证据 | 实施含义 |
| --- | --- | --- |
| 技能列表为 0 | 临时目录中以四个已声明工具调用 SkillRuntime，humanized 被 `required_tool_unavailable` 跳过，webnovel 被 `invalid_skill` 跳过；传全部已注册工具则 humanized 可见，count=1 | 问题不只是文件，也有“本批声明”被当成“部署可用全集” |
| 正文技能文件 | humanized 主文件和参考存在；`get_current_context` / `read_chapter` / `write_chapter` 均已注册；路由 sidecar 缺失 | 不把全文缺失当根因，也不能只恢复 sidecar 便结项 |
| 内置资源缺失 | HEAD 的 skills 树只有 2 个文件；保存的 `f8145f3cb3780e484b340a8cc25170dfe662af27` 含 15 个技能目录、85 个文件；webnovel 主文件仍只在该快照 | 必须逐路径盘点和受控恢复资源，不以减少清单/删除目录解决发现故障 |
| 提示词承诺 | `instructions_for` 写的是 humanized “when available”，且系统索引也使用本批名字过滤 | 保留条件表达，修实际可用链路，不以删掉正文路由规避 |
| 高风险 | `decide_tool_authorization` 已有服务端决策；auto 的模型说明仍只说 high-risk may request approval | 修说明与决策的对应，不另发明模型侧批准逻辑 |
| discovered 下一批 | 当前合同为下一次模型动作生效，不是要求作者再发一句话 | 衡量模型请求与工具往返，不把协议顺序本身判错 |
| 小模型限制 | 当前 fitter 按固定 capability priority 装载，catalog 可标 `capacity_limited` | 能否装下、是否永远装不下必须用实际 schema 与窗口测，不能凭 flash 名称推断 |

以上属于本地临时目录/代码核对，未调用真实 Provider，也未读取或修改真实作者库。本方案不是实施通过证明。

## 2. 不变的边界

- 保留当前 main 工作树、已恢复的 216 条 UI 变更、单孩子取消/全文读取、R-SA01/02/03 修复、根预算和唯一 Harness。保存操作前状态与摘要；只对计划涉及文件做增量改动。
- 注册、部署可暴露、当前批次已声明、具体执行授权分别处理。可发现/可加载技能不能授予其依赖工具，不能绕过执行网关，也不能访问部署禁用能力。
- 正文先保持会话产物；正典写入仍绑定具体预览、目标版本和作者确认。auto 普通资料写与候选边界不变，禁止重新引入第二审批队列。
- 项目技能在 POV 下的现有隐藏规则、路径/软链防护、低信任边界、资源与提示总量上限不变。不能从其他项目取技能或泄漏其存在性。
- 工具发现保持“本批申请、下一模型批次生效”；不得为省一次调用在同批执行未声明工具。原已持久批次和批准不得因恢复被静默扩权。
- 既定 schema 预算和完整请求窗口仍是硬门。不能调高阈值、伪造更大 context_window、自动切模型、默认带全工具、重置根预算来通过测试。
- 不改 site-packages、冻结 Core 或覆盖同版本 wheel；若确有包合同缺口，先最小复现并记录，再按正式新版本发行，不临时另建模型循环。
- 不调用应用内 `manage_skill` 自修内置资源；仓库修复与作者在应用里管理项目技能是两条不同入口。

## 3. 代码 owner 与最小改动方向

| 问题 | 当前 owner | 本轮职责 |
| --- | --- | --- |
| 内置资源、发现、依赖与分类 | skills；`backend/agent_skills.py#SkillRuntime` | 恢复完整资源，保留指纹/分类约束，区分部署依赖与本批声明 |
| 模型工具技能入口 | `backend/agent_tool_skills.py#skill_runtime` | 列表与正文加载读取同一份可信可用性事实 |
| 模型指令与索引 | `backend/agent_harness.py#instructions_for` | 同源的技能清单与授权说明，不出现“列表无技能却选中不存在技能”的分叉 |
| 配置/执行上下文 | `backend/agent_tool_contracts.py#AgentToolContext`；`backend/agent_runtime/runner.py#CoreHarness`；AgentService | 在宿主已过滤的可暴露集合与 batch 集合之间传递明确事实；恢复和子任务范围不扩张 |
| 授权语义 | `backend/agent_authorization.py#decide_tool_authorization`；ToolDefinition；实际网关 | 唯一判定函数；本轮仅增加派生说明及一致性检查，不变更批准政策 |
| 首批路由/能力发现 | `backend/agent_tool_routing.py#discoverable_capability_ids`；`backend/agent_runtime/runner.py#CoreHarness` | 首批任务需求排序、依赖闭包、预算拟合与同任务发现续行 |

### 3.1 技能可用性合同

定义与命名可按代码习惯调整，但语义必须可测：

| 集合 | 来源 | 用途 |
| --- | --- | --- |
| registered | 当前注册表 | 工具是否存在，不等于部署允许 |
| deployable | 配置/部署政策、宿主及子任务只读范围过滤后的可暴露集合 | 技能依赖资格、发现资格；不能直接取整个注册表 |
| declared | 本次模型请求的 manifest | 这一批实际可以请求执行什么；现有 available_tool_names 实际承担此角色 |
| authorized | 当前模式及具体操作的服务端凭据 | 是否执行、是否具体审批；技能文本无权改变 |

建议沿用宿主准备 exposure 时已掌握的 `candidate_names` / 部署事实，显式提供 deployable 集合给技能 owner；不要让 list_skills 自行重建一份全注册表。现有 `_tool_routing_candidate_names` 只能作为服务端绑定事实使用，不能接受模型参数或任意外来 snapshot 冒充。新增 context 字段时检查序列化/恢复/子任务路径，旧快照缺事实按明确保守策略处理，不回退全工具。

list/view/系统索引/作者选中技能/工作流自动匹配应使用一致的可用性计算，保持参数和返回值向后兼容。依赖能在部署中提供、只是本批未声明时，技能仍可被发现和读作低信任指导；依赖工具须经下一批声明后才可执行。真正部署禁用的必需依赖继续明确不可用，不能伪装为就绪。

同时审计技能 frontmatter 的“必需依赖”：对话内起草与正典写入是不同环节。不得为了阅读表达指导就要求先获得正文写批准，也不得把所有 requires_tools 删空。保留必要读依赖；可选写入步骤和可替代上下文 reader 按现有正文流程描述，只有证据支持时才调整元数据。

### 3.2 内置资源恢复合同

以固定 SHA `f8145f3cb3780e484b340a8cc25170dfe662af27` 作取回来源，**只提取 skills 路径**，三方比较当前内容；不使用 stash pop/apply 或检出整个旧树。15 个目录为 humanized-chinese-prose、webnovel-corpus、story、story-setup、story-import、story-cover、story-deslop、story-review、story-web-research、story-long-write/analyze/scan、story-short-write/analyze/scan。

逐文件记录来源/当前/最终 SHA256，恢复 SKILL.md、参考、脚本、测试、许可证与分类 sidecar。内容如需为当前接口做调整，记录差异与测试；sidecar 必须绑定最终主文件指纹，不能保留失效旧指纹。webnovel 资源引用与脚本离线 smoke 必须闭环；默认工作流引用的 story-long-write 等不能继续缺失。

分类齐全不等于自动加载全体正文。保留按任务选择与有界索引；技能缺失、被隐藏、部署依赖禁用与未分类应分别说明，不能都压成“0 个技能”。POV 下不可披露的信息继续隐藏。

### 3.3 授权说明合同

从同一份 ToolDefinition + decide_tool_authorization 生成给当前模式/当前部署可见能力的有界摘要；可合并同类原因，但不维护另一套人工高风险工具白名单。

冻结当前三种模式的工具判定矩阵，修前修后逐工具比较：`allowed` / `requires_user_approval` / `reason` 不得变化。说明应区分：

- 日常项目读写与作者明确请求的结构化资料变更；stage 仅为作者要求的候选。
- 高风险确认：当前枚举包括技能管理/安装、命令、自定义关系类型/扩展字段定义、叙事运行、交付生成；**最终条目从实际定义及策略派生，不把本段当运行时白名单**。
- 具体作者确认：正文/章节操作、语义重构、提案采用等，依据真实网关/既有版本绑定合同解释；不能把 high_risk reason 与 author_confirmation reason 混成一项。
- 部署不暴露的能力不能被写成“申请就能执行”；full 也继续服从路径/命令/项目安全边界及 author_action 等实际判定。

预览审批成功后不再问第二次；目标/版本改变按既有流程重新预览是新事实，不算“第二审批”。提示词说明不是凭据，不接受模型自述“用户已批准”。

### 3.4 首批读取与容量合同

优先使用现有规则、多意图证据和 capability 依赖图；首批 fitter 对当前明确只读需求及其必要读依赖优先于无关组，按去重后的真实声明成本拟合。不能仅在 catalog 固定顺序中把一整个大组塞不下就放弃所有必要读取。

如现有组粒度无法表达最小读链，可在唯一 catalog 内拆出有明确 owner 的只读能力，补齐 ID、依赖、唯一归属、schema/manifest 与旧快照兼容测试；不创建隐藏的第二路由器，不把写能力塞入读组。已有请求和旧 manifest 的解释不变。

漏选但能容纳时，在同一作者任务内 request_tool_capabilities → 下一模型批次可用 → 读取 → 回答，作者无需再次输入或批准只读发现。容量确实不足时返回可解释边界并终止无效重试；不能反复请求同一不变集合直到耗尽预算。可以替换无关声明腾空间，但不得丢弃尚未完成的工具、审批或同批调用身份。发现不调用 Jev，不增加第二条模型循环。

## 4. 分阶段施工

每阶段先聚焦 RED，记录原失败，再做最小实现与 GREEN；记录准确测试节点及环境，更新 `docs/implementation/skill-readiness-routing-progress.md` 和 rebuild-progress。

| 阶段 | 交付与退出条件 |
| --- | --- |
| SR00 冻结 | HEAD/dirty、UI/HR/SA 保护摘要、固定 wheel、技能85文件清单、三模式授权矩阵、调用测量基线；建立进度与验收表，AC01–24初始未开始 |
| SR01 资源 | 逐路径恢复15个内置技能及资源/许可证/sidecar；相同输入指纹可复核、引用有效，正文工作流引用不再断链 |
| SR02 资格 | 修技能资格与 batch 声明混淆，覆盖所有入口、禁用/POV/子任务与恢复；以仅四工具的真实宿主请求复现 RED→GREEN |
| SR03 说明 | 保持授权矩阵完全一致，产生与真实政策同步的模式摘要；补新高风险工具变体及author_action反例，不靠静态文案测试 |
| SR04 读取 | 冻结语义不同的读取夹具，先测初始声明/请求次数再改首批拟合；补漏选的下一批续行与容量不足收敛，保留发现/授权合同 |
| SR05 联合验收 | 真实 AgentService/Harness 请求证明正文技能加载、读取首批命中、无二次作者轮次、授权无变化；受影响回归、前端UI/子Agent防回归、离线发布资源门、逐项AC证据 |

### 4.1 SR02 必须先变红的场景

以临时项目 + 全部注册但只在首批声明 list_skills/view_skill/request_tool_capabilities/ask_user_question，调用真正 list_skills/view_skill 与 instructions_for：humanized 应可发现、能读到主文件/指定参考，不能因 read_chapter/write_chapter 尚未声明而消失。随后模型企图同批调用未声明工具必须仍被拒；申请只在下一批生效。

负控制为部署真的禁用必需依赖、子 Agent 的只读工具交集、POV 项目技能隐藏、跨项目/软链资源。不能拿“available_tools=None”或注入全 registry 的 helper 测试替代生产链。

### 4.2 SR04 冻结场景与量化门

在 fixture 明确绑定第三章、范围与人物，且待查关系不在初始 context 中，避免歧义/已有答案让工具需求变成伪指标。冻结至少以下输入及每例预期读链、禁止写工具、输出来源：

| 场景 | 必须证明 |
| --- | --- |
| “帮我查下第三章人物关系”及至少3种语义等价表述 | 能容纳最小读链时首个实际 Provider 请求就声明该链；自动发现申请次数0；无正典/候选副作用；最终来源正确 |
| 查第三章时间顺序/伏笔两例 | 复用任务证据与依赖，不只修“人物关系”关键词 |
| 规则漏选/semantic none/错误推荐 | 同一作者turn内发现并继续；不再向作者索取一次“允许读取”输入；下一批声明更新真实可见 |
| 小窗口但仍可容纳必要读链 | 无关组让位，实际schema成本及完整请求均不超预算；和相同窗口/注册表的修前结果比较 |
| 小窗口连最小读链也放不下 | Provider不收到超窗payload；同一capacity_limited请求不无意义循环；明确失败/限制，不伪造结果 |
| “只查别改”/POV/禁用工具 | 不带入写工具或越权资料，不通过命令/原始文件绕过结构化读取 |

正常窗口与小窗口的具体数值在 SR00 用真实 schema 成本冻结，不依模型品牌猜测。正常窗口首批核心读链完整；可容纳的小窗口也必须成功。报告同时列 **首批工具schema数/估算tokens、总模型请求数、发现申请次数、工具实际执行次数、作者输入次数、审批次数、读写结果**。修复对照必须只改变宿主实现，夹具/注册表/模型窗口/脚本Provider/验收器一致。

不要求一次模型请求就回答所有问题：合法读取/回答本来需要多次请求。优化指标是消掉不必要的发现往返，而不是伪造一次完成。无需发现时没有新增路由模型调用；发现路径不产生Jev调用。脚本Provider证明合同与成本，不证明flash/真实模型效果。

## 5. 验收表 SR-AC01–24

实施方新建 `docs/implementation/skill-readiness-routing-acceptance.md`，每行仅通过/部分/失败/未开始；不得用本表的要求文字充当证据。

| 编号 | 必须证明 |
| --- | --- |
| SR-AC01 | 恢复范围逐文件与固定stash/当前树/最终摘要对账，15个技能及正文工作流引用完整，未整份应用stash |
| SR-AC02 | 主文件/参考/脚本/许可证/sidecar完整，最终指纹匹配；webnovel离线样本脚本通过 |
| SR-AC03 | 四工具首批时humanized仍可发现、加载，系统索引/list/view/作者选中/工作流路径口径一致 |
| SR-AC04 | 正文实际请求经过主技能；明确“去AI味”再读加强参考；普通事实问答不加载不相关正文技能 |
| SR-AC05 | 部署禁用依赖仍明确不可用，不以全registry/None伪装资格，不因读指导授予写权限 |
| SR-AC06 | 同批未声明工具仍拒，发现仅下一批生效；declared不等于author approval |
| SR-AC07 | POV项目技能隐藏、跨项目、路径/软链、资源总量、低信任投影保护保持 |
| SR-AC08 | 子任务只读交集及重启恢复不因新的技能资格上下文扩权；旧缺字段快照处理有证据 |
| SR-AC09 | ask/auto/full逐已注册工具授权矩阵与SR00完全一致 |
| SR-AC10 | 模式说明来自实际策略；新增高风险工具变体自动反映，不用第二份手写白名单 |
| SR-AC11 | 明确区分部署不可用、高风险确认、具体作者确认、日常auto写与候选；现行命令边界不变 |
| SR-AC12 | 单次具体批准恰好执行一次，无第二审批；过期版本必须重新预览，模型自述不能授权 |
| SR-AC13 | 人物关系至少4种表述在可容纳窗口首批即有足够读链，发现申请0，来源及范围正确 |
| SR-AC14 | 时间顺序/伏笔场景同样命中，负向“只查别改”不意外声明/执行写能力 |
| SR-AC15 | 可容纳的小窗口优先必要读链，声明成本与完整请求均合规，非全量预加载 |
| SR-AC16 | 确实放不下时诚实capacity限制，不重复同一申请耗尽预算，不超窗或伪造成功 |
| SR-AC17 | 漏选后在同一turn发现→下一批读取→回答，无第二次作者消息/只读批准，发现不调用Jev |
| SR-AC18 | 规则/决策四策略既有调用计数和回退保持；推荐不改变discoverable全集或批准矩阵 |
| SR-AC19 | 固定夹具的修前/后指标齐全可比，模型请求/发现/实际执行均从真实链路独立计数 |
| SR-AC20 | 生产AgentService经安装Harness的正文和查阅端到端通过，不只helper/拼提示词测试 |
| SR-AC21 | 原R-SA01/02/03及预算真实调用后退出反例持续通过，UI相关源码/必要行为不回退 |
| SR-AC22 | 内置技能从干净安装布局实际可列出并加载；不是仅本机checkout/原stash存在才成功 |
| SR-AC23 | 聚焦/影响/完整门禁按当前node对比冻结基线，未跑与环境阻塞单列；无新增失败 |
| SR-AC24 | 三项修复分别有真实证据收口；不宣称整个HA/性能/真实模型质量通过，UI与未提交成果保存 |

## 6. 验证矩阵与记录

先用下列现有套件建立当前节点级基线，再随新增用例复验；只把运行过的结果写为实测：

```bash
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_agent_skills.py tests/test_agent_tool_skills.py \
  tests/test_agent_rebuild.py tests/test_agent_authorization.py \
  tests/test_tool_access_authorization.py \
  tests/agent_runtime/test_first_batch_recommendation.py \
  tests/agent_runtime/test_tool_discovery.py tests/agent_runtime/test_unified_discovery.py \
  tests/agent_runtime/test_tool_exposure.py tests/agent_runtime/test_tool_routing_catalog.py \
  tests/agent_runtime/test_tool_semantic_router.py tests/agent_runtime/test_agent_tool_router.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-story-subagent-independent-probes.py \
  docs/implementation/reviews/2026-10-18-story-subagent-p1-recheck-probes.py \
  docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser -- browser-tests/agent-runtime.spec.ts browser-tests/capability-status.spec.ts browser-tests/child-runs.spec.ts
.venv/bin/python scripts/ha01_harness_install_proof.py
git diff --check
```

恢复的技能脚本/测试、新增生产链测试与干净安装技能加载门，按实际文件纳入常规收集，不能只留下docs目录的手动探针。现有安装证明脚本只证明Harness时，需另补应用资源的安装布局证明，不能把11/11直接当技能打包通过。

UI恢复后已知前端21个失败（1637 passed/21 failed）与原stash逐名一致，见UI恢复记录；这是前置参考，不是Luna本轮重跑结果。Python历史37失败归因也必须按实际当前树重测/对比，不能直接套旧数字。mutation battery在有读者/测试共享树时禁跑；不在本轮额外启用。

真实Provider/Jev质量canary仍需独立明确授权；本轮用依赖注入的确定性Provider测生产合同。缺凭据/网络写环境阻塞，不冒充真实质量证据。

证据放在 `docs/implementation/skill-readiness-routing/`，包含baseline、固定夹具、宿主/技能/制品摘要、指标对照及验收器；不向既有fixtures原始目录随意加入文件，不记录密钥或真实作者正文。进度/验收/交接与rebuild-progress每阶段更新。

## 7. 完成定义

SR-AC01–24全部有证据才关闭本轮1–3。某一窗口/部署确实无法执行时，保留相应限制与未通过项，不能将技能移除、强制扩权、跳过真实链路或改为“后续优化”后声称完成。最终分别报告技能、授权说明、读取效率、原UI/SA防回归与整体未达门；本方案不自动授权提交、推送、发布、切分支或跨会话发消息。
