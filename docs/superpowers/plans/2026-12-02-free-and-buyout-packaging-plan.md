# 免费版与买断版：功能切分与授权落地

- 日期：2026-12-02
- 状态：**待作者裁定**；本轮只编制方案，不改生产代码
- 上游结论：本会话“Pro 不覆盖推理额度”的裁定 + [用户模式与独立服务端路线](2026-09-07-user-mode-server-platform-long-term-roadmap.md)
- 范围：只做 **免费版 + 买断版** 两块；订阅（云/协作）本轮不做，相关能力不预留钩子

## 0. 一句话

**免费版能可靠写完一本书；买断版把自动化开到最大；两档都不含云端、不含模型额度（作者自带 Key）。**

## 1. 为什么订阅押后

订阅在“不含推理额度”前提下的可卖点只剩服务器侧：公网发布、加密异地备份、设备/偏好同步、协作席位。
其中同步与发布都还没实现，协作只有方案。现在开卖只剩“托管工作区”，而托管正文又会与
“服务端不知道作者写了什么”的既有定位冲突（[路线图 §2](2026-09-07-user-mode-server-platform-long-term-roadmap.md)）。

结论：先把买断做出来产生收入；订阅等发布页/同步/协作落地后另行立项。

## 2. 权益矩阵

| 能力 | 免费 | 买断 | 现有实现 |
| --- | --- | --- | --- |
| 文稿、目录、搜索、标签、反链、图谱、模板 | ✅ | ✅ | `backend/document_service.py`、`note_*` |
| 正典、Story Commit、检查点、恢复 | ✅ | ✅ | `story_commit_repository.py`、`story_engine_recovery.py` |
| 确定性诊断 / Story Test | ✅ | ✅ | `story_diagnostics_repository.py` |
| 导出 md/html/epub/docx、本地备份与恢复 | ✅ | ✅ | `story_narrative.py#DELIVERY_FORMATS`、`project_backup_service.py` |
| 自配 Provider + 单会话 Agent（标准工具、写章节需确认） | ✅ | ✅ | `agent_service.py`、`agent_tools.py` |
| 技能导入、上下文预览、会话历史 | ✅ | ✅ | `agent_skills.py` |
| 单章审阅 / 单章诊断报告 | ✅ | ✅ | `story_review.py`、`ChapterReviewReport.tsx` |
| Agent 计划（plan / 预算 / 步骤） | ❌ | ✅ | `agent_plan_service.py` |
| 多智能体与子代理（child runs） | ❌ | ✅ | `agent_child_runner.py` |
| 长任务、批处理、断点续跑 | ❌ | ✅ | `agent_task_service.py`、`story_job_worker.py` |
| 跨会话长期记忆 | ❌ | ✅ | `agent_memory.py`、`story_agent_memory_repository.py` |
| 本地 RAG 索引 + rerank | ❌ | ✅ | `story_rag_index_service.py`、`story_rag_native.py` |
| MCP 外部工具 | ❌ | ✅ | `plugin_host.py`、`mcp_settings.py` |
| 跨项目知识库与共享正典 | ❌ | ✅ | `knowledge_mount.py`、`story_knowledge.py` |
| 桌面安装包、更新、安全修复 | ✅ | ✅ | `desktop/` |

**明确的非卖品**：项目数、字数、设备数硬上限、导出、备份、恢复、确定性检查。
这些要么无成本，要么是信任底线，收钱只会换来差评。

## 3. 划线的三条判据

1. **免费必须能“从零写完一本 30 万字”**：单会话 Agent + 正典 + 导出全在免费档。免费档跑不通一本书，口碑就没了。
2. **买断解锁的是“规模化”，不是“基础能力”**：一次处理多章、多会话、外部系统、全书级一致性。作者写第 200 章时才真正需要它。
3. **任何“数据能不能拿走”的能力永远免费**：导出、备份、恢复、提交历史。这条写进产品页。

## 4. 授权设计

### 4.1 License 文件

`<用户配置目录>/storyide/license.json`（`0600`），**绝不写入 vault、项目备份、Story Commit 或任何导出**——
与现行 identity token 的规矩一致（见 [README](../../../README.md) 身份模式一节）。

