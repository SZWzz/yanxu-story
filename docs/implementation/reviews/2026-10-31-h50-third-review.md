# H50 第三次独立复验：退款漏口已修，渲染上限仍有两处问题

日期：2026-10-31（Asia/Shanghai）。输入：当前工作树、第二次复验及实施方追加修复。仅复核，不修改生产代码或已有反例。

## 当前结论

原始5个反例与第二轮3个反例共 **8 passed**。退款证据已改为三态，空日志不再证明未派发，持久entered不能被False回调覆盖，证据矛盾保持unknown；相关release helper也已调整。第二轮的退款缺陷可以按本轮覆盖范围关闭。

但渲染层不能整体关闭：分隔符现在确已计费，却通过提高调用方预算让旧反例通过；本轮新增的token选择逻辑也未给后置required预留token。两个新增独立反例均失败。R05生产装配、统一请求预算与作者界面仍未完成，M2结论保持未验收。

## RRR-H50-04A [P2] max_bytes被重新解释为可提高的软预算

位置：`backend/agent_runtime/step_execution.py#render_manifest_prompt`，当前321行的有效预算计算；相关 `_hard_ceiling` 将真正限制改从manifest或默认值取得。

上轮明确要求“调用方预算10、最终文本12应拒绝”。当前修复虽然把分隔符纳入required_cost，却执行：

```python
budget = min(hard_ceiling, max(requested_budget, required_cost))
```

所以原例仍返回12字节，只是把 `budget_bytes` 从10改成12，并记录 `requested_budget_bytes=10` / `budget_lifted_for_required=True`。旧反例只比较实际文本与函数返回的budget字段，这使它转绿，但没有证明原先传入的上限得到遵守。

当前代码注释把max_bytes重新定义为软“请求预算”，不等于原合同已获满足。报告扩容事实也不等于获得提高调用方容量的执行权；若上层把剩余请求容量10传入，12字节仍然超限。没有看到原方案把该显式参数改为可扩容提示的范围调整。

修复要求：保留显式max_bytes作为调用方硬上限，required完整放不下应拒绝；同时受manifest上限约束。若确需另设optional软目标，请用独立且含义明确的参数，不能靠改返回值扩大原上限。测试必须独立比较原始调用参数，不只比较两个实现自产字段。

新增node：`test_explicit_max_bytes_cannot_be_increased_by_the_renderer`。实测：caller_max_bytes=10，actual=12，reported_budget=12。

## RRR-H50-04B [P2] 后置required的token未纳入optional取舍

位置：同函数当前339–342行，token判断仅估算已保留前缀加当前optional的candidate；remaining_required只在字节计费中预留，末尾也没有对最终token估算再检查。

反例按顺序提供100个A的optional和100个B的required。两条单独均不超过40估算tokens，字节预算1000足够；函数先保留optional，再无条件追加required，最终同一宿主估计器量出 **56 > max_tokens=40**，两条仍均为kept。

这不是模型tokenizer差异：调用方、实现与反例使用相同的 `estimate_context_tokens`。它也不是旧材料静默裁剪的重复指控，而是此次修复新增max_tokens分支的缺陷。

修复要求：optional准入时测量含所有待保留required和分隔符的确切最终候选，给required预留token；返回前独立检查最终估算不超过传入max_tokens。required本身可容纳时，应先舍弃optional；required本身超限才拒绝，不能提高token预算。

新增node：`test_optional_material_cannot_consume_tokens_reserved_for_later_required_material`。实测：max_tokens=40，最终estimated_tokens=56，optional/required均kept。

## 当次验证与范围

| 检查 | 结果 |
| --- | --- |
| 原始及第二轮独立反例（两个文件，未改） | 8 passed，0.88s |
| tests中全部35个H50文件 | 137 passed，10.97s |
| 原Core/制品/守卫/宿主合同/bootstrap组 | 267 passed，9.72s |
| 新增显式byte/token上限反例 | 2 failed，0.11s |

以上均启用vaultguard且clean；通过组各有一条Starlette/AnyIO废弃警告。不把实施方的全量结果记作独立通过。本轮未复跑全量Python、前端、浏览器、安装、性能或真实模型。

复跑新增反例：[2026-10-31-h50-budget-cap-probes.py](2026-10-31-h50-budget-cap-probes.py)：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py
```

复跑原8反例：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py
```

R05调用关系复核：生产backend仍没有TypedDispatchMeter注入或Plan执行helper的调用者；frontend没有消费新agent/plans的服务/组件。本次可以保留退款修复、旧错误终态/去重及资料不裁剪的进展，仍需关闭上述两个渲染合同问题，再继续原方案的生产接线。不要把辅助函数有参数或测试直接注入时通过，写作新能力已进入作者产品路径。

本轮新增两条显式复跑反例与复核记录，未改生产代码、原反例、依赖、作者vault或服务，不调用真实Provider/MCP，不提交推送。
