# H50 下一步：先收口预算，再完成生产调用链

本文件为当日接续核对依据；作者随后要求合并UI评审，当前完整执行顺序改由[综合计划 HUP-00–19](../superpowers/plans/2026-11-01-harness-ui-production-completion-deepseek-plan.md)与[新交接指令](harness-ui-production-completion-deepseek-handoff.md)承接。原H50合同与本文件的独立反例结论保留。

日期：2026-11-01（Asia/Shanghai）。状态：接续安排，待DeepSeek实施；本文件不替代[原H50方案](../superpowers/plans/2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md)或缩减54项验收。它把剩余工作按可独立复验的交付批次排序。

当前判断：基础0.5.0a1升版及M1已有聚焦证据；M2尚未完成。不要重做升版、推翻已修退款/取消/去重，也不要把继续增加辅助模块或单测数字当作生产接入。

## 本轮重新核对

2026-11-01实际运行：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py
```

结果 **2 failed（0.22s）**、vaultguard clean，仍为原两项：max_bytes=10返回12字节且自行提高自报budget；max_tokens=40在optional先于required时最终估算56。没有新增反例，没有改生产代码或测试。前两轮8个反例转绿及H50/兼容组通过数仍归属10月31日，本轮没有重新认证那些套件。

调用关系复核：`backend/agent_runtime/plan_executor.py#execute_ready_steps` 仍没有生产调用者；`run_step_with_manifest` 仅有定义及测试内使用；`TypedDispatchMeter`没有backend生产构造注入。现有 `backend/agent_task_host.py#AgentTaskHost.schedule_turn` 已承担普通回合调度/取消，不能另启一套worker绕过它的执行约束。接续实施先准确盘点这个宿主与持久claim的衔接，进程内tasks字典不是跨进程执行权。

## 第一批：关闭两个已知预算问题

交付范围只覆盖[第三次复验](reviews/2026-10-31-h50-third-review.md)的RRR-H50-04A/B，不再改写上限定义。

- 显式max_bytes是不可自行提高的调用方限制，同时受manifest上限约束。required加分隔符放不下就派发前拒绝；可选材料不够则舍弃。返回的budget字段不能代替原始入参。
- optional选择时预留后面所有required的token，并用最终实际渲染文本再次核验max_tokens。使用当前统一估计器，不逐段相加冒充最终估算，也不提高调用方额度。
- 移除或修正实施方新增的“required可以超过max_bytes而放行”测试合同；保留required不截断及不够则拒绝的原约束。

**退出门**：三份独立反例共10条同时通过，H50专项与相关上下文预算回归通过；留原始RED/GREEN，不修改独立反例让其迎合新语义。

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py
```

第一批完成后继续第二批，不再以“反例全部转绿”结束整个H50。

## 第二批：完成一个真实宿主执行闭环（当前主任务）

目标场景固定为同一项目/会话的三步链：**读取作者选定资料 → 生成待审提纲或草稿 → 核对来源及结构**。输出仍为作者可查看的非正典产物，采用正文另走现有具体预览批准。阶段验收只认证执行、结构和来源，不认证文学质量。

需要连通的生产路径：

```text
真实项目/会话入口
  → draft/review → 作者批准当前revision
  → 受限Plan driver读取ready → 同事务claim/binding/Task/INITIAL/fence
  → 现有Agent执行槽和CoreHarness
      → 实际冻结部署/权限guard
      → 该Task/Run的typed budget注入及派发后证据
      → 服务端Step资料解析/recheck
      → 当前ContextController和最终Provider payload预算
      → 当前工具网关/operation账本
  → 持久Run/Task/产物/manifest请求关联
  → EvidenceSnapshot/只读verifier → accepted
  → 后继Step准入 → Plan最终核验
```

实施规则：

1. 用薄的生产Plan driver协调现有服务、控制库和执行槽；不让HTTP端点直接调用测试中的run_one闭包，也不旁开裸Core loop替代CoreHarness。独立helper若与现有pipeline重复，应委托/归并，不保留双权威路径。
2. 已有后端候选/批准API可复用；补齐生产触发、状态读取和恢复调用者。普通对话继续可独立运行，Plan明确选择后才进入这条路径。服务器解析身份/配置，浏览器与模型不能自选Provider或扩大权限。
3. 实际实例化并注入typed预算、execution guard和Step上下文。`__init__`新增可选参数、测试直接注入或文档标记能力，均不算生产生效。
4. Step上下文经现有ContextController与Provider最终payload gate，复用 `backend/agent_context_policy.py#ContextPolicy.trigger_threshold`。完整system、工具声明、消息、输出预留共用请求预算；manifest/rendered digest在发送前持久关联；原始transcript保留。
5. 用当前宿主产物存储保留可读提纲/草稿和来源，不能只存final_text_digest而让作者读不到生成内容。Run终态、Task状态、验收、Timeline事实分别有明确owner，不凭模型结束语判完成。
6. Task completed但尚未accepted，后继必须等待。证据缺失、版本变化、未知操作和超时不解锁，失败/取消不得被helper改成completed。阶段结果与原具体工具审批不能混淆。
7. 先补必要恢复门：重复批准/调度零重复执行；真实子进程在Run提交后Task结算前退出，重新打开服务后沿用原身份收敛；迟到worker被fence拒绝；暂停/撤权后不能新派发。其余完整故障矩阵在第四批继续，不在此阶段开启真实作者库。

