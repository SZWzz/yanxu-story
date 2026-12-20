# M 当前基线与低保真交互稿

更新：2026-10-01。状态：M01 已完成；源码、文档和合成夹具已盘点，产品界面未改。M02-A 状态以开发档案为准。

## 1. 当前代码基线

- Git：main，HEAD 与 origin/main 同为 43aff01f0b02741cb06d9c01fa24f43f739a629d；开工时没有已跟踪或未跟踪工作区改动。未暂存、提交、推送或改写分支历史。
- 构建入口：唯一 backend.main:app；浏览器工作区为 `frontend/src` 构建到 `frontend/dist`。Story 数据库 schema v2，Agent schema v9（`backend/schema_versions.py`）。
- 主壳层：`frontend/src/shell/ProjectShell.tsx#ProjectShell` 管理项目/任务侧栏、对话及按需文稿 dock；`frontend/src/shell/AgentWorkspace.tsx#AgentWorkspace` 目前在任务标题行放置“故事资料”“交付”“打开文稿”三个按钮，前两者切换当前主面板，“打开文稿”打开既有右侧文稿工作区。
- 故事区：`frontend/src/features/story/StoryPanel.tsx#StoryPanel` 主要分为人物与地点、关系、故事线；事实、记忆、历史在“高级资料”下。实体详情显示来源、关系和事实；实体 API 有新建和 PATCH，但详情卡尚无统一编辑闭环。关系列表与实体选项加载路径不同。
- 数据 owner：`backend/story_state.py#StoryStateStore`（故事结构化记录）、`backend/document_service.py#DocumentService`（项目 Markdown 文件与有条件保存）、`backend/story_review.py#ReviewService`（审稿/发现/提案/提交）、`backend/story_jobs.py#DurableJobService`（故事任务）、`backend/agent_store.py#AgentStore`（会话、工具操作、成果和事件）。
- 环境：Node v24.16.0 / npm 11.13.0 可运行，`frontend/node_modules` 存在。项目 `.venv/Scripts/python.exe` --version 在 Python 启动前失败：uv trampoline failed to spawn Python child process; Caused by: permission denied (os error 5)。Codex bundled Python 3.12.14 可启动；M01 合成夹具已用它执行。该替代仅用于标准库文档检查/临时夹具，不冒称项目 venv 或完整测试等价。

## 2. N10 交接与前置状态

计划索引、docs/implementation/n-acceptance.md、docs/implementation/n-handoff.md 与 DEV-20261001-098 一致：N01–N10 已验收关闭。最终 P06 A 两次 long-turn P95 为 79.719 ms / 78.385 ms，固定 80 ms 门通过；P06 B delta P95 为 44.669 ms，固定 50 ms 门通过。全量 Python 证据为 1852 passed、4 skipped、1 warning，vaultguard clean；前端 typecheck、695 Vitest、build、99 browser tests 通过。此为 N10 已提交证据，不是本轮重跑结果。

N08 合并评测中的 vaultguard 曾在不同 `tmp_path` 用例窗口报告 `story.sqlite3-shm` mtime 变化，合并轮不记为 clean；四项候选复跑通过，单独复跑的分页竞态用例 vaultguard clean，变化来源未确认。N10 最终完整快照全量复验 vaultguard clean。此历史不阻断 M01，但不得把 N08 合并轮改写为 clean，也不推断 mtime 报告来源。

M01 保留两个明确边界：真实用户 vault 不读写；真实 Provider canary 与 RET 退役均不执行。M01 只做只读源码核对与一次独立临时 vault 合成夹具。

## 3. TODO-001–013 现状盘点

“部分”表示当前代码提供相关数据或基础交互，但尚未满足 M 计划的完整作者闭环；本表不是阶段退出声明。

