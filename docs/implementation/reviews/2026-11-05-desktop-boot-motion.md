# 2026-11-05 桌面启动页 Logo 呼吸动画

已完成源码、真实桌面验收和 macOS Apple Silicon DMG/ZIP。

原页为蓝色字母 Y、说明卡和工程状态信息。改为现有项目 Logo 居中，2.4 秒一次 0.48→1→0.48 的柔和明暗呼吸，仅 booting/starting 阶段启用；不加最短展示时间或人为延迟，实际引擎 ready 后立即打开工作区。使用静态文字补充加载语义，浅深色与现有工作区颜色一致。

首次选择文件夹、错误、停止和就绪阶段保持 Logo 静止；错误仍显示真实原因、路径、重试/重启/切换入口；IPC 获取失败同样停止动画，允许重新连接。系统 prefers-reduced-motion 时使用静态 Logo。工作区路径和工程说明从正常加载页移除，选择/错误页继续展示必要信息。删除旧卡片与“桌面版”标签，修复 CSS display 覆盖 hidden 的问题及页脚退出未接线，使唯一退出按钮实际可用；保持已有工作区确认、健康检查和持久化路径不变。

## 验证

聚焦真实页面反例先 RED（旧页缺少 Logo）。`node desktop/scripts/smoke-boot-ui.js --evidence docs/implementation/evidence/desktop-boot-motion-2026-11-05` GREEN：4 种尺寸/主题组合，全部阶段、错误恢复、减少动态效果与无桥接通过；12 张截图已查看加载、窄屏目录与长诊断状态。

`npm --prefix desktop test`：82 passed。`.venv/bin/python -m pytest -q tests/test_desktop_artifacts.py`：4 passed。隔离原生 `npm --prefix desktop run make -- --arch=arm64` 成功，签名一致性和产物存在检查通过；`node desktop/scripts/smoke-first-run.js --app <新包可执行文件>` 实际首次确认、保存、重开成功。独立原生动画验证取得 77 帧、opacity 0.48—0.999999 后进入 ready；实际 ASAR 中三份 UI 和图片字节与本次源码一致。

本轮只改桌面静态页和测试，冻结引擎及 Vite 资源未变化，隔离源码以 `b2a0ac28` 为父版本，复用其已验收 sidecar。未重跑无关前端/后端全量或真实 Provider；本轮只更新 Mac arm64 包，其他三目标仍为上一版本。作者正在运行的已安装 App 保持原样；main、HEAD 和作者 index 未变。

[完整证据](../evidence/desktop-boot-motion-2026-11-05/README.md)、[新安装包](../../../build/early-access-20261105/packages/README.md)。

后续作者授权补齐其他平台，现已全部完成；同一路径升级为四目标原生 CI 包，详见[补打包记录](2026-11-05-desktop-boot-cross-platform.md)。上文“其他平台未重打”描述的是该初次 UI 实施阶段。
