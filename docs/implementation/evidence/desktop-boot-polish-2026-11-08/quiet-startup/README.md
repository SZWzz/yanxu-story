# 正常启动隐藏两行状态文字

作者要求隐藏“正在打开工作区”和“正在启动本地写作服务”。正常booting/starting首帧即隐藏状态区，不留空白占位；保持Logo呼吸、品牌、退出入口和可访问启动状态。超过8秒显示原等待说明；错误、首次目录选择、停止状态保留真实提示。

新增可见性反例先RED，再实现；离线浅深色×1280/440四组合通过，等待状态仍不显示两行，异常恢复/减少动态效果通过。桌面84 passed，真实Electron+开发sidecar首次选择/命名/主题刷新及换端口重开通过，页面错误0。24张截图已归档，人工查看正常深色与窄屏等待。未改前端bundle/后端，无需重跑其全量；安装包未重打、作者App/工作区/index未操作。

[当前深色正常启动](screenshots/loading-dark-1280.png) · [窄屏等待](screenshots/waiting-dark-440.png) · [真实Electron启动](screenshots/native-restored-dark-boot.png)。