| TODO | 当前状态 | 代码/证据基线与缺口 |
| --- | --- | --- |
| 001 收起图标轨道 | 部分 | `frontend/src/components/ui/SidebarNav.tsx#SidebarNav` 有折叠按钮和现有入口；折叠时隐藏内容离开 Tab 序列。`frontend/src/components/ui/SidebarNav.test.tsx` 覆盖焦点可达和折叠状态；M02-A 仍需按目标视口复核裁切、大小、间距与入口辨识度。 |
| 002 布局参考评估 | 部分 | ProjectShell 保留任务对话与按需文稿 dock 的三面工作区；F01 的窄屏与 dock 保护仍是基线。M01 本文记录采纳/不采纳点，不重做品牌或整体工作区。 |
| 003 双入口迁移 | 缺失 | AgentWorkspace 当前把“故事资料”“交付”留在中央标题行，SidebarNav 未提供这两个入口。M02-A 才迁移；“打开文稿”及现有侧栏文稿入口必须保持原样。 |
| 004 故事资料层级 | 部分 | StoryPanel 已把事实/记忆/历史放在高级入口，并使用稳定 ID、服务端搜索和分页；关系、事件、故事线仍分散在不同面，M02/M06 尚未统一到资料卡。 |
| 005 通用资料卡 | 部分 | 后端已有实体、关系、事实、事件、认知等独立 owner；当前 UI 可新增若干记录，但没有覆盖八类的同一查看/编辑/保存/取消闭环。 |
| 006 目标审稿 | 部分 | ReviewService、audit/finding/waive/proposal 与提交 gate 已存在；章节目标冻结、作者逐项选择、确认快照与修稿候选的完整 UI/版本合同仍待 M04。 |
| 007 上下文分层 | 部分 | `backend/context_prep.py`、`backend/context_builder.py`、RAG 与 source/scope 机制已有预算和来源身份；M03 仍需让事实、计划、定稿、未确认候选及派生摘要在同一实际输入 manifest 中可区分。 |
| 008 段落修稿 | 部分 | 有差异域工具和 artifact apply 的 revision/fingerprint 防覆盖；未见小说段落拆合对齐及局部接受的工作流闭环。 |
| 009 失败候选恢复 | 部分 | Agent 持久事件、故事任务 lease 与 outcome_unknown 已有恢复合同；这不等同于失败后把已显示正文作为独立候选供作者取回、检查和决定续写。 |
| 010 章节任务入口 | 部分 | Agent task/item 可关联章节；当前主面板没有按章节展示目标、资料来源、草稿状态和下一步的轻量入口。 |
| 011 故事线证据视图 | 部分 | threads、nodes、events、positions、roadmap/progress API 已存在；缺按章节浏览并跳回正文证据的作者主路径。 |
| 012 提交与文件写出恢复 | 部分 | DocumentService 有 fingerprint、operation ID/status；Story Commit 及备份恢复也有固定测试。仍需 M01 矩阵核对 DB 已提交、磁盘写失败、响应丢失、重启、重复请求和快照变化，并确认 UI 的重读/重试出口。 |
| 013 创作指导与输出协议 | 部分 | Agent prompt、工具 schema 与服务端权限/输入校验已有不同 owner；目前未形成作者可编辑指导与程序固定协议的单一、可回查配置闭环。 |

M01 核对的直接缺口已分配给 M02：实体/关系 PATCH 直接更新结构化行，现有 PATCH 路由没有同步 Markdown；关系、事实、事件与认知等若干列表当前没有统一分页上限。它们属于 TODO-005 的写入与规模边界，不授权建立第二份数据源。见 `m-contracts.md` 与 `DEV-20261001-099`。

A01–A05 独立路线文件未在当前 GitHub 仓库的 docs/ 下找到；M 计划与计划索引仅保留其编号及已知重叠。此缺失不构成开工授权，也不据此取消未重叠工作。RET 计划只读复核；本阶段没有删除、迁移或改变兼容面。

## 4. 可复现临时 vault 夹具

运行 `python scripts/m01_synthetic_fixture.py` 会在系统临时目录创建一个独立 vault、写入三份 project-scoped 合成数据，再由 `TemporaryDirectory` 自动清除。脚本不解析 backend.main runtime、不接受真实项目路径、不访问 data/.storyide/；项目名和内容均为虚构。

2026-10-01 在 Python 3.12.14 bundled runtime 的实际输出：

| Profile | entities | relationships | facts | events | storylines | cognitions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| empty | 0 | 0 | 0 | 0 | 0 | 0 |
| typical | 8 | 4 | 3 | 4 | 1 | 1 |
| single-page ceiling (200) | 200 | 200 | 200 | 200 | 0 | 0 |

