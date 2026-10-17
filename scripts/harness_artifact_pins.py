"""独立 Harness 发行物的唯一 pin：版本、制品文件名、digest、来源提交。

**为什么 pin 单独一个模块，而不写在 `vendor/harness/` 里**：与
`scripts/p01_reference_pins.py` 同一个理由 —— 清单和样本放在一起，改样本的人顺手改清单，
两边一起变，自证永远绿。这里放**代码**，wheel 放 `vendor/harness/`，两边分开改才有一处会红
（门见 `tests/test_harness_artifact_lock.py`）。

发行物的验收与构建来源（本地 alpha，未发布到任何索引）记录在
`build/harness-0.2.0a1/artifacts/{acceptance-report,verification-report}.md`；`build/` 不入库，
所以这几个常量才是仓库内可判定的那一份。

更新发行物时按顺序做三件事：换 `vendor/harness/` 里的 wheel 与来源材料 → 改本文件的
版本/文件名/digest/来源提交 → 跑 `tests/test_harness_artifact_lock.py` 与
`scripts/ha00_harness_contract_probe.py`。只改一边必红。
"""

from __future__ import annotations

#: 分发名（PyPI/依赖声明里用的名字）。
HARNESS_DISTRIBUTION = "yanxu-harness"

#: 导入名（`import yanxu_harness`）。
HARNESS_IMPORT_NAME = "yanxu_harness"

#: 已验收并锁定的版本。依赖声明必须写成 `yanxu-harness==<这个值>`。
HARNESS_VERSION = "0.2.0a1"

#: 随仓库提供的 wheel 文件名；必须与 `HARNESS_VERSION` 自洽。
HARNESS_WHEEL_FILENAME = f"{HARNESS_IMPORT_NAME}-{HARNESS_VERSION}-py3-none-any.whl"

#: wheel 的 sha256（与发行报告的 `verification-report.md` 同一份制品）。
HARNESS_WHEEL_SHA256 = "e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a"

#: 构建该 wheel 的源码提交（独立仓库 `yanxu_harness`，构建时工作树干净）。
HARNESS_SOURCE_COMMIT = "20731b1d0a5476588fc0a4662ec6d50a03b2b6db"

#: 制品与来源材料的仓库位置（相对仓库根）。
HARNESS_VENDOR_DIR = "vendor/harness"

#: 依赖声明必须钉成这一条；`>=` 在本地候选上等于没有锁。
HARNESS_REQUIREMENT = f"{HARNESS_DISTRIBUTION}=={HARNESS_VERSION}"
