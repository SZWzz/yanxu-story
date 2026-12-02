# 全局 UI 精修证据

仅临时vault和合成作品“灯塔来信”，无作者作品截图。

- `unit-full.log`：177文件 / 1883通过。
- `browser-final.log`：8个spec同轮20通过；`focus-final.log`：侧栏动画结束后四状态焦点复验1通过。
- `build.log`：typecheck、Vite、离线产物/source digest检查。
- `coarse-red.log` / `graph-red.log` / `delivery-blueprint-red.log`：聚焦失败反例。`browser-initial.log`保留最初夹具失败，不当成通过。
- `focus-{light,dark}-{false,true}.png`：浅深色展开/折叠四状态。
- `graph-{light,dark}.png`、`graph-narrow-{light,dark}.png`：直接关联强调；窄窗可用既有“适配”调整比例。
- `delivery-{light,dark}.png`、`delivery-narrow-{light,dark}.png`：真实临时交付文件、绝对时间、下载入口。
- `blueprint-{light,dark}.png`、`blueprint-narrow-{light,dark}.png`：异常状态展示夹具，不代表服务端发生采用/比较。
- `settings-model-{light,dark}-{1440,390}.png`：模型设置中文字段及浅深色/窄窗一致性。

[实现和验证边界](../../reviews/2026-11-09-global-ui-polish.md)。网页已更新；不包括桌面重打、后端/发布矩阵或真实模型质量证明。
