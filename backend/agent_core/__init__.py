"""`backend.agent_core`：指向已安装发行物 `yanxu_harness.core` 的兼容别名。

P02–P05 的核心（消息、循环、工具批次、流、队列、取消）已经迁到独立包；运行时用的是
**随仓库提供的那一份 wheel**（`vendor/harness/`，版本与 sha256 钉在
`scripts/harness_artifact_pins.py`），项目内的 `packages/agent-harness/` 只是迁移期的冻结
历史与对照，不再被生产 imports、Docker、CI 或构建脚本选中（门见
`tests/test_harness_artifact_lock.py`）。这里不再有第二份实现，也没有再导出的
副本：本包把 **同名模块对象本身** 注册回旧路径。

```text
backend.agent_core.messages is yanxu_harness.core.messages      # 同一个模块对象
backend.agent_core.types.Usage is yanxu_harness.core.types.Usage
backend.agent_core.agent_loop._run_loop is yanxu_harness.core.agent_loop._run_loop
```

为什么用模块别名而不是「再导出一遍」：

1. **`monkeypatch.setattr(backend.agent_core.messages, "to_tool_declaration", …)` 必须仍然有效。**
   再导出只在 shim 的命名空间里换一个名字，实现函数查的是它自己的模块全局 —— 测试会静默
   失去替换效果（本轮实测：`test_tool_state_diff_normalizes_each_declaration_once` 立刻变红）。
2. **身份一致**：类型、异常、函数是同一批对象，`isinstance`、`except`、pickle 不会分裂。
3. **没有第二份可编辑源码**：这里没有 `.py` 实现文件，改不动，也就不会漂移。

不要在本包下新增与 `yanxu_harness.core` 同名的实现模块 —— 那会造出第二套循环，
本文件的别名注册会被真正的文件导入悄悄盖掉。行为合同见
`docs/architecture/agent-core-contract.md`，边界与 Python 下界门见
`tests/test_agent_core_boundaries.py`。
"""

from __future__ import annotations

import importlib
import sys

from yanxu_harness import core as _core

#: 旧路径下曾经存在的子模块。顺序无关，但每一个都必须注册，否则
#: `import backend.agent_core.<name>` 会去找同名实现文件（不存在，直接 ModuleNotFoundError）。
_ALIASED_MODULES = (
    "agent",
    "agent_loop",
    "cancellation",
    "events",
    "messages",
    "outcome",
    "queues",
    "stream",
    "tool_execution",
    "types",
)

for _name in _ALIASED_MODULES:
    _module = importlib.import_module(f"yanxu_harness.core.{_name}")
    sys.modules[f"{__name__}.{_name}"] = _module
    globals()[_name] = _module

# `from backend.agent_core import AgentContext` 仍然要能用。
globals().update({_name: getattr(_core, _name) for _name in _core.__all__})
__all__ = list(_core.__all__)

del _name, _module
