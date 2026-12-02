# HUP-02 / AC05 原反例纠正与续做决定

日期：2026-11-02（Asia/Shanghai）。本轮核对原文、归档、生产实现和H50合同，独立重跑聚焦用例，**仅修改一条审查反例与相关文档，未修改生产实现或H50回归测试**。

## 决定：选1，但采用精确断言

该 separator 原反例由本次审查方此前编写，错误地把“必须返回渲染结果”作为隐含条件，漏掉合法且必需的预算拒绝路径。此前同时要求“原字节不变、全部转绿”确实无法满足；本轮明确更正这个测试要求。产品合同不变：**显式max_bytes是硬上限，required不能截断或丢弃，不够就派发前拒绝。**

不采用“允许12字节突破10字节上限”，也不将可修正的测试错误永久豁免为9/10。此前简单 `except StepContextRefused: return` 也不够严格：错误原因导致的任意拒绝同样会转绿，而且“全部请求都拒绝”的错误实现无法被识别。

## 原始字节与独立复现

当前原反例与归档副本在修改前逐字节相等，SHA256：

`fda6253bbb3eda8b9ac83cfdf64b5a30616f5e16f2bea53e476e16337bd83841`

归档继续保留原样：`docs/implementation/evidence/hup/02-render-cap/2026-10-31-h50-recheck-probes.original.py`。

RED命令：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py \
  tests/test_h50_review_regressions.py::test_render_budget_counts_separator_bytes
```

本轮结果：**1 failed / 10 passed，9.13s，vaultguard clean**。失败仅为原separator反例；同一实现的H50 separator合同通过。原反例本身只比较byte_length与实现自报budget，未比较调用者的10字节上限，确实不足以守住原合同。

## 唯一测试修订

位置：`docs/implementation/reviews/2026-10-31-h50-recheck-probes.py#test_render_budget_counts_separators_between_required_materials`。

- 保留两条required材料A/B的相同输入。
- max_bytes=10：必须抛StepContextRefused，且reason_code精确为 `required_material_render_total_exceeded`；无异常或错误拒绝码都失败。
- max_bytes=12：必须成功，文本逐字节等于 `[a]\nA\n\n[b]\nB`，UTF-8实际字节数为12，自报预算和请求预算均为12。截断、漏材料、抬高预算、无条件拒绝都不能通过。
- 其余退款/去重等原反例不变，原始归档不变；H50正式回归文件和生产step_execution文件字节不变。
- 本次修订作为AC05的**明确、局部合同测试更正**写入实施计划和验收。其他原反例仍不得擅自改弱。

变更补丁与字节核对见 [证据目录](../evidence/hup/02-render-cap/)。

## GREEN与范围

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py \
  tests/test_h50_review_regressions.py
```

本轮结果：**38 passed，2.05s，vaultguard clean**，包括修订后的原10反例及28条H50 review regression。本轮未重跑完整Python、前端或浏览器，不能沿用“39/40”统计推导整体完成。AC05测试合同冲突可以解除，其余已验证声明仍以各自实际边界独立复核。

## 继续AC51/54，不以本条解除代替整体验收

- 继续核对390px阅读区126px问题：量稳定布局与内部矩形，区分动画采样和持久挤压；稳定后仍只有126px则修复。
- 首页空态距底281px不能单独证明缺陷：当前首页包含品牌/起步卡片/活动区，并非任务态贴底布局。按现行产品要求判断可见性、重排和主要动作，再修真实问题或明确更新过时布局断言，禁止只为数字凑绿。
- 相同测试名在旧失败清单出现，只证明曾失败；仍需同源失败签名/栈/状态或最小反例判断是否同因，不以同名自动认定无回归。
- 原H50 AC51/54仍按部分通过及实际失败/未跑项记录；不得把补充AC05通过写成整个M2/UI/发布完成。

可给DeepSeek：本条已由审查方亲自修订并定向验证，不必再次询问1或3。保留本决定、原字节和精确断言，按既定范围继续AC51/布局与其余未完项。实际 `/goal-resume` 由用户在其目标会话操作；本轮没有修改目标系统状态、依赖、真实vault、作者服务或提交推送。
