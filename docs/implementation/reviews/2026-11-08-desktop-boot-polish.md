# 桌面启动页精修

状态：已完成源码、离线UI与真实Electron开发运行时验收。作者授权按四项建议精修；现有分发安装包未重新构建或替换。

## 实施结果

- 离线启动页沿用 `frontend/src/design/globals.css` 的墨青语义值：背景、文字、辅助文字、按钮、边线与焦点一致。根因是独立离线页残留旧蓝色token，需保留可在服务启动前加载的轻量样式，不引入另一套SPA或整份React资源。
- 品牌改为“砚叙”为主、Yanxu Story为次。沿用原项目图标，Logo呼吸由2.4秒/最低0.48改为2.8秒/最低0.78；只有真实booting/starting启用。减少动态效果时静止，就绪后立即导航，未增加最短展示时间或虚构进度。
- 等待满8秒后展示真实经过时间和等待说明，重复状态通知不重置计时，离开启动阶段停止计时/动画。首次目录、关闭、错误与就绪阶段均无无限加载动画。
- 错误诊断改为原生details渐进展开，保留原重试/重启/切换和退出入口。小窗口品牌收紧，长路径限制高度并可滚动、键盘聚焦，折叠状态的恢复按钮保持在窗口内。异步按钮拒绝会进入明确可恢复错误；迟到getStatus不能覆盖较新的失败通知。
- 应用显式主题同步到桌面settings.preferences.theme，重开后用于启动页。新增IPC只接受可信主窗口的单个light/dark/system枚举，路径相关命令仍无参数；旧外壳缺少新方法时保留原流程。保存失败不伪装为已保存，不改工作区位置。
- 桌面在真实导航中携带外观枚举提示，preload提供同步initialTheme，离线head脚本和Web head脚本在CSS绘制前采用该提示；theme hydrate不再先强制浅色再等异步状态。显式改主题及异步恢复时同步URL提示，刷新不会复用旧快照。提示仅影响外观，无路径、凭据或操作授权。
- 首次作品初始化只在桌面ready、后端目录精确匹配、服务origin匹配后跳到“作品信息”。Web、不匹配/未知桌面状态、显式手动重开仍保留目录确认；迟到读取与手动打开互不覆盖。桌面选择文件夹仍由原生对话框负责。

## RED、独立复核与修正

1. 新IPC枚举、主题同步和桌面跳步反例先RED；首批14桌面聚焦、22前端聚焦通过。真实离线页面旧品牌/动画反例先RED。
2. 小窗口长路径将恢复按钮挤出视口，增加窗口内几何反例先RED，再收紧小窗口品牌与路径区域。
3. Impeccable polish独立只读复核指出两项：异步状态之前闪浅色、慢读取时手动重开被自动跳步；均新增反例先失败再修复。后续复核再指出“改主题后刷新会复用旧URL快照”，追加RED→GREEN并由真实Electron刷新验证。最终复核确认这些问题已覆盖。
4. 两轮扩大单元各有一个旧1秒等待失败：初始化组件冷加载时尚未出现，孤立48项通过。将此异步组件等待与已有编辑器测试一致设为5秒，保留对话框/首页和输入保护断言；最终全量1877通过。未更改产品性能预算。
5. 扩大浏览器首次包含关于页，空工作区初始化会按新合同拦截设置。主题/关于页补齐“已命名作品”的真实API夹具，新用户仍由独立空vault的onboarding测试覆盖。其后关于页立即取resize中间坐标失败；保留1px对齐阈值，改为等待实际布局稳定，最终整组11通过。
6. 真实Electron开发侧进程初跑缺少源码模块路径，报 `ModuleNotFoundError: No module named 'backend'`；在独立验证脚本补齐PYTHONPATH后通过。未将开发脚本环境不足描述为冻结发行引擎缺陷，未修改发行引擎启动协议。

## 最终验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend test` | **1877 passed / 177文件** |
| `npm --prefix frontend run build` | 含typecheck通过；417源码摘要一致，含摘要共358产物 |
| `npm --prefix desktop test` | **84 passed** |
| `node desktop/scripts/smoke-boot-ui.js --evidence …` | 浅深色×1280×860/440×520共4组合通过；状态/恢复/减少动态效果/无桥接/主题覆盖/迟到状态通过 |
| `npm --prefix frontend run test:browser -- 'onboarding.spec.ts$' 'theme.spec.ts$' 'about-settings.spec.ts$' --max-failures=1` | **11 passed**，含桌面快照延迟读取期间首帧采样 |
| `node desktop/scripts/smoke-startup-flow.js --evidence …` | **真实Electron + 当前开发sidecar通过**：原生目录响应→真实项目命名→跳过AI→外观UI保存→改主题并刷新→退出/换端口重开 |
| `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_desktop_artifacts.py` | **34 passed**，vaultguard clean；1条既有AnyIO弃用提示 |
| 相关 `git diff --check` 与新增运行时文件空白检查 | 通过 |

原生重开实际端口55249→55314，Logo载入成功、starting时存在1个动画、实测opacity 0.783113，页面错误0；在浅色OS条件下恢复明确的深色偏好。首次选过目录后初始化直接位于作品信息，并由真实API保存作品名。未用模拟引擎成功替代原生健康检查。

离线UI实测辅助文字/主按钮对比度：浅色6.07/6.39、深色7.51/8.01，均达到4.5。24张截图包括20张离线状态与4张原生流程；已人工查看浅深色加载、440错误折叠/长等待、真实原生启动与作品信息。独立视觉复核未见新增层级/溢出阻碍。

[原始日志、截图、源码/产物hash](../evidence/desktop-boot-polish-2026-11-08/README.md)。最终Web只读核对8765当前入口资源及新增同步外观脚本字节与dist一致，没有再次重启服务。

## 交付边界

当前源码精修与以上验收已完成。真实原生验证运行于隔离userData/临时作品，使用Electron开发运行时和当前Python sidecar，**不是新冻结安装包**。现有Mac/Windows/Linux分发包、已安装App和作者工作区保持原样；下一次构建安装包才会包含本轮启动页与上一轮初始化弹窗。

未调用真实Provider、未操作作者文稿/模型配置、未修改Git index或发布Release。跨平台安装器、签名/公证、旧发布清洁门不计入本轮通过结论。


## 作者后续调整：正常启动隐藏状态文字（已完成）

作者要求不要显示“正在打开工作区”和“正在启动本地写作服务”。booting/starting正常启动时从首帧隐藏整个空状态区，保留Logo呼吸/品牌/退出入口，并以可访问名称和aria-busy表达启动；8秒后只显示原等待说明和经过时间，异常/首次目录界面正常显示。新增可见性反例先RED，随后离线浅深色/双窗口四组合通过、桌面84 passed、真实Electron开发sidecar首次选择/命名/主题刷新及重开通过。无前端/后端改动，未重打安装包或操作作者应用。[当前截图与日志](../evidence/desktop-boot-polish-2026-11-08/quiet-startup/README.md)取代上文普通启动两行文字的旧预览。
