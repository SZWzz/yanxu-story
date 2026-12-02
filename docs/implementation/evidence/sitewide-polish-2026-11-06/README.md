# 全站后续精修 · 2026-11-06

所有界面来自临时测试项目，截图中的人物、章节、文件及服务输入是检查资料；没有操作作者项目。交付长文件名使用只读列表夹具。

## 精修结果

- [深色桌面图谱详情](graph-detail-dark-1440.png)
- [浅色桌面图谱详情](graph-detail-light-1440.png)
- [深色手机图谱详情](graph-detail-dark-390.png)
- [浅色手机图谱详情](graph-detail-light-390.png)
- [深色手机交付列表](delivery-dark-390.png)
- [浅色手机交付列表](delivery-light-390.png)
- [深色桌面交付列表](delivery-dark-1440.png)
- [浅色桌面交付列表](delivery-light-1440.png)

## 全站检查

`before/` 保存36张初始主面截图与指标。`survey/` 保存成功完成的40张补查截图与指标，包含资料子面、设置各分组与手机从文稿进入设置的路径。

- [初始主面指标](before/metrics.json)
- [补查指标](survey/metrics.json)
- [手机知识检索设置](survey/settings-知识检索-dark-390.png)
- [手机外观设置](survey/settings-外观-dark-390.png)
- [手机资料事实面](survey/materials-事实-dark-390.png)
- [手机资料记忆面](survey/materials-记忆-dark-390.png)
- [手机蓝图](survey/blueprint-dark-390.png)

## 验证记录

`unit-red.log`、`shell-red.log`、`motion-red.log`、`node-width-red.log`、`delivery-layout-red.log`、`danger-red.log` 保留真实反例；`browser-red.log` / `delivery-red.log` 同时包含早期定位器问题，不能把其中所有失败算成产品缺陷。

- [最终单元：1810通过](unit-verified.log)
- [最终构建](build-final.log)
- [全浏览器：308通过、2条旧断言失败](browser-full.log)
- [相关三文件最终复查：26通过](browser-recheck.log)
- [运行时350文件字节一致](runtime-compare.json)
- [浅深色状态按钮对比度](status-contrast.json)

旧断言现场在 `old-settings-assertion.md` / `old-empty-assertion.md`；更新检查后，310个不同浏览器用例均有通过记录。`browser-interrupted.log` 是补齐对比度前主动中止的早期运行，不能作为完整通过记录。`browser-digest-block.log` 记录单元测试文件变化后要求重建的摘要守卫，随后已重新构建并复查。原始失败记录保留。

[完整实施记录](../../reviews/2026-11-06-sitewide-polish.md)
