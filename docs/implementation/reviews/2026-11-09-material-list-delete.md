# 故事资料条目菜单增加删除

按作者要求，在故事资料目录每个条目的三个点菜单底部增加红色“删除资料”，与其他操作用分隔线区分。入口只向父级请求确认，不直接删除或强制打开详情。

## 实现与状态

- 从 `frontend/src/features/story/entity-deletion/EntityDeletionAction.tsx#EntityDeletionAction` 提取共用 `EntityDeletionDialog`，详情与目录共享二次确认、关联清理说明、版本CAS、世界仍绑定规则时的拒绝、结果未知时先读取核对等处理，不新增删除接口。
- 目录入口先通过原有未保存输入协调器，再读取当前项目内目标资料的最新版本，确认界面绑定该版本。增加明确的 `delete-entity` 提示原因，取消不写入；项目变化/请求过时后丢弃迟到读取结果。
- 删除完成后重读普通目录和资料投影，移除重点、最近查看与该资料草稿。删除当前资料关闭其详情；删除其他资料保留当前详情并更新关联读面。取消后焦点返回原三个点按钮。
- 继续使用原有服务端删除语义：关联结构化记录与资料设定文档块清理，章节正文和图片文件保留。没有新增“回收站恢复”承诺。

## 验证

先RED：行组件删除菜单项缺失；真实浏览器两项删除流程因缺少菜单入口失败。

- `npm --prefix frontend test -- src/features/story/entity-deletion/EntityDeletionAction.test.tsx src/features/story/material-library/MaterialListRow.test.tsx src/features/story/material-library/MaterialLibrary.test.tsx src/features/story/StoryPanel.test.tsx src/features/story/material-editing --maxWorkers=2`：7文件154通过，含原有未知结果/世界规则拒绝/版本参数/取消与焦点测试。
- `npm --prefix frontend test -- src/features/story src/design --maxWorkers=2`：62文件449通过。
- `npm --prefix frontend run test:browser -- material-list-delete.spec.ts materials-polish.spec.ts material-navigation-guard.spec.ts`：14通过，含删除取消/确认、保留章节正文、未保存输入保护、保留其他详情、悬停/触屏菜单及跨工作面草稿保护。
- 新增完整快捷入口清理场景后，`npm --prefix frontend run test:browser -- material-list-delete.spec.ts`：3通过，验证删除当前重点资料同时清理详情/重点/最近查看；前两项复跑通过。
- `npm --prefix frontend run build`：typecheck及生产构建通过，418份源码摘要、357份Web资源。
- 本轮 `git diff --check` 通过。

浏览器创建与删除均在测试自启的独立临时vault中完成，没有在作者真实工作区执行删除。未改后端、数据库schema、Provider或安装包，Web构建已更新。
