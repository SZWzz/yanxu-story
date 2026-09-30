# StoryIDE 后端整理交接：R → N

状态：R01–R09 已收口；DEV-079 独立复核发现的 R02 app 路由隔离、R07 删除恢复和 R09 慢流刷新问题均由 DEV-080 修复并重验。当前全量 Python **1734 passed**，本轮正式 P06 A/B 满足固定预算。N01 尚未启动。实施过程见[开发档案](../DEVELOPMENT.md)，逐模块调用者和原始合同见[后端合同台账](backend-organization-contracts.md)，复核发现见[R 审查报告](r-plan-review-20260929.md)。

## 1. 最终职责图

```mermaid
flowchart TD
    CLI[storyide / backend.cli:main] --> APP[backend.main:app]
    APP --> BOOT[bootstrap: config + AppRuntime + lifespan]
    BOOT --> HTTP[http: dependencies + errors + routers]
    HTTP --> USE[Project / Document / Story / Agent use cases]
    USE --> STORE[project_context + SQLite stores + file adapters]
    CLI2[storyide-mcp / mcp_server:main] --> MCP[MCP host]
    MCP --> AGENT[AgentService + authorization/journal gateway]
    HTTP --> AGENT
    AGENT --> TOOLS[agent_tool_* adapters + unique tool catalog]
    AGENT --> CORE[agent_core: model loop]
    AGENT --> RUNTIME[agent_runtime: provider, checkpoint, protocol, projection]
    APP --> UI[frontend/dist from frontend/src]
```

运行时仍只有 `backend.main:app` 这一套 ASGI 应用和 `/` 工作区。`backend/bootstrap/` 负责配置快照、每 app 的 `AppRuntime` 与唯一 lifespan；路由只负责协议转换和依赖注入。用例/服务负责项目、文稿、故事和 Agent 操作，持久层继续由现有 SQLite Store 与文稿文件恢复协议支撑。Agent 的通用循环留在 `agent_core`，宿主/provider/checkpoint/事件协议留在 `agent_runtime`，故事工具通过 `agent_tool_*` adapters 接入唯一 gateway。

## 2. 公开入口与迁移/兼容对照

| 入口或兼容面 | 当前归属 | 调用者与处置 |
| --- | --- | --- |
| ASGI `backend.main:app` | `backend/main.py` 组合 `bootstrap` 与 `http.routers` | `uvicorn`、CLI、部署和发行检查持续使用的唯一应用入口。`create_app(snapshot)` 供隔离测试构建独立 app。 |
| `storyide` | `backend.cli:main` | 安装后的 console script；仓库内 `python run.py` 保持开发入口。CLI 复用 `backend.main.config` 与同一配置链。 |
| `storyide-mcp` / `python -m mcp_server` | `mcp_server:main` | MCP 独立宿主按需调用 Agent 能力；导入不创建第二个 Story 应用或 `StoryStateStore`。 |
| `backend.main.config` | `bootstrap.runtime.ConfigProxy` | 暂时保留给 CLI、API 测试的配置 seam。CLI 改为显式 runtime config 且测试全部迁到 app factory/依赖覆盖后才可移除。 |
| `backend.agent_tools.build_story_tool_registry` | `agent_tools` 唯一授权/journal gateway | `AgentService` 是唯一生产 registry caller；core demo、R01 probe 与测试也使用它。替换前必须证明唯一新 owner 和无授权旁路。 |
| `backend.utils.save_uploaded_image` | facade 指向 `attachment_service` | 保留旧 Python callers/tests 的导入路径；HTTP workspace 已直连附件 owner。公开兼容期限与下游调用者迁移后再删。 |
| `backend.main._sweep_stale_archives` | 注入 `archive_service` 的 lifespan hook | bootstrap 测试替换该 seam；直接绑定 owner 且迁移测试后才删 wrapper。 |
| `backend.main.save_uploaded_image` | 已删除死重导出 | R08 仓库调用点审计未发现使用者；正式附件入口仍是 `backend.utils` facade 或 `attachment_service`。 |

R01 使用同一探针比较修复后固定树与整理树：240/240 路由核心、依赖 callable 名、35/35 环境变量集合和行为快照相同。544 个原始文本差异均由模块归属移动分类；唯一公开行为差异是 R03 已登记并由测试保护的 Agent SSE OpenAPI media type 修正为 `text/event-stream`。工具定义目录仍为 76 项；没有新增数据库 schema 代次或第二个公开 API。

## 3. 事务、资源与权限所有者

