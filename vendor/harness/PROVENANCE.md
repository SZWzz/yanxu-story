# vendor/harness：独立 Yanxu Harness 发行物（唯一运行时来源）

这里是 StoryIDE 运行、构建与容器**唯一**允许使用的 Agent Harness 制品。项目内的
`packages/agent-harness/` 只作迁移期的冻结历史与对照，不再被生产 imports、Docker、CI 或
`scripts/build_harness_wheel.py` 选中（门：`tests/test_harness_artifact_lock.py`）。

## 锁定的发行物

| 项 | 值 |
| --- | --- |
| 分发名 / 导入名 | `yanxu-harness` / `yanxu_harness` |
| 版本 | `0.2.0a1`（本地 alpha，**未**发布到 PyPI、GitHub Release 或任何索引） |
| 制品 | `yanxu_harness-0.2.0a1-py3-none-any.whl`（500978 bytes） |
| wheel sha256 | `e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a` |
| 来源仓库 | 独立仓库 `yanxu_harness`（本地路径 `<VOLUME>/coding/yanxu_harness`） |
| 来源提交 | `20731b1d0a5476588fc0a4662ec6d50a03b2b6db`（`codex/release-0.2.0a1`，构建时工作树干净） |
| sdist（未随仓库提供） | `yanxu_harness-0.2.0a1.tar.gz`，sha256 `9e38946c2701b4265456e57ff00b3934ed1195e662ca89948ae33c096ff81b92` |

pin 在代码里：`scripts/harness_artifact_pins.py`。**只改一边会红** —— 门会把 wheel 的
实际 digest 与 pin 对照，也会核对依赖声明是否钉成 `yanxu-harness==0.2.0a1`。

## 为什么随仓库提供

独立仓库是本机路径、发行包未上传任何索引。若仓库只留「从 `packages/agent-harness` 现场打包」
的旧路径，干净检出与 CI 会在无网络、无旁路源码树的情况下装到**另一份**运行时；若只留
`file://` 绝对路径，作者机器之外的任何环境都无法构建。因此把**已验收的那一份 wheel** 连同
来源材料一起入库，构建/安装只做校验与投放，不重新构建（计划 §6）。

## 来源与验收（不入库的上游记录）

构建与验收的原始报告在 `build/harness-0.2.0a1/artifacts/`（`build/` 被 Git 忽略）：

- `acceptance-report.md`：0.2.0a1 本地发行验收，含 `1291 passed, 1 skipped`、离线 CI 六项、
  独立探针 `release probes: 5 passed / RF lifecycle probes: 3 passed`。
- `verification-report.md`：`scripts/verify_release.py` 的源码树外安装、wheel 内容清单与摘要。
- `SHA256SUMS`：发行目录完整性清单。

本目录内的 `LICENSE`、`LICENSES/`、`THIRD_PARTY_NOTICES.md` 是从该发行目录原样拷贝的来源与
许可证材料（MIT + pi 来源声明），随 wheel 一起保留。

## 更新发行物

1. 在独立仓库完成验收，取得 wheel 与其 digest、来源提交。
2. 换掉本目录里的 wheel；同步 `LICENSE`/`LICENSES/`/`THIRD_PARTY_NOTICES.md`。
3. 改 `scripts/harness_artifact_pins.py` 的版本、文件名、digest、来源提交。
4. 重生成本目录 `SHA256SUMS`（`shasum -a 256 -c SHA256SUMS` 自检）。
5. 跑 `tests/test_harness_artifact_lock.py`、`scripts/ha00_harness_contract_probe.py`
   与计划 §13 的聚焦门。
