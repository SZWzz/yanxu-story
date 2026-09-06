# Beta 视觉与可访问性矩阵

状态含义：自动化通过不等于人工视觉批准；截图和人工检查必须分别记录。

| 维度 | 浏览器自动断言 | 截图/人工检查 | 当前状态 |
|---|---|---|---|
| 1440×900 light | shell、dialog、editor overflow | director shell screenshot | 自动通过；局部人工已检查 |
| 1440×900 dark | CSS/browser assertions | 对比层级、玻璃边界、正文可读性 | 自动有覆盖；人工待目标平台复核 |
| 窄屏 390px | drawer、scrim、Tab、Escape、单列卡片 | 不遮挡正文、触控目标 | 自动有覆盖；人工待复核 |
| reduced-motion | 动画/过渡关闭断言 | 操作反馈仍清晰 | 自动有覆盖；人工待复核 |
| reduced-transparency | matte fallback 断言 | 层级和边界不依赖模糊 | 自动有覆盖；人工待复核 |
| forced-colors/high contrast | system color 与焦点断言 | 状态不只靠颜色 | 自动有覆盖；人工待 Windows 复核 |
| Tauri 最小窗口 | 未在本机完成 | rails、dialog、IME、中文路径 | 未验证 |
| Docker 浏览器 | 未在本机完成 | 宿主端口、刷新、下载 | Docker blocked |

复核重点：正文保持 matte 高对比内容层；玻璃效果只用于导航/检查器等功能层；键盘焦点、错误文本、busy 状态和 `outcome_unknown` 不能只通过颜色表达。
