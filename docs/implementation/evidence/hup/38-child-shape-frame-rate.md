# AC38：child 形状与设备帧率实测（2026-11-02）

此前 AC38 已有普通/Plan 固定形状、P06 两种窗口、6 张截图；缺 child 形状与设备帧率。

## child 形状

`scripts/hup_shape_perf_probe.py` 新增 `_child`：一次真实委派批次（2 个只读孩子）→
父任务汇总，走真实持久驱动（`_TaskScript` + `_drive`，scripted Provider，无网络）。

```sh
PYTHONPATH=tests:. .venv/bin/python scripts/hup_shape_perf_probe.py --turns 3 --out /tmp/shape-child.json
# {"ordinary_turn":124.1ms,"plan_1_step":60.0,"plan_3_steps":128.8,"child_batch_2":235.2}
```

原始结果：[`38-shape-child.json`](38-shape-child.json)。n=3，薄样本只作同机对照，不作预算判定。

## 设备帧率

`frontend/browser-tests/perf-frame-rate.spec.ts`：隔离后端 + 40ms 分片 stub Provider，
已批准的 3 步计划执行中在 1600×960 采样 rAF；随后 390×844 空闲采样。

```sh
STORYIDE_PYTHON=$PWD/.venv/bin/python npm --prefix frontend run test:browser -- perf-frame-rate.spec.ts
# 1 passed (8.8s)
```

| 视口/窗口 | 帧数 | p50 | p95 | max |
| --- | --- | --- | --- | --- |
| 1600×960，计划执行中 2.5s | 152 | 16.7ms | 16.8ms | 16.8ms |
| 390×844，空闲 1.5s | 92 | 16.7ms | 16.8ms | 16.8ms |

原始结果：[`38-frame-rate.json`](38-frame-rate.json)；窄屏截图 `visual/frame-rate-390.png`。
断言只守病态下限（p95 ≤ 120ms、max ≤ 400ms），不作为跨机器性能承诺。

## 边界

- headless Chromium、本机 M1；不是真机移动端帧率，也不能外推 Windows/Linux。
- 帧率采样期间计划由 stub Provider 驱动，真实 Provider 的网络等待不改变渲染帧率结论。
- P06 两种预算窗口的既有结论不变（零延迟 p50 38.68ms/回合 88.02ms；≥250ms 交付 p50 352.1ms）。
