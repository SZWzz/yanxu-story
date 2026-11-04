"""HR06 §8.2：故事评测脚本的**入口合同**必须在干净子环境里成立。

验收时实测到的形状：文档里那条命令 `.venv/bin/python scripts/ha06_story_eval_report.py` 报
`No module named 'backend'`，显式 `PYTHONPATH=.` 之后才 8/8。这不是「本机 PYTHONPATH 正好存在」的
问题 —— 文档入口要么自己能跑，要么改成一个可验证的模块入口；这里选前者，并在**移除继承
PYTHONPATH** 的子进程里复验：正常路径（八例全过、退出码 0）与失败路径（未知夹具、退出码 2）。

子进程一律经 `tests/child_process.py`（stdio 两端钉 UTF-8；`sys.executable` 只允许在那里出现）。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ha06_story_eval_report.py"

sys.path.insert(0, str(ROOT / "tests"))
from child_process import run_python_child  # noqa: E402


def _clean_env() -> dict[str, str]:
    """去掉继承来的 `PYTHONPATH`：入口必须自己找到 `backend`，不靠调用方的环境。"""

    return {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}


def test_the_documented_entry_runs_all_frozen_cases_without_inherited_pythonpath(tmp_path):
    out = tmp_path / "story-eval.json"

    result = run_python_child([str(SCRIPT), "--out", str(out)], env=_clean_env(), timeout=600)

    assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert "No module named" not in result.stderr, result.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    case_ids = [item["case_id"] for item in payload["reports"]]
    # RB04（AC25）新增 `story-age-scope`（脱敏年龄口径核查）：夹具数从 8 变 9，
    # 判据改成与 STORY_CASES 逐一对齐，不再写死一个数。
    from story_evals import STORY_CASES

    assert len(case_ids) == len(STORY_CASES) == len(set(case_ids)), case_ids
    failed = [item["case_id"] for item in payload["reports"] if not item["verification"]["passed"]]
    assert failed == [], failed
    # 脚本 Provider：没有真实 Provider 成本，也不该出现「真调用过模型」的痕迹。
    assert payload["cost"]["known"] == 0
    assert payload["protocol"]["scripted_provider"], payload["protocol"]
    assert f"通过 {len(STORY_CASES)} / {len(STORY_CASES)}" in result.stdout, result.stdout


def test_the_entry_reports_an_unknown_case_with_a_non_zero_exit_code(tmp_path):
    out = tmp_path / "story-eval.json"

    result = run_python_child(
        [str(SCRIPT), "--out", str(out), "--case", "no-such-case"], env=_clean_env(), timeout=600
    )

    assert result.returncode == 2, f"stdout={result.stdout!r} stderr={result.stderr!r}"
    assert "no-such-case" in result.stderr
    assert not out.exists(), "失败路径不该写出\"看起来成功\"的报告"
