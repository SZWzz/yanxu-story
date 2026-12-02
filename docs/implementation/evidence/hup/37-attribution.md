# AC37：失败逐 node 归因（2026-11-02）

HUP-18 全量 Python 门（5250 passed / 41 failed / 19 skipped）中的 41 个失败，此前只能记
“已观察、归因未完成”，因为**实施前**（HUP-01 之前）的工作树没有可恢复字节。本轮用
[可恢复快照](snapshots/README.md)（`e41bbed` = 2026-11-01 检查点工作树 + untracked tar）做
逐 node 对照：它晚于 HUP-01–13，因此能回答“本轮是否引入”，不能回答“HUP-01 之前是否存在”。

## 方法

```sh
# 快照树（/tmp/hup-baseline = e41bbed + untracked tar 549 文件）
cd /tmp/hup-baseline
PYTHONPATH=tests:. <REPO>/.venv/bin/python -m pytest -q \
  --tb=line $(cat /tmp/hup-full-final-failures.txt)
# 38 failed, 2 passed, 1 skipped

# 当前树，同一批 node、同一解释器
cd <REPO>
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard --tb=line \
  $(cat /tmp/hup-full-final-failures.txt)
# 40 failed, 1 passed
```

## 结果

| 分类 | 数量 | node |
| --- | --- | --- |
| 两树同失败（检查点已存在，本轮未引入） | 38 | 见 `/tmp/hup-full-final-failures.txt` 除下列 3 条 |
| 仅在当前树失败（fixture 原文件存在时才跑） | 2 | `test_commit_fixture_integrity.py::test_the_transform_is_deterministic_from_the_originals`、`…::test_the_provenance_fallback_rejects_a_wrong_original_digest` |
| 当前通过 / 快照 skip（非回归） | 1 | `test_agent_tool_contracts.py::test_agent_tool_contracts_are_shared_with_the_compatibility_facade` |

38 个共同失败的断言在两边一致（抽查：`test_032_branding` 的 `VERSION 0.6.0a1 != 0.6.0`、
品牌色 `#70868B != #2563EB`；`test_agent_rebuild` / `test_agent_workflows` / `test_agent_planning`
四节点在广域回归里也重复出现，原因相同）。结论：**本轮（AC31/32、AC20/21/22、AC30/38 相关改动）
没有新增这 38 个失败。**

## 2 个 fixture 节点的真实原因（未修，如实登记）

`test_the_transform_is_deterministic_from_the_originals`：

```
p01-perf/20260922-013041-project-venv.json：重新变换的结果与落盘不符
{'interpreter': '<REPO>/.venv/bin/python'} !=
{'interpreter': '<REPO>/.venv/bin/python'}
```

即**已提交的 cleaned fixture 里残留了绝对机器路径**（应为 `<REPO>`）。快照树没有
`docs/implementation/fixtures/` 原文件，这两个节点因此空过；当前树有原文件，才暴露该缺陷。
它与本轮改动无关，但确属仓库真实缺陷；修复需要改 `fixtures-for-commit` 与
`tests/test_commit_fixture_integrity.py#PINNED_CLEANED_SHA256` 的钉住摘要，属于证据重生成，
本轮未擅自改。

第二个节点是同一缺陷的下游：子进程里的 `test_history_codec` fixture 校验失败，导致
`original_sha256` 没有出现在输出里。

## 最终门（2026-11-02）

本文件落笔后的最终全量：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  --deselect tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility
# 5277 passed / 40 failed / 19 skipped / 0 deselected，550.28s（docs/implementation/evidence/hup/18-gates/python-full-final-nodeselect.log）
```

40 = 本文的 41 条已知失败减去 `test_agent_tool_contracts.py::test_agent_tool_contracts_are_shared_with_the_compatibility_facade`
（本轮已修）；与 41 条逐 node 比对无新增。`test_agent_skills.py` 的挂起 node 是它自身 stub 调度后的等待
（HUP-18 已记录），按既有 v3 口径 deselected；其余 skills 节点照常跑。

## 追加：pre-implementation HEAD 对照（2026-11-02）

见 [37-head-attribution.md](37-head-attribution.md)：HEAD `d36fc83` 的 38 个 node 中 32 失败、5 通过、
1 skip；5 条通过是因为未提交的 0.6.0a1 发布/品牌资产差异，1 条是 fixture 绝对路径缺陷，
2 条是后来新增/改名的 node。40 个当前失败均有明确归因，未发现无法归因的运行时回归。

## 边界

- 不能把本表读成“实施前就失败”：快照是 2026-11-01 检查点（HUP-01–13 之后）。真正实施前的字节
  已不可恢复（HUP-00 只有 sha256 清单），这一限制继续如实保留。
- 前端 21 个失败仍与基线同集；浏览器最终全量 **232/21/2**（`18-gates/browser-full-final6.log`，21 条逐 node 见 `51-browser-disposition.md`），本轮新/受影响 7 spec 全绿。
- 失败没有被删除、放宽或 deselect；本表只做归因。