| 资源/不变量 | 唯一责任边界 | 交接约束 |
| --- | --- | --- |
| 配置与 Provider 快照 | `bootstrap/config.py` → 每 app `AppRuntime.snapshot` | HTTP、CLI 共用解析链；密钥不写入项目库、项目备份或日志。 |
| 应用启动/停止 | `bootstrap/lifecycle.py#create_lifespan` 与 `LifecycleHooks` | 一个 lifespan 按顺序准备目录、启动插件、清理孤儿归档、恢复 job、启动索引、恢复 Agent；停止时关闭 Agent、等待本实例索引任务、停止插件。 |
| 项目与 cache | `project_service.py`、`project_context.ProjectContextRegistry` | 缓存隔离键包含规范 vault root 和 project ID；删除先验证路径，再清项目行/文件，最后失效缓存。 |
| 文稿文件 + SQLite | `DocumentService`、`DocumentStore` | `DocumentService` 拥有 CAS、写入日志与恢复；跨文件/数据库窗口保持显式结果和 `unknown`，不得由路由或工具复制第二套提交逻辑。 |
| 故事事务与 schema | `StoryStateStore` 及故事用例 | Store 拥有 schema 初始化和连接事务；用例协调正典/Story Commit/失效等原子边界，子协作者共用连接，不各自 `commit`。 |
| Agent 回合、审批与历史 | `AgentService`、`AgentStore`、唯一授权/journal gateway | session/turn/request ID、批准绑定、operation 参数 fingerprint、恢复与事件投影保持宿主协议；输出先 staging，作者批准后才应用。 |
| Provider/core | `agent_runtime` 与 `agent_core` | core 不承载故事业务；Provider 不可用、超时、无效输出、取消与 unknown 保持为显式终态。 |
| ZIP 备份/恢复 | `project_backup_service.py` + `story_backup.py` | 以单 project 为边界；验证目标路径、归档 manifest 与 legacy 恢复形状；provider secret 不进入备份。 |
| 上传附件/下载临时文件 | `attachment_service.py` / `archive_service.py` | 附件路径先做 containment 检查；归档下载临时文件按 owner PID 与年龄回收；HTTP 层不另管临时文件。 |
| 公开分享 | `sharing` router 与 share service | bearer token 是公开链接授权面，与作者 API 身份认证分开；撤销与项目解析仍由服务端处理。 |

## 4. R09 验证结果

