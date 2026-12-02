# H50 最终验收报告（M1 / M2 / 发布就绪）

生成时间：本轮收尾；HEAD `d36fc83`，工作树含本轮新增（未暂存、未提交、未推送）。

2026-10-31 更正：①"浏览器失败的主因是可访问名重复"这一归因**已过期并被证伪**——同目录
`H50-13-ac51-sidebar-queries.md` 记录：把作者整棵工作树镜像进隔离 worktree 后，对 11 个 spec 做
`getByLabel('搜索对话') → getByRole('searchbox', {name:'搜索对话'})` 机械替换，结果与未替换同为
192 passed / 37 failed，完全一致；真实签名以 `locator.fill` 超时为主，指向侧栏搜索面板在 0.6.0 里
未真正展开（属作者未提交的 `frontend/src`），需作者确认是进行中还是回归；AC51 仍为待验收。
②R-H50-01…04 四项实现缺陷已按独立复核修复（反例 5/5 转绿），见
[复核修复记录](../reviews/2026-10-31-h50-review-fixes.md)。

## M1：兼容升级（H50-00–02）— **完成**

| 项 | 证据 |
| --- | --- |
| 正式制品 | wheel `7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee`，来源提交 `c6f8dca`，PyPI/Release/tag 三方一致 |
| 依赖/锁/守卫 | `requirements*.txt`、`pyproject.toml`、`hash lock`、`scripts/harness_artifact_pins.py` 同步；venv 仅从仓库内 wheelhouse `--no-index --no-deps` 换装 |
| 取消合同 | `tests/agent_runtime/test_h50_cancellation_boundaries.py` 3 passed；宿主 `completed→canceled` 缺陷已修 |
| 安装形态 | HA00 `missing=[]`、HA01 树外安装 failed=0、`ymc_packaging_proof` 9/9 |

## M2：新能力接入（H50-03–14）

| 任务 | 状态 | 关键实据 |
| --- | --- | --- |
| H50-03 控制 ADR/port 探针 | 完成 | 16/16 claims；`docs/architecture/adr-h50-host-control-store.md` |
| H50-04 同库控制存储 | 完成 | 18 用例：原子准入/回滚/跨进程 fence/只读预检/备份纳入；另修 WAL 恢复缺陷 |
| H50-05 部署生命周期 | 部分 | 冻结身份跨进程同指纹；关闭后 `deployment_closed` 拒绝（缺陷已修） |
| H50-06 执行绑定派发门 | 部分 | 撤权/漂移/关闭三重拒绝 + `before_model_dispatch` 抛异常接线（零 Provider） |
| H50-07 typed 预算 | 部分 | 唯一账、plan+task_root 覆盖、预留→执行→结算/释放、旧账迁移幂等、replan/retry 不刷新 |
| H50-08 计量 | 部分 | 额度 1 时第二次派发零调用；重放零重计；unknown 不退款；阶段事实 + 真实子进程崩溃 |
| H50-09 Step context | 部分 | source adapter（TTL 时点）、manifest 组装/落库/**请求前提交**/**逐字节即实送** |
| H50-10 计划控制 | 完成（后端） | 真实 HTTP 闭环 + 冲突/外项目/撤销/过期；审批≠工具审批的结构性证据 |
| H50-11 调度/验收 | 部分 | claim→run→Task→验收→下一步；两步计划按依赖跑完；崩溃五态判定 |
| H50-12 故障/outbox | 部分 | outbox 恰好一次 + 跨进程持久化 + 投递前崩溃重投；取消链 settle→finalize |
| H50-13 界面投影 | 部分（后端） | 预算/验收/步骤三类只读投影 API；前端组件未做 |
| H50-14 生命周期/发布 | 部分 | 恢复不自动执行；项目删除清理 11 类表；sidecar build+smoke 0；arm64 DMG 147MB；core-only 演示 0 |

## 门（当次真实结果）

- H50 全套 + `tests/agent_core`：**315 passed**
- 删除/隔离/备份/恢复：**42 passed**；备份门单跑 **48 passed**
- 桌面壳单测：**69/69**；`docker compose config --quiet`：exit 0
- 前端：`typecheck` exit 0；单测 **1720 passed / 21 failed（0.6.0 既有）**；浏览器门 **191 passed / 38 failed**
- 性能：§3.2 预算窗口 exit 0（首跑因 load1 2.256 判环境阻塞）；生成→交付窗口 socket 超时（工具侧，未判通过）
- 真实 provider canary：**exit 3 `provider_auth_failed`（HTTP 401）** —— 凭据存在但无效/过期，按约束记为环境阻塞，未伪造成功

## 发布就绪判定

**未就绪**，三条硬缺口：

1. 真实 provider 认证失败（401），执行路径只能在脚本化模型上验证；
2. 前端 37–38 条浏览器失败的真实成因**尚未归因到产品代码**："可访问名重复"假设已被 11 个 spec 的
   机械替换实验证伪（结果完全相同）；现有证据只指向"侧栏搜索面板未真正展开"，而那条路径在作者未提交的
   `frontend/src` 里，既不能算缺陷也不能算预期，需作者确认后才能在门里表达（判为回归或显式标记预期失败）。
3. AC46（真实远端 receipt 前崩溃）无环境可测；AC51（前端交互回归）需要改用户工作树。

## 工作树与分支

- 主工作树：新增未跟踪文件 + 本轮改动，未暂存/未提交/未推送；`frontend/src` 未改动
- 新分支：`h50/ac51-frontend`（worktree `../yanxu-h50-frontend`，基于 `d36fc83`）—— 用于隔离后续前端修复，
  但它**不含**作者未提交的 0.6.0 UI，因此无法承载本条缺陷的复现
