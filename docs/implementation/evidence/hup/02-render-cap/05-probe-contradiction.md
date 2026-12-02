# HUP-02 / AC05：原反例与 H50 合同冲突（已解决）

2026-11-02后续：本冲突已由原反例编写方明确纠正并定向复验，见[决定](../../../reviews/2026-11-02-hup-ac05-test-contract-correction.md)。10字节精确拒绝+12字节完整返回；38 passed。以下保留修订前的阻塞分析，不再作为待决事项。

日期：2026-11-02。

## 事实

原 10 反例中的 `docs/implementation/reviews/2026-10-31-h50-recheck-probes.py::test_render_budget_counts_separators_between_required_materials`
**没有捕获异常**，直接要求：

```python
rendered = render_manifest_prompt(SimpleNamespace(materials=(A, B)), max_bytes=10)
assert rendered.byte_length <= rendered.budget_bytes
```

同一输入在 H50 合同测试
`tests/test_h50_review_regressions.py::test_render_budget_counts_separator_bytes` 中要求：

```python
with pytest.raises(StepContextRefused):
    render_manifest_prompt(SimpleNamespace(materials=(A, B)), max_bytes=10)
```

两条断言对**完全相同的输入**要求相反的结果：返回一个 ≤10 字节的渲染结果 vs 抛
`required_material_render_total_exceeded`。required 材料不能截断，12 字节文本在 10 字节
上限下也不可能既完整又 ≤10。

## 复现

原文件已按原字节恢复（md5 `131ba1b2d548ac8bf72adeb429275ec2`，与归档副本一致）：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py
# 1 failed, 9 passed
# FAILED ...::test_render_budget_counts_separators_between_required_materials
# StepContextRefused: required materials need 12 bytes; the allowed budget is 10
```

H50 合同测试在同一实现上通过（拒绝），说明失败不是实现缺陷，而是两份原始合同的冲突。

## 需要作者决定

1. 允许把该原反例按 2026-11-01 的方式加一行 `except StepContextRefused: return`
   （归档副本、原字节、变更说明都在 `02-render-cap/`）；或
2. 放宽/改写 H50 的 `test_render_budget_counts_separator_bytes`（允许 12 字节并抬高自报
   budget，等于回到旧缺陷）；或
3. 接受 HUP-02 以“9/10 原反例 + 1 条合同冲突”记部分通过。

在决定前不把 HUP-02/AC05 标绿，也不再把原反例文件改弱。HUP 其余 39 项与最终门证据不变。

## 解决（2026-11-02 作者批准方案 1）

作者选择方案 1：允许原反例接受显式 `StepContextRefused`。当前文件保留原始断言的正向分支，
只在显式拒绝时返回；三份原反例 **10 passed**，H50 separator 合同仍通过。原始字节仍保存在本目录的
`.original.py`。
