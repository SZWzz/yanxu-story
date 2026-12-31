# 写作右栏

## 标签和文稿

用 `npm --prefix frontend test -- src/shell/DocumentDock.test.tsx` 先复现标签菜单和历史导航缺失，接入后 49 项通过。补测 `npm --prefix frontend test -- src/shell/DocumentDock.test.tsx src/shell/dockMemory.test.ts -t '文稿和本章联动|右栏标签地址'` 复现缺少本章入口、后退重复落在同一文稿。另验证损坏的偏好、跨项目标签、关闭后台未保存文稿的确认与取消。标签数据按资料库和项目隔离，仅持久化可重新寻址的标签，关闭和切换时不序列化正文或会话内容。

首轮工作区与设计检查 257 项通过、2 项失败。对照容器在单页时显式占满可用宽度，数字排版检查定位到实际状态行，避免误读开始页的参数传递。

## 开始、本章与对话

- [开始和文稿定位](right-dock-start-progress.md)包含待处理列表、草稿过滤、跨项目请求与连续点击。
- [本章](right-dock-chapter-progress.md)记录七类信息的来源、读取范围与旧章节的兼容验证。
- [对话与右栏联动](right-dock-links-progress.md)记录从真实资料和草稿回到来源的校验，以及版本与交付的窄栏调整。

`npm --prefix frontend test -- src/shell/ProjectShell.test.tsx src/shell/DocumentDock.test.tsx src/shell/dockMemory.test.ts src/design --testTimeout=15000` 通过 263 项。首次构建后 `npm --prefix frontend run test:browser -- right-workspace.spec.ts document-lazy-loading.spec.ts optional-workspaces-lazy-loading.spec.ts` 通过 21 项。所有浏览器数据均来自临时资料库。

## 边界复验

使用 `npm --prefix frontend test -- src/shell/DocumentDock.test.tsx -t '文稿标签的恢复和关闭'` 复现了三项问题。单关和批量关闭都保留尚待核对的本机恢复、写入回执、冲突和同步。保存后如果又输入了文字，关闭请求未完成就不清理本机记录。刷新只按原有目录和恢复流程打开当前文稿，其他标签按需加载。主动点开的路径优先。一起修正仅筛选测试时编辑器还未挂载就取实例的问题，聚焦复跑 8 项通过。

`npm --prefix frontend test -- src/shell/DockComparison.test.tsx` 先复现分栏偏好丢失。记住作品内对照方向，结束对照或关闭参考文稿后不再展示，专注模式暂时隐藏。另用 `npm --prefix frontend test -- src/shell/ProjectShell.test.tsx -t 'keeps a newer path selection'` 先复现重新挂载后旧请求抢走焦点，按打开请求顺序拦截迟到响应。

在 320、390、1366、1600 像素下用两章示例逐一查看八个工具、开始、文稿、本章、上下和左右对照。首次全量 3368 项通过，间距检查报两处半格间距，改回 4pt 网格。扩展的浏览器复验 16 项通过、1 项失败，在「返回原文」后立刻缩窄窗口会回到对话。用已有的单栏选择来保留作者选择的文稿。

## 集成验证

- `npm --prefix frontend test -- src/shell/ProjectShell.test.tsx src/shell/DocumentDock.test.tsx src/design/scale-guard.test.ts --testTimeout=15000` 通过 186 项。返回原文后立即切到 320 像素重新验证通过。另用 `npm --prefix frontend test -- src/shell/ProjectShell.test.tsx src/shell/DocumentDock.test.tsx -t 'keeps a maximized comparison|keeps a pinned tab'` 先复现对照页新开标签退出放大、目录失败被误当删除。坞内新开页保留布局，目录读取成功后才清理已删除的标签。
- `npm --prefix frontend test -- --testTimeout=15000 --maxWorkers=5` 最终通过 295 个文件共 3372 项。`npm --prefix frontend run lint` 和 `npm --prefix frontend run build` 通过。打包日志提示 `theme-boot.js` 非模块及默认对话分包超过 500 kB，产物映射文件检查和源码摘要均完成。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_readme_docs.py tests/test_backend_bootstrap.py` 通过 41 项，未访问受保护的资料库。测试环境提示 pytest-asyncio 未设默认事件循环作用域。
- 在示例作品中逐一展开本章七组内容，检查 1600 像素与 390 像素下的引用落点。实测章节目标进入对话输入框，网络记录未出现发送、写稿或模型请求。所有实测基于临时资料库，没有使用真实模型。操作说明见[文稿与章节](../guide/manuscripts.md#在右栏边写边查)。
- `npm --prefix frontend run test:browser -- right-workspace.spec.ts document-reading.spec.ts authoring-enhancements.spec.ts child-conversation.spec.ts child-runs.spec.ts artifacts.spec.ts workspace-polish.spec.ts contrast-tiers.spec.ts shell.spec.ts document-lazy-loading.spec.ts optional-workspaces-lazy-loading.spec.ts version-layout.spec.ts delivery-face.spec.ts workspace-continuity.spec.ts chapter-plot.spec.ts` 在生产包上通过 65 项，覆盖编辑、审阅、剧情、右栏、助手、分页加载、交付、版本与跨项目恢复。使用每次启动单独创建的临时资料库和测试自带的本地模拟服务。
- 加强同一浏览器用例的断言，核对固定及跟随后的原文路径和窄屏引用内容，并监听改写类请求。`npm --prefix frontend run test:browser -- right-workspace.spec.ts -g 'tab menu'` 复验 1 项通过，未重复计入 65 项。该文件 ESLint 与 `git diff --check` 通过。
