# 设置页「关于」（2026-10-20）

## 需求与实现

作者要求在「外观」下方增加「关于」，展示版本、GitHub 链接与更新检查。

- `frontend/src/features/settings/SettingsPage.tsx#SettingsPage`：增加第六个分组「关于」，顺序紧跟外观；桌面导航和窄屏下拉共用目录。
- `frontend/src/features/settings/AboutPanel.tsx#AboutPanel`：展示 Yanxu、从既有 `/api/config` 读取的运行版本、许可说明（当前为 AGPL-3.0-or-later）、项目仓库、反馈入口与 Releases 链接。版本读取失败有明确状态和重试，没有硬编码成功版本。
- `frontend/src/services/appUpdates.ts#checkForAppUpdates`：只有点击「检查更新」才查询固定 GitHub 最新正式 release 接口。匿名请求，不携带凭据、项目信息或页面 referrer；12 秒超时；离开页面中止请求。结果分别处理发现新版、相同版本、本地版本领先、无法比较、404、限流、网络失败和无效发布数据。
- `frontend/src/services/appUpdates.ts#compareAppVersions`：按 SemVer 优先级比较，支持 v 前缀、预发布数字标识符及 build metadata；不使用字符串或小数比较。发布链接固定在本仓库下生成，不信任响应里的任意 URL。
- 更新查询只读取发布信息，提供发布说明入口，没有下载或安装操作。无后端、数据库、Provider 设置或作者项目内容变更。

仓库地址根据当前 Git remote 确认为 `https://github.com/SZWzz/yanxu`。`pyproject.toml` 中还有上游 StoryIDE 的历史链接，本次关于页没有沿用错误的上游地址，也未顺带改动包装元数据。

接口合同参考 [GitHub 官方 Releases REST API](https://docs.github.com/en/rest/releases/releases#get-the-latest-release)。当次匿名实查 `GET https://api.github.com/repos/SZWzz/yanxu/releases/latest` 返回 **HTTP 404**；此状态可能是没有可公开查询的正式发布或资源不可见，因此页面不会据此声称「已是最新版」，而会提示未找到可公开查询的正式版本并提供发布页。

## 验证

1. RED：`npm --prefix frontend test -- src/features/settings/SettingsPage.test.tsx -t 'has six groups'`，新增分组与顺序断言 **1 failed**。
2. GREEN：`npm --prefix frontend test -- src/features/settings/SettingsPage.test.tsx src/features/settings/AboutPanel.test.tsx src/services/appUpdates.test.ts`，**57 passed**。
3. 设置与更新服务回归：`npm --prefix frontend test -- src/features/settings src/services/appUpdates.test.ts`，**6 files / 79 tests passed**。覆盖不自动查询、版本失败重读、手动检查、请求中禁用、离开中止、SemVer、404 不报最新、限流/网络/超时/异常数据，以及固定发布链接。
4. `npm --prefix frontend run typecheck` 通过；`npm --prefix frontend run build`（再次含 typecheck）通过，346 个生产文件 map 检查与源码 digest 写入通过。
5. `npm --prefix frontend run test:browser -- about-settings.spec.ts`，**2 passed**。真后端读取运行版本；仅 GitHub 发布接口使用显式可重复响应，覆盖手动触发、新版/404/断网/重试、分组顺序、深浅色文字对比度 ≥4.5、390px 无横向溢出和窄屏导航。
6. `git diff --check` 通过。

截图位于 `evidence/about-settings/about-light.png`、`about-dark.png`、`about-narrow.png`。浏览器门使用临时 vault，没有刷新或修改作者当前正在使用的任务页。未重跑完整前端/Python，未执行任何真实 Provider 请求，未提交 Git。此前全量失败记录保持独立，不以本轮聚焦通过替代。

一次初始路径搜索出现 `zsh:1: no matches found: frontend/src/types*`，随后使用实际存在的路径继续检查；无未解决的实现环境阻塞。
