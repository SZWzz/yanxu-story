# 2026-11-05 墨青视觉基线证据

作者要求：首页保留，只适度优化；视觉基线全站统一，采用与Logo呼应的克制墨青。

- `home-light.png` / `home-dark.png`：新建临时vault，首页原布局及Logo尺寸保留。
- `settings-light.png` / `settings-dark.png`：同一套字段底色、边框、字阶与主动作。
- `material-fields-{light,dark}.png`：单行/多行/选择字段的统一外观（名称框有键盘焦点）。
- `material-fields-{light,dark}-390.png`：手机宽度下字段与整体无水平溢出。
- `unit-final.log`：1791 passed / 168文件。
- `build-final.log`：typecheck、Vite与源码摘要通过。
- `browser-first.log`：扩大回归39 passed / 1 failed；失败为关于页手机版本列的瞬时几何读数差63.25px。
- `focus-final.log`：关于页与新增视觉基线6 passed；没有修改关于页实现或原测试。新增视觉基线还检查真实下拉选项字阶/对比度、Escape回焦与字段焦点环变化。

浏览器扩大范围40条最终均有通过记录。没有全量浏览器、桌面安装包或真实Provider结论。所有浏览器后端使用测试配置的throwaway vault，未写作者数据。Playwright管理的临时服务随命令退出。
