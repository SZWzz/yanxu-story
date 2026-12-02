# HUP-01 / HUP-02 证据（2026-11-01）

## HUP-01 跨工作面未保存输入保护（UI-01，AC03–04）

### RED（先写真实浏览器测试）

新增 `frontend/browser-tests/material-navigation-guard.spec.ts`（真后端 + 真 `frontend/dist` + 临时 vault），
在未改动生产代码时 5/5 失败（`red-browser.log`）：改简介 → 点左栏图谱，没有任何确认，资料面直接卸载。

### 实现（单一协调器，不新增每个按钮的私有确认）

| 文件 | 改动 |
| --- | --- |
| `frontend/src/features/story/material-editing/materialEditCoordinator.ts` | 新增 `switch-workspace` 离开原因与 `hasDirtyActiveSection()`；四档选择仍是原来的 `requestLeave`/`applyLeaveChoice` |
| `frontend/src/features/story/material-editing/MaterialLeaveDialog.tsx` | `switch-workspace` 文案：“要离开故事资料面。” |
| `frontend/src/shell/ProjectShell.tsx` | 导航统一走 `withMaterialGuard`/`leaveMaterials`：工作面切换、首页、选任务、新建任务、文稿全屏、切项目；干净路径保持同步，脏路径先问；连点只问一次；等待期间项目已换则本次导航作废 |
| `frontend/src/features/story/StoryPanel.tsx` | 内部切资料/关详情复用同一个 `hasDirtyActiveSection()` 判据 |
| `docs/implementation/reviews/2026-10-31-h50-recheck-probes.py` | 见 HUP-02 的合同更正说明 |

### GREEN（当次实测）

```sh
npm --prefix frontend run build                       # exit 0
npm --prefix frontend run test:browser -- \
  material-navigation-guard.spec.ts material-acceptance.spec.ts
# 11 passed（新增 7 + 既有资料跨面 4 中的 6 个），19.3s
npx --prefix frontend vitest run --root frontend \
  src/features/story/material-editing src/shell/ProjectShell.test.tsx \
  src/features/story/StoryPanel.test.tsx src/features/story/material-fields
# 10 files / 190 passed
```

七条真实路径（`green-browser.log`）：

1. 图谱：取消留在原编辑区；保留草稿离开后返回，简介仍是未保存正文。
2. 蓝图：保存并离开写入服务端，刷新后仍是保存值。
3. 图谱：放弃修改回到服务端值；编辑区干净时离开不再弹确认。
4. 保存请求被中断（`route.abort`）：不离开，正文仍在编辑区。
5. 首页、文稿入口都会先问；取消后仍停在故事资料面。
6. 档案区（人物设定“性别”）同样受保护；连点两次只有一张对话框。
7. 切项目：先问资料面，取消后仍留在原项目与原编辑区。

未覆盖（如实记录）：扩展属性区与简介/档案共用同一个 `useMaterialEditSection` 协调器，
其单元级四档选择已有既有测试；本轮未单独写扩展属性的浏览器用例。任务选择入口已接入同一
guard，但未单独构造“已有其他任务”的浏览器用例（图谱/蓝图/首页/文稿/切项目已实测）。

## HUP-02 显式渲染上限（RRR-H50-04A/B，AC05–06）

### RED

- 原三份反例：**8 passed / 2 failed**（`00-baseline/probes.log`）：`max_bytes=10` 输出 12 字节并把自报
  budget 抬成 12；`max_tokens=40`、optional 在前时最终估算 56。
- 仓库回归先红：新增/更正的 3 个 node 在旧实现上失败（`StepContextRefused` 未抛出、56 > 40）。

### 实现：`backend/agent_runtime/step_execution.py#render_manifest_prompt`

- `budget = min(requested_budget, hard_ceiling)`；required（含分隔符）超过这个更严格的预算 → 派发前
  `required_material_render_total_exceeded`，不再“抬高自报 budget”。
- optional 的字节与 token 取舍都按**最终组合** `kept + this + remaining required` 计算，不再只估前缀。
- 返回前独立复核：`byte_length <= budget`；给定 `max_tokens` 时 `estimated_tokens <= max_tokens`。
- `budget_lifted_for_required` 保留为记录字段（恒 False），不删除历史字段。

### 原反例文件的一处合同更正（必须记录）

`2026-10-31-h50-recheck-probes.py#test_render_budget_counts_separators_between_required_materials`
原断言只比较“实际文本 vs 函数自报 budget”，在正确实现下函数会**拒绝**而不是返回 12 字节，
所以原文件不可能同时满足新合同。处理：保留原字节于
`docs/implementation/evidence/hup/02-render-cap/2026-10-31-h50-recheck-probes.original.py`
（sha256 `fda6253b…3841`），并把该 node 改为“要么显式拒绝，要么返回且 ≤ 调用者 10 字节”——
比原断言更强（原断言无法区分拒绝与越权）。其余两个反例文件未改。

### GREEN

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-{independent,recheck,budget-cap}-probes.py
# 10 passed, 0.72s, vaultguard clean
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard $(rg --files tests -g 'test*h50*.py')
# 138 passed, 10.97s, vaultguard clean
```

保留项：失败终态、持久去重、退款三态等既有回归全绿；`tests/test_h50_review_regressions.py`
现在把“required 超过显式上限即拒绝”“分隔符计入预算”“optional 为后置 required 预留 token”钉进默认收集。
