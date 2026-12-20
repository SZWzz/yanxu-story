# R01–R09 实施复核（2026-09-29）

基准：`792ffd1`，实施记录至 DEV-20260929-078。R 的模块拆分与交付已有实际代码和测试证据，本轮不否认这些工作；但发现三项可复现缺口，不支持把 R02/R07/R09 的相关退出条件视为无条件闭合。

## RR-01 / P1：app factory 复制已启动默认 app 的插件路由

定位：`backend/main.py#create_app`、`backend/main.py#_start_runtime_plugins`。

factory 从可变的全局 `app.router.routes` 浅复制路由。默认应用启动后，其插件路由已动态注册；随后创建第二个配置/插件目录不同的 app，就将前一个实例的插件 handler 一起复制过去。

复现：子进程用合成临时配置启动默认 app，第一插件返回 FIRST_PRIVATE_PLUGIN；在默认应用运行时创建没有该插件的第二 app，第二 app 请求同一路径仍 **200**，正文同样是 FIRST_PRIVATE_PLUGIN。现有双 app 测试先创建两个 factory app，没有先启动默认 app，因此没覆盖此顺序。子进程只使用临时 vault/plugin/config，归档全局清理 hook 在夹具内禁用。

影响：R02 的每 app 资源/插件隔离不成立；插件 handler 可能持有前一个插件实例的数据或状态。本复现证明 handler 串实例，不声称已实测真实用户数据泄露。

建议：每次 factory 从静态 router 定义与本实例依赖独立装配，不能以已运行 app 的可变路由表为模板。补默认实例先启动、后创建实例、同路径不同插件和插件启停顺序判据。

## RR-02 / P1：项目删除文件失败后不可重试恢复

定位：`backend/project_service.py#delete_project`。

现实现先提交数据库项目删除，再逐个 `shutil.rmtree`，最后才清 cache。文件操作抛异常时项目数据库记录已消失，正文仍留在磁盘，也没有可恢复操作记录供重试。第二次执行会在 `get_project(create_if_missing=False)` 报 `project not found`，到不了文件清理。

复现：创建临时 novel 项目和正文，仅在第一次删除注入 PermissionError；恢复正常文件操作后重试，得到 `StoryStateError: project not found: novel`。这是确定性失败窗口，不依赖特定操作系统实际出现文件占用。

归因：对照 R 前 `af206ac` 的 main 删除实现，先删 DB 后删文件的顺序已存在；**不是 R 新引入的回归**，是 R07 承诺“可恢复顺序/中断状态”后仍未覆盖的既有正确性缺口。保留旧行为的合同差分无法证明恢复语义成立。

建议：使用持久删除意图/墓碑或隔离目录与可恢复清理协议，失败后保留可发现的操作状态并允许幂等继续；最后才移除恢复所需元数据。不能简单调成先删文件后删 DB，把另一侧失败改成正文丢失。

## RR-03 / P2：R09 的 Provider 批量输出没有最大等待时间

定位：`backend/agent_runtime/provider.py#OpenAICompatStream`；`backend/agent_service.py` 的 `ASSISTANT_DELTA_BATCH_CHARS` 与 Provider 装配。

R09 新增 Provider 层 1024 字符批量（是字符计数，不是精确 1 KiB）。小正文帧进入缓冲后只在累计阈值、另一类帧或终态时刷新；队列等待没有刷新 deadline。因而慢速纯正文流会长时间不产出 text_delta/start，短回答可能直到结束才出正文。

复现：用生产的 1024 参数投递一个短正文帧，消费端等 200 ms 仍无 text_delta；投递 done 后立刻得到原文。此为受控内存流，没有网络与真实 Provider。200 ms 是证明存在等待的观察窗口，不冒充正式 P06 重测或新预算。

归因边界：git diff 确认 Provider 层批量是 R09 新增；R 前宿主层已存在 1024 字符缓冲。因此本轮证明的是新增 Provider 边界没有有界刷新，以及现行完整输出策略需要复核；不能据此声称浏览器端延迟全部由 R 新引入。已有完整文本/批量大小测试只验证不丢字，没有证明慢流首字/间隔上限。历史 P06 快速桩通过不足以覆盖该输入节奏。

建议：首个正文尽快发出，后续按“大小或时间先到”刷新；Provider 与宿主两层协同，避免下游再次无期限缓冲。补带帧间延迟、短答、取消/错误前残余文本的判据，再复测 P06 原阈值。

## 验证与范围

[失败复现脚本](r-plan-review-repro-20260929.py)独立运行，不加入默认测试收集；断言表达应有行为，未使用 xfail：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/r-plan-review-repro-20260929.py --tb=short
```

结果：**3 failed**，分别对应 RR-01、RR-03、RR-02；vaultguard clean。插件子进程显式指向合成临时配置和目录。

常规回归命令：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_bootstrap_runtime.py tests/test_backend_bootstrap.py tests/test_backend_organization_boundaries.py tests/test_project_service_owner.py tests/test_project_deletion_gates.py tests/test_project_backup_service.py tests/agent_runtime/test_provider_openai_compat.py --tb=short
```

首次沙箱内为 62 passed / 51 failed，失败源自本地 wire fixture 的 `socket.bind` 被拒：`PermissionError: [Errno 1] Operation not permitted`；不计为产品缺陷。已请求并获得本地回环监听权限后原命令重跑，**113 passed，1 条 Starlette/AnyIO 弃用警告；vaultguard clean**。详见开发档案 DEV-20260929-079。

本轮仅审查及保存证据，未修产品、未暂存/提交。未跑全量、安装、浏览器、真实 Provider 或性能采集，也未访问真实稿件。R 历史交付里的“当前树尚有25个未入索引模块”等是提交前状态；本轮所审 HEAD 已提交，不能把该历史文字当作本次工作树现状。

建议先关闭上述隔离/恢复缺口并补慢流判据，再复核 R02/R07/R09；不回滚整个 R 重构，也不让 N/M 承接未收口的基础正确性问题。
