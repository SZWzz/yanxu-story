# AC51 追加：pre-HUP HEAD 浏览器基线（2026-11-02）

为判断 21 条浏览器失败是否“既有”，在 HEAD `d36fc83`（HUP 前）worktree 用同一 Playwright
跑受影响 15 个 spec（HEAD 源码 + `vite build` + `record-src-digest`）：

```sh
cd /tmp/hup-head/frontend
STORYIDE_PYTHON=<repo>/.venv/bin/python ./node_modules/.bin/playwright test \
  agent-author-mode.spec.ts agent-runtime.spec.ts agent-workspace.spec.ts \
  approval-expiry.spec.ts approval.spec.ts authorization-mode.spec.ts cancel.spec.ts \
  capability-status.spec.ts material-candidates.spec.ts material-details.spec.ts \
  reading-column.spec.ts retrieval-index.spec.ts shell.spec.ts sidebar-state.spec.ts \
  story-material-layout.spec.ts
# 33 passed / 12 failed (8.6m)
```

## 关键结论

- `reading-column.spec.ts` 在 HEAD **通过**，在最终树失败（390px 正文宽 126px、空态输入区
  距底 281px）→ 这是 HUP 期间引入的**真实响应式回归**，不能记为“旧 UI 既有失败”。
- `capability-status`、`material-candidates`、`material-details`、`retrieval-index`、`shell`、
  `story-material-layout` 在 HEAD 也通过，最终树失败 → 同类回归/交互协议漂移候选。
- `agent-author-mode`、`agent-runtime`、`agent-workspace`、`approval*`、`authorization-mode`、
  `cancel` 在 HEAD 已失败 → 这一部分确是既有失败。
- 因此 AC51/AC28 不能仅凭“旧日志同名”标绿；HUP-18 的“旧 spec 处置”还有真实 UI 回归要修。

## 追加观察（2026-11-02）

- `capability-status.spec.ts:278` 在 HEAD 通过，当前失败：能力生效后模型调用 `write_chapter` 时，
  当前 UI 先进入“等待你的确认”的具体审批卡，没有进行中的 Provider 请求，测试等待的
  “中止”按钮不存在。这是 HUP 后普通能力流的具体审批时序变化（不是单纯选择器），
  需要作者确认新语义（能力生效是否应直接授权该写）或更新该测试场景。
- `reading-column` 的 126px/281px 同样在 HEAD 通过，确认是响应式回归。
- 这两类都不能用“旧 UI 既有失败”解释；AC28/AC37 已按此改为部分通过。