200 是当前 UI 对单个筛选结果发出的既有大页读取值（不是服务端硬上限）；M02 将统一分页并在服务端将单页硬限定为 200。该夹具建立空、典型和当前单页边界的数据形状，不是性能报告、真实 vault 覆盖证明或 UI 实测。

## 5. M01 低保真流程与状态表

固定流程：从故事资料搜索或新建 → 选中稳定 ID → 同一卡片查看基础资料和精简人物认知摘要 → 明确进入编辑 → 保存或取消 → 返回卡片并显示来源与结果。八类共用同一外层动作；类型字段按记录 owner 投影，关系与事件仍由独立领域记录保存。补充设定、证据历史与图表按需展开。

    ┌资料入口 / 搜索 / 新建┐  ┌统一卡片──────────────────┐
    │ 分组和类型筛选        │  │ 名称 · 简述 · 类型字段   │
    │ 分页资料列表          │→ │ 编辑 / 保存 / 取消        │
    │ 无匹配/读取失败       │  │ 相关人物认知摘要（适用时）│
    └──────────────────────┘  │ 来源与保存/冲突状态       │
                              └───────────────────────────┘

| 状态 | 作者看到的结果与动作 |
| --- | --- |
| 首次载入/分页 | 明确载入状态；列表以服务端分页，不把“尚未读到”显示成“没有资料”。 |
| 空项目/无匹配 | 保留“新建资料”入口，分别说明项目为空或筛选无结果。 |
| 读取失败 | 显示失败对象及重试入口；不以空列表伪装成功。 |
| 已选中/仅查看 | 显示稳定来源、类型和适用认知；非人物对象只列相关人物认知，不赋予对象自身 POV。 |
| 编辑中 | 本地草稿尚未写入；切换资料、任务或项目前提醒保存/继续编辑/丢弃，项目迟到响应不得污染当前项目。 |
| 保存中/已保存 | 一次明确保存动作；收到 owner 确认并重读版本后才显示已保存。 |
| 版本冲突 | 保留作者草稿，显示当前版本并提供重载/比较；不自动覆盖或丢弃。 |
| 结果未知 | 保留草稿并先核对操作状态/重新读取；核对前不普通重试。 |
| 取消/删除 | 取消不写盘；删除需明确确认、当前 revision 和可恢复记录。 |

### 视口基线

| 视口 | 现有壳层行为 | 低保真目标与验收点 |
| --- | --- | --- |
| 1440×900 | 任务栏展开宽 240px、折叠 36px；对话和文稿 dock 可并排。故事资料/交付当前在任务标题行。 | 左侧故事资料/交付入口清楚可达；列表与详情并列，主卡无需常驻高级筛选；文稿两处原入口语义不动。 |
| 1024×768 | 宽度低于 1280px 时任务栏自动折叠为 36px；作者展开时成为浮层。文稿 split 受现有 pane 最小宽度保护。 | 两个新入口不挤压任务区；选中卡片后仍可返回列表；focus ring、折叠轨道和滚动不裁切。 |
| 390×844 | 单面板模式；窄屏展开的任务侧栏浮为 drawer。dock 打开时用“任务/文稿”切换，不并排挤压。 | 新入口在 drawer 中有文字或等效名称；资料列表与详情纵向/顺序切换；没有页面级横向溢出，返回后焦点落回原资料项。 |

浅色/深色主题继续由既有 theme owner 控制。鼠标、键盘和屏幕阅读器走同一语义动作；导航使用可访问名称和可见焦点，编辑取消/保存后的焦点恢复沿用既有按钮和列表语义。M01 是代码与状态原型，没有生成或伪称 1440/1024/390 的浏览器截图。

## 6. M01 未关闭项及验证边界

- `OPEN-018` 仍待作者裁定“前文/谁在谁前面”是稿件载体顺序还是故事位置顺序。M01/M02 不使用含糊的“前文”；M03/M06 使用前须有明确合同。
- M01 不执行产品测试或真实 Provider canary。N10 已有测试数字均引用验收档案，不当成本轮复跑。
- 项目 venv 启动器错误如上；后续若仍不可用，按 AGENTS 记 exact error 并使用最强可用的静态/聚焦验证。
