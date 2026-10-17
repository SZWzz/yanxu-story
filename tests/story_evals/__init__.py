"""故事台评测协议（HA06 / 计划 §11）：冻结夹具 + 独立验收器 + 版本比较。

计划要求「复用包内评测协议，增加故事台夹具与独立验收」。这里复用包的类型与摘要习惯
（`yanxu_harness.evals` 的 `EvalCase`/`FixtureSpec`/`VerifierOutcome`、`versioning.fingerprint_value`），
把**故事台**的三件事补齐：

* `cases`：冻结的任务夹具（临时 vault 种子 + 脚本流脚本 + 期望产物），带稳定摘要；
* `verifiers`：只看真实产物与计数的独立验收器（模型自称「已经写好」不算通过），带稳定摘要；
* `compare`：版本比较 —— 摘要不同就拒绝比较，比较记录绑定夹具摘要、制品哈希、评测策略与
  脚本 Provider 版本。

真实模型质量仍然未验证：这一层证明的是协议与产物的正确性。
"""

from __future__ import annotations

from .cases import (
    SCRIPTED_PROVIDER,
    SCRIPTED_PROVIDER_VERSION,
    STORY_CASES,
    STORY_EVAL_POLICY_VERSION,
    STORY_FIXTURES,
    STORY_SUITE_NAME,
    STORY_SUITE_VERSION,
    StoryFixture,
    case_by_id,
    story_case_digest,
    story_case_set_digest,
)
from .compare import COMPARISON_VERSION, compare_reports
from .runner import harness_artifact, run_case
from .verifiers import VERIFIERS, verifier_digest

__all__ = [
    "COMPARISON_VERSION",
    "SCRIPTED_PROVIDER",
    "SCRIPTED_PROVIDER_VERSION",
    "STORY_CASES",
    "STORY_EVAL_POLICY_VERSION",
    "STORY_FIXTURES",
    "STORY_SUITE_NAME",
    "STORY_SUITE_VERSION",
    "StoryFixture",
    "VERIFIERS",
    "case_by_id",
    "compare_reports",
    "harness_artifact",
    "run_case",
    "story_case_digest",
    "story_case_set_digest",
    "verifier_digest",
]
