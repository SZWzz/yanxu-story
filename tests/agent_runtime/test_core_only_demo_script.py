"""§8 第 2 条要的是「一个脚本」，不是一条用例 —— 这片把那个脚本变成门禁。

计划原文：「关闭 StoryIDE 小说扩展后，**一个脚本**能仅用 Python core + scripted StreamFn +
普通工具完成多轮任务；runtime 不需要 Node/PydanticAI 模型循环。」
`test_a_two_turn_core_chat_needs_no_novel_tool` 证的是同一件行为，但它跑在 pytest 里、
带着夹具与共享导入路径。作者照计划验收时手里能跑的应该是一个**独立程序**：
一条命令、退出码、可核对的输出。所以这里用 `sys.executable` 把它当外部程序跑一遍，
断言它自己报出来的事实 —— 而不是复用测试进程里的那份成功。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "p10_core_only_demo.py"


def _run_demo(workspace: Path) -> dict:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--workspace", str(workspace)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        timeout=120,
        env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin", "HOME": str(workspace)},
    )
    assert result.returncode == 0, f"脚本退出码 {result.returncode}\nSTDOUT:\n{result.stdout[-2000:]}\nSTDERR:\n{result.stderr[-2000:]}"
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_the_standalone_script_completes_a_multi_turn_task_without_the_novel_extension(tmp_path):
    payload = _run_demo(tmp_path)

    assert payload["novel_extension_enabled"] is False, "脚本没关小说扩展，这条验收就没做"
    assert payload["novel_tools_visible_to_model"] == [], f"模型仍然看见了小说工具：{payload['novel_tools_visible_to_model']}"
    # 「多轮」是被数出来的：三次模型调用 = 两次工具结果回到模型。
    assert payload["model_calls"] >= 3, f"只叫了 {payload['model_calls']} 次模型，不算多轮任务"
    assert [step["tool"] for step in payload["tool_steps"]] == ["read_file", "list_directory"], payload["tool_steps"]
    assert all(step["is_error"] is False for step in payload["tool_steps"]), payload["tool_steps"]
    assert payload["final_stop_reason"] == "stop"
    assert payload["final_text"].startswith("两份文件共"), payload["final_text"]
    # 脚本里挂的是 core 的事件对象（宿主投影才产 `agent_end` 这些对外名字），
    # 所以这里认的是循环真的走完了：最后一个事件是 AgentEnd，中间有工具执行的收尾。
    assert payload["event_tail"][-1] == "AgentEnd", payload["event_tail"]
    assert "ToolExecutionEnd" in payload["event_kinds"], payload["event_kinds"]


def test_the_script_needs_no_node_and_no_removed_model_engine(tmp_path):
    payload = _run_demo(tmp_path)

    assert payload["pydantic_ai_imported"] is False, "已移除的模型循环又被 import 回来了"
    assert payload["agent_harness_imported"] is False, "旧 harness 又出现在这条路上"
    # 「不需要 Node」的可执行形状是**没起过任何子进程**：这台机器上有没有 node 都不算证据，
    # 起了才算反证。`node_on_path` 只是把跑的那台机器的环境记进报告里。
    assert payload["subprocess_spawns"] == [], f"这条 runtime 路起了外部进程：{payload['subprocess_spawns']}"
    assert isinstance(payload["node_on_path"], bool)
    assert payload["core_modules"] and all("agent_core" in name for name in payload["core_modules"])


def test_the_script_fails_loudly_when_a_novel_tool_would_leak(tmp_path):
    """脚本的退出码必须能红：把开关改成「小说开着」再跑一次，它要拒绝并说明原因。

    不然「它今天打印了正确的 JSON」就只是又一次替身 —— 一个永远不会失败的检查器不算门禁。
    """
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--workspace", str(tmp_path), "--with-novel"],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        timeout=120,
        env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    assert result.returncode == 1, f"--with-novel 那一次本该失败，却是 {result.returncode}\n{result.stdout[-800:]}"
    assert "novel" in (result.stdout + result.stderr), result.stdout[-800:]
