# K 计划实施审查（2026-09-28）

审查基准：`b70cbcc`（Complete K story knowledge and context plan）。结论：发现五项可复现的上下文契约缺陷；现有 K01–K10 通过记录不能证明这些场景已闭合。此为范围有限的代码审查，不是整个仓库无其他缺陷的保证。

本轮未改运行时代码。复现仅用临时合成 vault，不启动 Provider、不读真实稿件、不执行 mutation battery。

## 发现

### KR-01 / P1：人物误解没有投影进模型输入，反而发送正典真相

位置：`backend/context_prep.py#_apply_scope`；`backend/story_state.py#record_scope`。

`record_scope` 正确返回 `epistemic=misbelieved` 和 `believed_content`，但打包层仅使用 excluded 集合决定去留，allowed 记录原文不变。复现中正典为“灯标被移走”，人物误解为“灯标从未移动”；最终 `model_input` 包含正典，没有人物信念，也没有误解标注。K04 的存储/判定单测不能代替 K05/K06 的最终输入判据。

建议：打包前消费允许记录的完整认知判定，POV 材料使用该人物的信念投影及不确定标签；不把不允许该人物知道的真相、标题或摘要顺带发送。工具补查与历史也复用同一投影。

### KR-02 / P1：故事位置与读者披露位置在上下文入口被合并

位置：`backend/context_prep.py#prepare_task_context`、`backend/context_prep.py#_apply_scope`、`backend/context_prep.py#_clip_embedded_records`。

store 接受两个独立位置，但准备服务只接受 `story_position_id`，调用范围判定时将它同时传给 `at_position_id` 和 `reader_position_id`。复现：人物在过去已知某事实，读者至第20章已获披露，此时写过去的插叙；store 分别传两位置时 allowed，但上下文服务按过去位置判披露，错误剔除该事实。接口没有表达该场景的办法；反向配置也可能误放行。

建议：请求、预览、会话快照、工具、指纹与失效判断全链路分别传递故事位置和读者位置，不通过改一个共同参数凑结果。此为 K04–K06 三轴分离契约缺口，不只是界面文字/OPEN-018 的展示口径。

### KR-03 / P1：预览既漏检知识修订，也没有绑定到发送请求

位置：`backend/context_prep.py#check_preview`；`frontend/src/features/agent/Composer.tsx` 的 `contextKeyFor`；`frontend/src/state/agent.ts` 的 `submit`；`backend/agent_tools.py` 的运行时上下文准备入口。

实测：准备含某 fact 的上下文后，以有效 CAS 更新该 fact，`check_preview` 仍返回 `action=use`、`drifted=false`。函数只检查 chapter 前缀项，忽略 fact 等依赖；全仓搜索也显示该函数只有测试调用，未接生产路径。

静态调用链核对：Composer 的预览有效性 key 不含知识修订；发送请求只携带 source IDs 等选项，没有预览工件 ID/指纹；Agent 准备面重新调用 `build_context`。因此“界面仍显示原预览，实际生成使用后来资料”的变化没有绑定校验与变化提示。此轮未启动浏览器复现该并发界面场景，helper 漏检已有运行证据。

建议：以服务端准备工件和依赖指纹绑定发送；依赖改变时重建并反馈变化。检查全部相关版本，不能只补 helper 而仍不接线。

### KR-04 / P1：明确 POV 请求缺少视角人物时扩大为作者范围

位置：`backend/context_prep.py#resolve_reader`。

这是上一轮静态评估已指出、本轮证实仍存在的问题。无 `pov_entity_id` 的章节发 `purpose=pov_generation` 请求，函数返回 `author_view`；最终模型输入包含没有任何人物认知许可的正典秘密。coverage gap 记录存在，但不会撤掉已经入包的秘密。

建议：明确 POV 请求缺少关键视角时返回需补齐状态，或仅使用可确定安全的现场资料；作者/全知范围须明确选择，不能由缺值触发扩大。这里的失败断言依据 K 计划 §4.3 的边界；现有测试保留这一回退行为，所以也需修正旧测试口径。

### KR-05 / P2：同一正文经 chapter 与 note 两路重复占预算

位置：`backend/context_prep.py#_from_discovered`、`backend/context_prep.py#_current_text_candidates`、`backend/context_prep.py#_dedupe`。

发现通道使用 `dedupe_key=source_id`，当前场景窗口使用 `path@revision`；相同文档的 note 与 chapter 键不同。复现仅有一篇短章，完整正文在最终 `model_input` 中出现两次，分别挂在 chapter 和 note 下。不能把“来源 ID 不同”视为“材料不重叠”。

