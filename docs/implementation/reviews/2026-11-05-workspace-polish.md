# 第二轮：工作区空状态与导航精修

## 范围

作者要求第一轮基线后继续优化，首页保留原布局。另核对深色首页Logo，作者明确疑问来自前次预览图。

## Logo核查

深色资源与网页产物均存在，浏览器确认图片complete/naturalWidth与opacity=1；常规动画、冷启动、五类异步工作面往返与主题切换通过。未复现丢失，没有改Logo或声称修复不存在的错误。补存等待加载完成的深色截图。

## 修改

- 新共享`WorkspaceEmptyState`，采用小型无底图标、清楚标题、简短说明与单个就地动作，无巨大虚线空框。动作手机最小44px、桌面36px。
- 资料空列表就近打开原创建表单，打开和取消均不入库；搜索无结果可清除筛选并真实重查。保留失败/加载、分页、远端深链、最近查看与本章资料。已有列表未选中条目时用简短阅读提示。
- 文稿空面说明如何在目录打开、新建、导入Markdown；目录收起时可直接展开。
- 真实手机检查发现原目录绝对定位相对整个文稿面板，展开后遮住header，收起按钮被搜索框截获。将包含块限定在正文区，header保持可点击，并增加展开/控制关联语义。没有新建第二份目录或编辑器。
- 设置打开后，被替换的资料/图谱/蓝图/交付取消当前态；仍可见的文稿保留当前态。会话、草稿和停靠状态不变。

## RED/GREEN与回归

1. 聚焦新增用例初跑5 failed / 1 passed；读取失败不展示空库引导为原本已通过的保护。
2. 重用最近/本章资料入口时，既有用例暴露入口不能因空列表隐藏；保留后完成作用域修正。清除筛选强化用例先失败，改为清除后重查列表。最终聚焦129 passed。
3. `npm --prefix frontend run build`：typecheck/build通过，源码摘要398份。
4. `npm --prefix frontend test`：最终1797 passed / 168文件。
5. 扩大浏览器覆盖中的原有38条通过；新用例先更正实际accessible name「名称」，之后桌面2通过/手机2失败，定位为真实目录覆盖。修正后最终命令：
   `npm --prefix frontend run test:browser -- workspace-polish.spec.ts home-logo.spec.ts document-lazy-loading.spec.ts ui-review-regressions.spec.ts reading-column.spec.ts`，**23 passed**。含浅深1440/390px、目录在header下方的几何与实际点击、新入口不写入、筛选恢复、Logo加载、草稿、200%等效布局、懒加载和失败恢复。
6. 相关`git diff --check`通过。未做全量浏览器、桌面包或真实Provider验收。

## 交付

网页构建已更新。测试后端/项目均在throwaway vault，未访问或修改作者vault、运行中桌面应用或Git index。桌面安装包本轮未重打。

[截图与日志](../evidence/workspace-polish-2026-11-05/README.md)。