| 门 | 结果 |
| --- | --- |
| Python 全量 suite | DEV-078 阶段验收为 **1728 passed, 1 skipped, 1 warning in 184.32s**；DEV-080 修复后在当前工作树 **1734 passed, 1 warning in 183.65s**，vaultguard clean。唯一 warning 是 Starlette/AnyIO `BlockingPortal` 弃用提示。 |
| R 复核修复 | DEV-079 的三个独立复现 **3 failed** 后转为通过；默认 app 先启动插件、factory app 未安装该插件时返回 404。项目删除失败后可跨 runtime 恢复，待删 ID 在清理完成前不可复用；SQLite 已提交但行数记录中断时返回 `deleted_rows: null`。Provider 首段立即发出，后续正文最多等待 50 ms，宿主小增量同样有定时刷新。相关回归在最终全量 suite 中通过，vaultguard clean。 |
| K 审查修复复现 | `docs/implementation/k-plan-review-repro-20260928.py`：**6 passed**，vaultguard clean。 |
| 前端 | typecheck 通过；Vitest **53 files / 665 passed**；Vite build 通过，仍提示主 JS chunk 大于 500 kB。 |
| 浏览器真实宿主 | **98 passed**；生产构建 + throwaway vault，含临时项目作者流程、授权写入、撤销/恢复、Agent 断线重连与 1,000 文稿/消息性能场景。7 个离线浏览器库在本轮均可用。 |
| 旧 schema 迁移 | `67269ee` 旧树 → 当前 `7df5732`：**8 条迁移规则全过**；旧表/行/提交保留，schema 1 升到 schema 2，新位置/认知/披露可写。仅操作合成临时库。 |
| Agent 遗留 vault 跨树回放 | 旧 `fb2e21e` 造库、旧树与当前树分别读取同一临时库，26 格比对、未分类差异 **0**；审批卡读回并续跑，StubProvider 本地运行。新增 `memory_scope`、会话 `attention` 与流式增量按窄形状登记。未知事件、重复 scope 事件和未审会话字段回归判红。 |
| R01 公共合同复核 | 同一字节探针顺序比较固定树 `7df5732` 与当前树：`240/240` route core、`76/76` 工具定义、35 个环境变量集合，以及 DB/schema/backup shape 相同。依赖/环境读取模块归属、import graph、symbol inventory、lifespan 调用名的差异是 R 模块迁移；OpenAPI 唯一项是已登记的 SSE media type 更正。最终模型输入带上 K 修复要求的事件细节。并发文稿写入探针当前 8/8 落盘；固定树样本受 SQLite 竞争影响，作为观察值单列。当前 hash：contract `a9bc9478aa9d9cadc2bab217fea15d59ff8b50caccd6df0ef7da46ca4d14c4ab`，behavior `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。 |
| 干净发行物 | release-paths **20 passed**；wheel 含显式包中 **117/117** 个 Python 模块、0 遗漏；仓库外安装后的 CLI/MCP、health、临时项目/会话写读均通过。 |
| Docker / 核心 demo / 文档锚点 | `docker compose config --quiet`、`scripts/p10_core_only_demo.py`、`.venv/bin/python scripts/docs_anchor_check.py`（2830 项，坏引用 0）、mutation anchor preflight（382 项，坏锚点 0）与 `git diff --check` 通过。 |
| K01 上下文基准 | 五轮中位数均在 K10 固定预算内：续写 **383.6/400 ms**、改写 **344.0/350 ms**、连续性 **98.4/335 ms**、规划 **350.3/355 ms**；100 条建立/探测 **539.6/188.2**（≤650/190），1,000 条 **3501.8/595.3**（≤4300/650），10,000 条 **32920.8/4701.8**（≤40000/5400）。改写单轮最大 351.8 ms、100 条探测最大 191.1 ms 略超，但 K10 口径按五轮中位数裁预算。全部报告隔离有效、真实 vault 哈希前后为空/未触碰；首个相对 `--out` 调用写完后只在展示相对路径时抛异常，改用绝对路径的完整采集退出 0。 |
| P06 A：`STUB_DELAY=0` | DEV-078 阶段窗口 peak **1.711**；DEV-080 复核窗口 peak **1.863/2.0**，短/长各 n=104。首事件 P95 **26.159/26.700 ms**（≤40 ms）；整回合 P95 **69.764/77.837 ms**（长答≤80 ms）。一次前置窗口 peak **2.122** 超安静阈值，已保留并明确排除；未调整阈值。零延迟桩不具生成→交付预算资格，eligible=false。 |
| P06 B：`STUB_DELAY=0.25` | DEV-078 阶段窗口 peak **1.398**；DEV-080 复核窗口 peak **1.999/2.0**，漂移 **0.165 ms**、n=104 回合/416 个进度配对，ID 错配/时钟异常均为 0。进度交付 P95 **25.014 ms**；正文生成到交付 P95 **38.193 ms**、worst **41.989 ms**，均满足作者固定 ≤50 ms。 |
| 同条件 R 前对照 | 固定树 `7df5732` 的旧有效样本中，A 长答整回合 P95 **140.815/144.485 ms**，B 进度交付 P95 **63.769 ms**；早期 R 样本也曾超过预算。DEV-078 优化后窗口在相同 4×27 参数和原阈值下通过，当时首事件 POST 段差异已消失。DEV-080 修复复核缺口后的当前 A/B 新窗口见上两行；失败安静条件样本保留并排除。 |

性能口径仍按窗口分别判定：A 使用 `P06_STUB_DELAY=0`、short+long、4×27 回合、每进程丢 1 个；B 使用 `P06_STUB_DELAY=0.25`、short、同样 4×27。阈值未调整。DEV-080 报告为 `r-review-formalA-retry1-20260929.json` 与 `r-review-deliveryB-20260929.json`；首次 A 的安静条件失败样本 `r-review-formalA-20260929.json` 保留为排除记录。A/B 报告使用本机 StubProvider、临时 vault、真 uvicorn/socket/SSE，能证明当前路径符合固定本机预算，不代表真实 Provider 或其他机器体验。

**交接状态**：R09 的性能与全链路门已通过，本文件与[开发档案](../DEVELOPMENT.md)共同记录 R→N 交付。N01 尚未开始；交接只提供能力候选，不替代 N 计划的开工记录。

## 5. 限制与 N01 输入

截至 DEV-080 最终验证，R 实施没有尚待转交的授权、CAS、项目隔离、删除恢复或发行正确性缺陷；本轮复核的三个缺口均已关闭。R09 已关闭；N01 尚未开始，后续可按新计划评估以下能力缺口：

- 多目标任务和可续用的持久摘要；
- 批量任务进度；
- 产物的来源/变更谱系；
- 容量与运行观测；
- 事件保留与恢复策略；
- 评测集、质量度量与版本升级流程。

本轮未运行真实 Provider canary，也未读取或变更真实 `data/.storyide/`，未验证 Windows。真实模型质量仍需独立凭据/额度授权；synthetic、StubProvider、wheel 临时 vault 与浏览器 throwaway vault 不能替代该质量验证。原共享工作区保留 25 个未入索引 backend 模块及既有 staged/unstaged 改动，因此 clean-index 与 wheel 证明在独立、保留 Git 历史的临时快照完成，没有调整用户 index。
