# 故事资料阅读面简化（2026-10-20）

## 作者反馈与发现

作者在 916×1166 的人物详情上指出「目前太复杂了，创作根本看不懂」。旧详情把人物档案、关系统计、时点、认知/披露、事实、扩展字段及版本来源串成一条长页；字段表格又压缩了长段落的阅读宽度。作者随后明确要求扩展属性默认展开，放在人物设定下方。

## 已实现

- `frontend/src/features/story/EntityDetailPanel.tsx#EntityDetailPanel`：默认展示「设定」，通过「故事关联」查看关系、章节、事实和相关认知；来源、真实版本与读取状态保留在默认收起的「资料信息」中。
- 两个内容面持续挂载，切换不丢失未保存的档案草稿。关系阶段展开不会再卸载另一个内容面的档案编辑器。局部图仍由更多菜单打开。
- `frontend/src/features/story/profile/StructuredProfileEditor.tsx#StructuredProfileReadView`：专用档案共用段落排版，字段标签在上，长内容在下，保留长文展开与空字段隐藏。
- `frontend/src/features/story/character-profile/CharacterProfileEditor.tsx#CharacterProfileEditor`：性格、目标优先；外貌、偏好、经历等采用多行输入，性别保留短输入；保存、冲突核对和草稿协议继续走原入口。
- `frontend/src/features/story/material-fields/MaterialFieldsSection.tsx#MaterialFieldsSection`：资料阅读页传入 `defaultExpanded`，扩展属性紧跟专用档案、默认展开且可收起。增加读取状态，加载中或读取失败不报告空属性；取消内层横向缩进，与档案正文对齐。
- 无后端 API、schema、正典资料内容或授权策略变更。现有用户未提交改动予以保留，本轮未提交 Git。

## 验证

1. 首轮 RED：
   `npm --prefix frontend test -- src/features/story/EntityDetailPanel.test.tsx src/features/story/character-profile/CharacterProfileEditor.test.tsx`
   新增 3 个用例按预期失败（缺内容切换入口、长设定仍为单行输入）。
2. 扩展属性 RED：
   `npm --prefix frontend test -- src/features/story/material-fields/MaterialFieldsSection.test.tsx src/features/story/EntityDetailPanel.test.tsx -t '资料阅读页可默认展开|先读设定'`
   **2 failed**，未提供默认展开能力；实现后在资料模块回归中通过。
3. 最终资料模块：`npm --prefix frontend test -- src/features/story`
   **52 files / 368 tests passed**。
4. 最终构建：`npm --prefix frontend run build`（含 typecheck）通过，346 个生产文件 map 检查与源码 digest 写入通过。
5. 最终浏览器门禁：
   `npm --prefix frontend run test:browser -- story-material-layout.spec.ts entity-timeline.spec.ts story-face.spec.ts material-fields.spec.ts material-types.spec.ts material-templates.spec.ts --grep '资料卡可以编辑|资料版本冲突|组织、世界规则|地点卡显示|局部图按当前|author timeline|设定采用段落|搜索与整行|390px 详情|新建资料按钮|属性|字段|模板|资料类型'`
   **13 passed**。覆盖默认展开与顺序、深浅色正文及标签对比度 ≥4.5、1440/916/390px 无横向溢出、设定草稿跨面保留、名称简介编辑、版本冲突、关系搜索、局部图跳转、时点、字段提升、模板与自定义类型链路。
6. `git diff --check` 通过。

本轮还运行了完整前端 `npm --prefix frontend test`：**1666 passed / 22 failed**。失败分布在 App、Agent Composer/Timeline/KnowledgeScopePicker、agent service、ProjectShell 和设计守卫。设计间距守卫当次同时指出本轮新增的 `StructuredProfileEditor.tsx: space-y-1.5`，已改成 `space-y-2`；该修正之后跑了上述资料回归和浏览器门禁，未再次运行完整前端。因此不把完整前端报告为通过，也未用未经验证的回滚对照判定其它失败的来源。一次资料模块并行运行中工作流候选用例失败，未改该模块，最终重跑 368 项通过。

执行期恢复项：项目内 impeccable context 脚本报 `Cannot find module '<REPO>/.agents/skills/impeccable/scripts/context.mjs'`，改用已安装技能的绝对路径读取产品上下文成功。一次浏览器启动因更新测试文件触发 dist-staleness 拒绝，重新构建后门禁通过。首次扩展后的数字校验测试依赖了加载期间错误的空状态，改为等待真正返回的数字字段再编辑。

## 截图与剩余观察

[evidence/story-materials-simplification/](evidence/story-materials-simplification/) 保存最终 1440px 浅色、916px 深色、390px 深色浏览器验收截图，以及当前本地刘三资料的真实页面截图。用户页面只做读取与导航，编辑/保存验证均在浏览器门禁创建的临时 vault 中完成。

本地刘三有一个扩展属性的值直接存着实体 ID；首次简化时尚未核对其字段定义，保留原值。下述追加修复已确认它是引用类型并补齐名称解析。

## 追加：引用字段名称解析

作者圈出「所属势力」里的实体 ID。通过只读 API 核对：该字段的 `value_type` 实际为 `reference`，目标资料是本项目中的「丹药铺」（kind 为地点）；此前报告把它称作文本属性不准确，已更正。存储稳定 ID 正常，遗漏在于 `fieldTextPreview` 对除长文本外的类型一律原样显示，引用没有名称解析。

新增 `frontend/src/features/story/material-fields/MaterialReferenceValue.tsx#MaterialReferenceValue`，仅为引用类型、非空字符串值读取对应资料名称。请求显式携带当前 `project_id`，核对返回的项目和目标 ID；项目/目标切换时不显示旧名称，迟到结果丢弃。普通文本和数值仍走原来的展示。此变更不写值、不变字段定义、不替作者调整「所属势力」的语义或目标。

读取中、失败、无权限和目标不存在/不可访问有文本状态与重试。目标改名后重开/刷新资料展示新名称，引用 ID 保持稳定。现有编辑表单保持原协议；本次范围是阅读态的引用显示。

验证：

- RED：`npm --prefix frontend test -- src/features/story/material-fields/MaterialFieldsSection.test.tsx -t '引用属性显示|引用资料读取失败'`，新增 **2 failed**（名称未解析、没有引用读取失败/重试状态）。
- 聚焦 GREEN：`npm --prefix frontend test -- src/features/story/material-fields`，**5 files / 41 tests passed**，含同项目名称、普通文本不被误解析、不发生写入、不存在、异常重试、错误返回项目/目标、跨项目迟到请求。
- `npm --prefix frontend run build`（含 typecheck）通过。
- `npm --prefix frontend run test:browser -- material-fields.spec.ts story-material-layout.spec.ts`，**6 passed**。新真实后端用例验证名称解析、改名后重开、ID 与资料版本不因阅读而变化；原字段提升和响应式阅读门禁继续通过。
- `npm --prefix frontend test -- src/features/story`：**374 passed / 1 failed**，失败为此前同样间歇出现的资料工作流候选用例。没有修改工作流模块；单独重跑 `npm --prefix frontend test -- src/features/story/StoryMaterialWorkflowPanel.test.tsx`，**8 passed**。不把并行的 375 项命令记录为全绿。
- `git diff --check` 通过。未重跑完整前端或 Python，本轮无后端修改。

真实作者页面已经重载并核对「所属势力 丹药铺」，截图为 `evidence/story-materials-simplification/reference-name-fixed.png`。作者项目只读，创建引用及重命名验证均发生在浏览器门禁临时 vault 中。
