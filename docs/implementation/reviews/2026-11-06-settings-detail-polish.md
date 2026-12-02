# 2026-11-06 连接设置与资料详情精修

作者要求继续下一轮优化，沿用已确定的克制、墨青视觉基线；首页构图与 Logo 保留。本轮收敛连接设置的信息密度，并修复资料长名称和手机设置入口。

## 具体变化

- `frontend/src/features/settings/SettingsPanel.tsx` 使用共享 `SegmentedControl` 切换模型连接、网页搜索和外部工具。可选分组首次访问才挂载，访问后 `hidden` + `inert` 保留草稿；模型输入也原地保留。设置页只保留外层返回入口，模型设置使用二级标题，导航说明覆盖三个分组。
- `SegmentedControl` 新增可选 `idPrefix`，连接设置页签与内容面板通过 `aria-controls` / `aria-labelledby` 关联；保留已有方向键、Home/End 和禁用项处理。其他调用未传此参数时行为不变。
- 网页搜索和外部工具移除原长页面堆叠所需的顶部分隔边线，各自在同一个内容卡中呈现。切换只读取设置，不保存、不发现或执行工具。
- `frontend/src/features/story/EntityDetailPanel.tsx` 的名称改为完整换行，连续长英文可在容器边界换行；保留原桌面编辑动作预留和手机动作顺序。
- 真浏览器发现手机打开设置后侧栏仍遮挡正文。`ProjectShell::openSettings` 只在抽屉模式收起侧栏，返回时把焦点交还当前可见的设置按钮；桌面常驻栏保留。

## 反例与验证

1. 新增的分组切换、嵌入出口、页签关联三个单元反例先失败（`red.log`）。
2. 首次浏览器检查误将模型目录的 POST 只读请求计为配置写入，修正请求路径匹配；手机同时发现真实的侧栏 pointer interception（原日志保留 `browser-red.log`）。
3. 修正计数后再跑：桌面浅深色长名称 `white-space: nowrap` 两条失败；手机浅深色设置抽屉未收起两条失败（`browser-layout-red.log`）。新增手机单元反例也先失败（`drawer-red.log`）。据此实现对应修复，未放宽布局断言。
4. 聚焦设置、分段控件和 Shell：`npm --prefix frontend test -- src/shell/ProjectShell.test.tsx src/features/settings src/components/ui/SegmentedControl.test.tsx`，**109 passed / 8 files**。
5. `npm --prefix frontend test`，最终 **1801 passed / 168 files**，24.11s。
6. `npm --prefix frontend run build`，typecheck、Vite、产物 map 检查与398个源码文件摘要通过。
7. 新增浏览器四种组合（light/dark × 1440/390）**4 passed**。逐一检查模型、搜索地址、外部服务表单草稿保留，可选分组只读取一次，无自动配置写入，方向键与面板关联，手机抽屉收起，长名称不溢出也不遮挡编辑动作。
8. 扩大浏览器：`npm --prefix frontend run test:browser -- settings-detail-polish.spec.ts mcp-settings.spec.ts material-details.spec.ts material-navigation-guard.spec.ts visual-baseline.spec.ts home-logo.spec.ts`，**20 passed / 0 failed，56.5s**，无 retry/skip。包含资料未保存输入四选一保护、显式 MCP 配置/发现/绑定、共享墨青基线和深色首页 Logo。
9. 相关 `git diff --check` 通过。人工查看浅深色桌面资料详情、手机设置/资料详情，标题与按钮未重叠，分组内容不再连续堆叠。

## 范围

浏览器使用临时 vault；新测试对网页搜索、MCP 清单与绑定使用明确的空夹具，未读取作者配置，未保存凭据。既有 MCP 闭环使用独立后端、独立配置目录与本地 fixture 进程，不执行业务工具。没有运行真实 Provider canary。

仅更新网页构建，未重打桌面安装包；没有提交、发布或操作 Git index。仓库已有大量未提交和未跟踪工作，本轮保留。没有运行无关的 Python、桌面或全浏览器门禁，因此不宣称整体发行验收。

[截图与原始日志](../evidence/settings-detail-polish-2026-11-06/README.md)
