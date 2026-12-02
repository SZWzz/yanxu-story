# 故事资料写作易用性改进，第一批

日期：2026-11-03。范围：前端资料查找、详情阅读、与文稿并排、事实对象名称。依据同日作者流程实查，完成第一批可独立交付的改进。

## 实际改动

- 资料库列表与详情按资料面板自身宽度切换。可用内容宽度不足 48rem 时，选择资料后只展示详情，通过「返回资料库」回到原列表；保留列表组件、查询和滚动状态。宽屏继续两栏。详情头部也按自己的宽度布置，避免正文停靠后仍套用整个窗口的宽屏排版。
- 资料库搜索框常驻，支持名称、别名与简介；停止输入 250ms 后执行服务端搜索，回车立即执行，清空按钮和 Escape 可清空。中文输入法组合期间不搜索，离开资料库或换项目时取消尚未发出的延迟搜索。单栏详情中先返回列表再搜索，避免搜索结果藏在不可见列表里。
- 超过 180 字的简介默认显示三行，可展开和收起；仅改变呈现，保留完整内容，并保留原有换行。
- 新建和编辑的简介字段统一标为「简介」，各类资料保留对应填写提示；人物提示明确区分简介与下方的性格、目标、经历。沿用现有分区保存和草稿协调器。
- 人物详情相关事实中的对象引用：已加载资料直接显示可点击名称；未加载资料通过项目作用域的实体接口读取名称，可点击打开。读取失败、不存在或无权限沿用明确提示与重试，未把内部编号作为名称兜底。主体名称缺失也使用同一读取路径。点击引用打开资料经过现有未保存输入保护。

没有改动后端接口、持久化 schema、作者资料或授权行为；没有调用真实 Provider。没有提交、重置或修改 Git index，保留工作区既有改动。

## 验证

先加入失败测试再实施：新增 4 个单元反例在原实现上全部失败；并排布局浏览器反例在原构建上失败，原布局仍显示列表并挤压详情。最初的构建曾由新增测试夹具缺少字段而失败，补齐夹具后才运行布局反例；没有绕过产物新鲜度检查。

最终执行：

```bash
npm --prefix frontend test -- src/features/story
# 54 files / 381 tests passed

npm --prefix frontend run build
# typecheck、Vite build、生产 map 检查、源码摘要记录均通过

npm --prefix frontend run test:browser -- story-material-layout.spec.ts story-face.spec.ts material-acceptance.spec.ts material-navigation-guard.spec.ts material-types.spec.ts
# 41 passed；测试配置使用独立临时 vault

git diff --check -- frontend/src/features/story frontend/browser-tests/story-material-layout.spec.ts frontend/browser-tests/story-face.spec.ts frontend/browser-tests/material-acceptance.spec.ts frontend/browser-tests/material-types.spec.ts frontend/browser-tests/material-navigation-guard.spec.ts
# 通过
```

同步更新了旧浏览器测试中「搜索藏在图标后」「回车后隐藏」和分类简介标签的预期，以对应本次明确调整的交互；保存、取消、并发、草稿保留与项目隔离等断言保持。

真实作者页面只读复查（1440×1000，项目含 47 条资料）：正文停靠后详情宽度由约 120px 恢复为 436px，简介显示高度 84px，页面无横向溢出；原事实编号显示为实际对象名称。另检查 390×844 深色详情，无横向溢出。截图保存在本地 `.playwright-mcp/story-materials-improved-{detail,split,mobile-dark}.png`，含作者内容，不作为公开发行素材。

## 第二轮收口

第一批留下的常用属性前置、快速查阅、顶部编辑选择和高级关联内容收起，已在 [第二轮收口记录](2026-11-03-story-materials-usability-completion.md) 中实施并验证。编辑入口集中到同一张资料卡，各分区继续按自己的版本独立保存；本章资料显示已登记关联。两份记录均不表示整个前端或发行门禁全部验收。