```json
{
  "payload": {
    "v": 1,
    "license_id": "yxb_01J...",
    "product": "yanxu-story",
    "plan": "buyout",
    "issued_at": "2026-12-02T00:00:00Z",
    "holder": "作者名或邮箱",
    "features": ["all"],
    "nonce": "…"
  },
  "sig": "base64url(ed25519(payload))"
}
```

- 公钥编译进程序（`backend/licensing.py` 常量），私钥只存在签发机。
- **无到期时间**：买断就是永久，不做“过期降级”，省掉时钟回拨与离线宽限的全部复杂度。
- **不联网、不指纹、不回连**：校验纯本地；换机/重装就是把文件拷过去。
- 设备数（建议 3 台）只写在购买条款里，代码不强制——MIT 下强制没有意义。

### 4.2 状态

| 状态 | 含义 | 行为 |
| --- | --- | --- |
| `none` | 没有 license 文件 | 免费档，不报错 |
| `active` | 签名有效 | 解锁 `features` |
| `invalid` | 篡改/损坏/公钥不匹配 | 降级免费档，界面给“授权文件无法验证”，不崩 |

绝不把 `invalid` 显示成“授权已过期”——那是撒谎，也会让排障变成猜谜。

### 4.3 能力表与闸门

后端新增 `LICENSE_FEATURES`（字符串常量，与前端共用同一份 id）：

```
agent.plans            agent.child_runs        agent.long_tasks
agent.memory           retrieval.local_rag      tools.mcp
knowledge.cross_project
```

- 路由侧统一 `ensure_capability("agent.plans")`：未授权返回 **403 + `license_required`**（沿用现有错误契约：404 用 `project_not_found` 一类 code 的写法）。
- 新增 `GET /api/license`：`{state, plan, license_id, holder, features[], verified}`。
- `/api/config` 增加 `licenseState`，外壳首屏即可决定展示。
- 未授权时**只挡调用，不挡数据**：已有结果、历史会话、索引内容照常可读可导出。

### 4.4 前端

- `LicenseProvider` + `useCapability(id)`；
- 被锁能力在界面上**可见但禁用**，点击打开升级面板（说明解锁什么，不遮挡已有内容）；
- 设置页新增“授权”区块：状态、holder、导入 license、替换、清除。

## 5. 实施里程（全部先写会红的判据）

| # | 内容 | 判据（先红） |
| --- | --- | --- |
| T01 | `backend/licensing.py`：解析、Ed25519 校验、状态机 | 合法/篡改/截断/未知字段/公钥不匹配/文件缺失 6 条 |
| T02 | 能力表 + 快照 + `GET /api/license` + `/api/config.licenseState` | 免费态、买断态、invalid 态各 1 条；快照不落 vault |
| T03 | 后端闸门（plan/child/long_task/memory/rag/mcp/knowledge） | 每个能力 1 条 403 `license_required` + 买断后 200；免费档不受影响的回归 1 条 |
| T04 | 前端 Provider、禁用态、升级面板、设置页授权区块 | 组件测试：无授权禁用且有说明；有授权可点；invalid 文案 |
| T05 | 签发 CLI（`scripts/issue_license.py`，离线签名） | 签出的文件 T01 能验；私钥路径必须显式传入 |
| T06 | 桌面端：license 路径、设置页展示、首次启动无授权不阻断 | 桌面 node:test 1 条 + 打包后文件位置断言 |

T01 可独立合入且默认全免费，不改变任何现有行为——这是本轮唯一可安全先落地的切片。

## 6. 老用户、试用与售后

- **邀请码用户全部 grandfather**：免费赠买断 license，不发公告，直接写进发放名单。
- **不做限时试用**：免费档已经能写完一本书，再加试用只会让“限时”变噪音。
- **退款**：7 天无理由；license 文件不复用（同 `license_id` 重新签发）。
- **发放**：先人工（CLI + 邮件），支付接入另行决定，不进本轮范围。

## 7. 不做

