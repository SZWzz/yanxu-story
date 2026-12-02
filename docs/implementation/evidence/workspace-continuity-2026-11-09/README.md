# 工作区连续性续轮证据

临时vault与虚构资料；不包含作者作品。

- `location-red.log`：首次无提示切作品后仍无位置记录，失败反例。
- `browser-red.log`：原实现3项失败（位置记录、浅深色选中节点缩窗约11px高）。
- `long-node-red.log`：首修后长名称节点在画布边缘裁切的失败反例。
- `unit-focused.log`：Shell/App/图谱/位置存储92通过；`unit-full.log`：最终177文件/1884通过。
- `browser-final.log`：最终5个spec同轮15通过；包括3项新增、图谱与资料未保存保护回归。
- `build.log`：typecheck/build、357文件产物与418文件源码摘要检查。
- `graph-auto-fit-{light,dark}.png`：1440缩到390后选中节点可读，原拖放坐标不变。
- `graph-auto-fit-long-{light,dark}.png`：长名称节点盒完整落在窄画布中，标题仍遵守既有截断/详情规则。
- `browser-initial-green.log`：补长名称边界前的首修通过记录，最终结果以browser-final为准。

命令：`npm --prefix frontend test -- --maxWorkers=4`、`npm --prefix frontend run build`、`npm --prefix frontend run test:browser -- browser-tests/workspace-continuity.spec.ts browser-tests/graph-face.spec.ts browser-tests/graph-lazy-loading.spec.ts browser-tests/global-ui-reading.spec.ts browser-tests/material-navigation-guard.spec.ts`。

[实现与边界](../../reviews/2026-11-09-workspace-continuity.md)。
