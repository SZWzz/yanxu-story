# 写作体验优化1–4 · 验收证据

日期：2026-11-06。均使用临时 vault、虚构验收内容和本机协议夹具，不含作者真实项目。

- `home-{light,dark}-{1440,749,390}.png`：原首页构图与“接着写”入口。
- `blueprint-overview-{light,dark}-{1440,749,390}.png`：长字段概览与组间定位导航。
- `graph-{light,dark}-{1440,749,390}.png`：密集图谱恢复上下文后定位选中节点、关系名称层次与详情。以最终浏览器门禁生成的图片为准；截图前等待画布测量与节点名称可见。
- `settings-{light,dark}-{1440,749,390}.png`：常用设置与默认收起的连接覆盖参数。
- `resume-project-isolation.png`：两个项目同名文件分别打开各自正文。

手机证据为390px浏览器视口，不替代实体手机或桌面安装器验收。桌面包本轮未重打。

完整实施、RED/GREEN、最终门禁结果见 [实施记录](../../reviews/2026-11-06-writing-experience-1-4.md)。最终日志、402源码摘要核验与350运行时哈希已保存在本目录。

- `home-starters-{light,dark}-{1440,749,390}.png`：作者反馈后的最终起步区局部图，两个紧凑返回入口归入同组。
- `final-unit.log`：最终1821项单元全量通过；`final-build.log`：最终构建/typecheck通过。
- `full-browser-first.log`：完整315项首跑311通过/4项旧定位失败，失败trace在`initial-failures/`。
- `final-browser-32.log`：限定旧测试到侧栏后相关32项全部通过，含最后首页归组与749px新增验收；不宣称单趟315全绿。
- `bootstrap-vaultguard.log`：30项通过，1条依赖弃用警告；`*-red.log`保留聚焦反例。
- `source-digest-verification.json` 与 `runtime-sha256.json`：最终源码/运行时一致性证据。