订阅、云托管、公网发布、同步、支付集成、DRM、设备指纹、遥测上报、功能降级计时器。
买断**不含**上述任何一项，以后也不会“补送”——避免老用户被二次收费激怒。

## 8. 风险

| 风险 | 处理 |
| --- | --- |
| 二进制仍可被逆向/打补丁 | 接受。不做 DRM；付费买的是正版更新、内容、支持与省事 |
| 第三方组件许可（MIT/Apache-2.0 等） | 安装包必须随附 `docs/licenses/` 全文与声明，不得移除 |
| 历史版本若曾以 MIT 分发，该版本仍受 MIT | 2026-12-02 起的新版本改为专有；旧快照不可撤回 |
| license 文件被转发 | 接受。`holder` 写名字形成约束；不联网校验 |
| 免费档太强，买断卖不动 | 免费档不放计划/子代理/批处理/RAG/MCP；这几项正是长篇作者的刚需 |
| 免费档太弱，口碑崩 | 第 3 节判据 1 作为发版门禁：用免费档跑一本 30 万字的完整流程 |
| 价格定错 | 首发价 + 早鸟；先内测收集“愿意付多少”再定档 |

## 9. 待作者裁定

1. 买断首发价与正式价（建议内测 ¥199 / 正式 ¥399）。
2. 本地 RAG 与 MCP 是留在买断，还是下放免费（下放会明显削弱买断价值，我建议保留）。
3. 是否把“单章审阅”留在免费（我建议留：它是转化钩子）。

## 10. 许可与分发（2026-12-02 落定）

作者裁定：**本仓库不公开，许可从 MIT 改为专有**。

已改：

| 位置 | 改动 |
| --- | --- |
| `LICENSE`（新增） | 专有声明：未授予默认权利、禁止破解与二次分发、第三方组件各自依原许可、无担保 |
| [pyproject.toml](../../../pyproject.toml) | `license = {text = "Proprietary"}`；classifier 改 `License :: Other/Proprietary License` |
| `desktop/package.json`、`frontend/package.json` | `"license": "UNLICENSED"` |
| [README.md](../../../README.md) | 新增 License 一节：专有、旧副本仍按 MIT、第三方见 `docs/licenses/` |
| `Dockerfile` | llama.cpp 的 MIT 文本改落 `LICENSES/llama.cpp/`，不再顶替镜像根 `LICENSE`；镜像随附 `docs/licenses/` |
| [tests/test_license_posture.py](../../../tests/test_license_posture.py) | 4 条守卫：不许改回 MIT、`LICENSE` 声明、两个 package 为 `UNLICENSED`、第三方 notice 仍在 |

未改，且**不能改**：

- `docs/licenses/` 下的第三方许可全文（beautiful-ui、pi、llama.cpp、oh-story 技能派生等）：
  这些组件仍按 MIT/Apache-2.0 授权，安装包必须随附声明，否则是侵权不是「收紧」。
- `packages/agent-harness` 与其 wheel：独立项目，仍为 MIT；作为依赖打进产品时同样要带 notice。

边界与遗留：

1. **既往版本不可撤回**：MIT 一旦对外分发过某一版，那一版永远是 MIT（本地 `v0.1.0` 标签若曾推送过公网，
   即属此列）。私有仓库未公开则不受影响。
2. `LICENSE` **用英文**（仓库与集成方、SPDX 工具链、第三方审计都按英文读；中文版不是 `LICENSE` 的替代品）。
   中文留给面向终端作者的**用户协议/购买条款**，建议与英文版并存并约定以英文为准；作为格式条款还需在界面上显著提示。
   `LICENSE` 是可执行的产品声明，不是法律意见；设备数、退款、试用期属购买条款，不进 `LICENSE`。
   正式开卖前建议律师过一遍，尤其「禁止反向工程」条款在部分司法辖区不可执行。
3. 贡献者：当前 git 历史全部为同一作者，无需 CLA；一旦接受外部 PR，需先补 CLA/版权转让。
4. 待办：安装包与 sidecar 必须内置 `docs/licenses/`（Electron 打包与 PyInstaller spec 各加一处），
   建议并入 T06 的判据。

