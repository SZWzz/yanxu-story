# 资料行更多按钮的显示规则

按作者反馈，三个点按钮与非重点收藏按钮使用相同的行级悬停规则。鼠标设备上，未悬停且行内没有键盘焦点、菜单未展开时隐藏；悬停整行、键盘进入该行或菜单展开时显示。使用opacity保留按钮占位，摘要与操作位置不跳动。触屏不套用鼠标悬停隐藏规则。

改动仅涉及 `MaterialListRow.tsx` 的按钮语义类和 `globals.css` 的既有媒体查询选择器。没有改变收藏状态、菜单动作或作者资料。

## 验证

- RED：新增悬停测试在原构建上失败，预期opacity=0、实际为1；触屏原有行为通过。
- GREEN：`npm --prefix frontend run test:browser -- materials-polish.spec.ts`，5通过；覆盖浅/深色、离开行隐藏、悬停显示、键盘焦点显示、菜单展开后离开行仍显示、Esc返回焦点、触屏常驻和菜单点击。
- `npm --prefix frontend test -- src/features/story/material-library/MaterialListRow.test.tsx src/features/story/material-library/MaterialLibrary.test.tsx src/design --maxWorkers=2`，8文件83通过。
- `npm --prefix frontend run build`，typecheck与生产构建通过，418份源码摘要、357份Web资源。
- 本轮文件 `git diff --check` 通过。

Web构建已更新，桌面安装包未重打；未操作作者数据库或真实模型。

## 同日追加：文稿目录保持相同规则

作者要求同步文稿侧栏。文稿与文件夹的操作按钮容器增加独立语义类，以行悬停/焦点和真实menuOpen状态控制显示；菜单浮层打开时按钮保持可见，关闭后焦点仍由原有树键盘协议返回。保留占位与触屏常驻，不改变文稿打开、重命名、移动或回收行为。

反例先RED：目录操作容器预期opacity=0、实际为1。新增 `document-row-hover.spec.ts` 对文稿和文件夹分别验证浅深色、悬停进出、键盘开启菜单、浮层期间显示、Esc返回行焦点，以及触屏点击。`npm --prefix frontend run test:browser -- document-row-hover.spec.ts materials-polish.spec.ts` **7通过**；`npm --prefix frontend test -- src/components/tree/DocumentTree.test.tsx src/design --maxWorkers=2` **7文件81通过**。typecheck/build、本轮diff检查通过，Web资源已更新。