**退出门必须从真实宿主入口进入**：

- TestClient/服务生产构造创建并批准计划，通过现有driver运行三步；测试只替换Provider传输/资料，不自己手工调用claim、complete_task、accept_step代替产品接线。
- 注入scripted provider，记录真正模型/工具入口次数，与持久预算、manifest、产物和状态对账；测试代码不给生产构造额外塞一个线上没有的meter。
- 实际Provider转换/body可观测；required不丢，项目/POV/故事时点生效，超预算零派发。
- 预算只够前一步时，后继零模型/工具调用；等待审批、inconclusive、cancel、unknown与正常成功有不同持久状态。
- 正常三步链和至少一个实际进程恢复案例通过后，才能称“Plan后端生产链接通”。不能直接宣布M2全部完成。

## 第三批：接通现有对话界面的作者操作

复用真实第二批API和DTO，在现有对话/Timeline提供候选审阅、revision批准、步骤进度、暂停/恢复/取消、产物/来源查看与待验收/unknown说明；重规划/允许的retry按原合同实现。不是另建管理控制台。

以真实后端的browser测试验证：作者批准才开始、刷新重读不重复调度、项目切换不串状态、失败/证据不足不显示完成、结果可读、预算覆盖与上下文占用不混用。独立组件mock测试仅作补充。保留当前未提交前端改动，增量接入；不把“有用户改动”解释为禁止实现。

**退出门**：至少一个正常作者闭环与暂停/刷新/失败分支经生产构建+浏览器通过；typecheck/test/build/browser分别给出当次结果及既有失败对照。

## 第四批：补齐原范围并做整体验收

下列原H50范围仍必须完成，不能因三步闭环通过而移出54项验收：

- H50-05/06：MCP与Skills实际扩展装配、owned/borrowed生命周期、冻结部署与真实派发后的撤权/范围复核。
- H50-07/08：child grant及原根预算迁移/唯一权威，摘要/决策/Provider retry/工具入口的实际计量；不双扣、不因重规划或恢复刷新额度。
- H50-12：临时stdio/loopback远端写后receipt前崩溃、A已结算/B未知/C未发、receipt与预算结算、双进程恢复/取消/outbox重投、重规划静止边界。使用临时服务和scripted provider，无需真实付费模型或作者现有MCP。
- H50-14：绑定/Task/预算/未知操作等现存事实的备份恢复删除，格式拒绝/回退边界、base/extra树外安装、桌面sidecar和支持平台、性能与全库回归。

**退出门**：按原54项逐条核对当前实现，不改弱AC。功能完成、平台发布就绪、真实性能和真实模型质量分别下结论，未验项与环境阻塞保留实情。

## 可直接交给DeepSeek的本轮指令

> 请接续H50，先读本文件和原方案。今天独立复跑两个预算反例仍失败：先保持显式max_bytes硬上限，修复optional未给后置required预留token，使三份原独立反例共10条全部通过。不要通过提高自报budget或改弱测试让它转绿。
>
> 随后把主任务切到R05生产闭环：基于现有AgentService/执行槽/CoreHarness和同库控制存储，接通批准Plan→原子准入→真实guard/typed预算/Step上下文→模型工具→持久产物与结果→证据验收→后继步骤。实现一个从真实宿主入口进入的“读选定资料→待审提纲/草稿→核对”三步链，测试只替换传输，不手工调用底层方法冒充生产。补重复调度、暂停/预算不足和Run提交后Task结算前实际进程退出的验证。
>
> 后端链通过后接现有对话UI，再完成扩展/child grant/辅助计量/完整故障及安装生命周期门；这些仍属原54项验收。每批先RED再实现GREEN，记录真实调用者与完整命令。不要再以“独立helper与单测通过”宣告M2完成，不重做已完成升版。保留用户已有改动，不迁移真实vault、不调用付费模型或作者MCP、不重启作者服务、不提交推送。公开API或原子性若确有缺口，给最小复现和明确受阻项，其余可做项继续。

## 本轮交付边界

本轮只核对当前失败、调用关系并编排接续工作；未实施上述批次。原方案保持权威，本文件仅明确当前下一步，历史回归数不自动认证新路径。