建议：统一文档身份、revision 和片段范围，识别包含/重叠片段并合并溯源；保持章节契约与正文这两种不同语义内容分开。长章局部重叠也需判据。

## 验证

现有相关测试：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_context_prep_service.py tests/test_context_prep_fixture.py tests/test_agent_context_scope.py tests/test_story_cognition_scope.py tests/test_story_revision_contract.py tests/test_story_events_and_threads.py tests/test_story_history_gates.py tests/test_k10_acceptance_fixture.py --tb=short
```

结果：80 passed，1 条 Starlette/AnyIO 弃用警告；vaultguard clean。

复现脚本：[k-plan-review-repro-20260928.py](k-plan-review-repro-20260928.py)。断言表达应有行为，当前预期 RED，未用 xfail 隐藏缺口：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/k-plan-review-repro-20260928.py --tb=short
```

结果：5 failed；vaultguard clean。每项失败分别对应上述五项；第三个测试对应 KR-04，第四个对应 KR-02。

未重跑全量 Python、前端/浏览器全量门或真实 Provider；既有 K10 的全绿数字是历史证据，不是本轮结果。建议修复后重开 K04/K05/K06 的上述出口及 K07/K08 的预览契约复核，再补 K10 最终输入场景门。

## 修复复核（2026-09-28）

后续实施已逐项处理 KR-01 至 KR-05，并把结论与验证追加在本节；上面的审查读数和 RED 复现保留为历史事实。

- KR-01：打包候选、直接事实/关系/故事线读取和结构化工具历史都使用同一人物信念投影；没有可验证信念时失败关闭。自由文本备注留到工具网关边界剥离，作者侧仍保留被剥离路径与长度审计。
- KR-02：上下文准备、嵌入正典块过滤、上下文指纹、Agent 预览/发送、运行时工具和 Composer 分别传递故事发生时点与读者披露位置。Composer 提供独立选择器。
- KR-03：新增按当前 Provider 预算生成的 Agent context-preview endpoint；浏览器把 preparation ID 与 fingerprint 随发送提交。接受请求和领取运行时都会重建并比对全部依赖，漂移返回类型化 stale 冲突；模型工具复用通过校验的同一 bundle。未显式展示预览的 API/旧调用在运行时建立新快照，避免将内部记忆正常更新误报为作者预览冲突。
- KR-04：POV 缺失时上下文仅含作者请求、当前安全场景与选段；需要故事范围的直接读工具拒绝无视角请求，项目自由文本默认不入模型，预览报告 POV 缺口。作者范围只接受显式 `scope=author`。
- KR-05：候选按文档身份、修订和字符范围去重；局部重叠前逐字节验证，只发未覆盖切片并合并来源理由。另加局部重叠预算判据，断言全文输出一次。

验证命令与结果（macOS，项目 Python 3.12）：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_agent_context_binding.py tests/test_agent_contracts.py \
  tests/test_agent_tool_scope.py tests/test_agent_history_scope.py tests/test_agent_memory.py \
  tests/test_agent_rebuild.py tests/test_agent_context_scope.py tests/test_agent_context_budget.py \
  tests/test_context_prep_service.py tests/test_context_prep_fixture.py \
  tests/test_story_cognition_scope.py tests/test_story_cognition_api.py \
  tests/test_backend_bootstrap.py docs/implementation/k-plan-review-repro-20260928.py --tb=short
```

**249 passed**，vaultguard clean；1 条 Starlette/AnyIO 弃用警告。报告形成时复现脚本有 5 项，对应 5 个发现；修复期间又加入 POV 过滤旁路判据，当前脚本单跑为 **6 passed**。

```sh
npm --prefix frontend test -- --run src/services/agent.test.ts src/services/story.test.ts \
  src/state/agent.test.ts src/features/agent/Composer.test.tsx
npm --prefix frontend run typecheck
.venv/bin/python -m py_compile backend/agent_memory.py backend/agent_service.py backend/agent_tools.py \
  backend/context_builder.py backend/context_prep.py backend/main.py backend/scope_projection.py
git diff --check
```

前端聚焦测试 **106 passed**；TypeScript、Python 编译和差异空白检查通过。`docs_anchor_check.py` 最终退出码 0：2,800 个锚点中 1,939 OK、769 无从判断、40 upstream 未 vendored、52 duplicate-symbol，未发现文件缺失、行号漂移或符号错误。无从判断及不可核对分区不计为通过。首次检查发现的两条历史行号引用已改为符号锚点。

未运行全量 Python/前端/浏览器套件、真实 Provider canary 或 mutation battery；这些未用本次聚焦证据冒充通过。范围内五项缺陷与新加入的 Composer stale-preview 判据均有运行证据，K01–K10 历史验收行保持原样。
