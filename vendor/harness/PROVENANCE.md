# vendor/harness：独立 Yanxu Harness 发行物

Yanxu 的构建与运行使用这里的固定 wheel；`packages/agent-harness/` 仍为历史冻结副本。
分发名 `yanxu-harness`，导入名 `yanxu_harness`，本地 Alpha，未发布到包索引或 GitHub Release。

| 项 | 值 |
| --- | --- |
| 版本 | `0.3.0a1` |
| wheel | `yanxu_harness-0.3.0a1-py3-none-any.whl`（558839 bytes） |
| wheel SHA256 | `cc7865176ada237f6a414d657c386e5e14397bddb8c549c252cd21d7823b84e5` |
| 来源仓库 | `https://github.com/SZWzz/yanxu-harness` |
| 构建提交 | `6f16551502a87179dc3e69f77a97fbd8a00daaff`，构建时工作树干净 |
| sdist（未随宿主仓库提供） | `yanxu_harness-0.3.0a1.tar.gz`；SHA256 `270462e3652823b6226c71044bd7ab06422e40fed8574bc784d072d4e14ff253` |

版本、文件名、digest 与提交 pin 独立放在 `scripts/harness_artifact_pins.py`。
`requirements.txt`、`pyproject.toml` 和运行时守卫共同锁定 `0.3.0a1`；安装入口
`scripts/build_harness_wheel.py` 只校验和投放这份 wheel，不从旧源码重新构建。

## 同次构建与验证证据

本目录提供 `source.json`、`verification-report.md`、`mcp-gate-report.json` 和
`r5-installed-wheel.json`。基础安装无可选依赖泄漏；wheel/sdist 树外 MCP 专项各 92 passed，
全套各 1362 passed / 36 skipped；正式 wheel 的独立 R5 探针通过。
Python 3.10 实跑仍无证据；不得将本机 Python 3.12 门禁当成全平台通过。

宿主升级记录见 `docs/implementation/harness-0.3.0a1-adoption.md`。
此前固定的 `0.2.0a1`（来源 `20731b1`）属于历史验收，原记录保持原版本和数字。

`LICENSE`、`LICENSES/` 与 `THIRD_PARTY_NOTICES.md` 保留 MIT 许可及 pi 来源声明；
`SHA256SUMS` 覆盖本目录的制品、来源说明与许可证。用 `shasum -a 256 -c SHA256SUMS` 校验。

更新时：先在独立仓库验收新制品，再同步 wheel、pin、依赖、运行时版本守卫和来源材料，
重新生成完整性清单；最后运行固定制品、宿主合同及恢复测试。
