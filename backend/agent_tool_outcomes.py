# `backend.agent_tool_outcomes`：兼容别名，实现在 `yanxu_harness.tools.outcomes`。
#
# 这个模块是「网关之上只见中立结果类型」的那层词汇，已经随工具四层迁到独立包。旧路径不再保留
# 第二份定义，而是**把自己换成实现模块本身**：import 完成后
# `backend.agent_tool_outcomes is yanxu_harness.tools.outcomes`，于是
# `except ToolRejected`、`isinstance`、`monkeypatch.setattr` 和 pickle 全部指同一批对象。
#
# 为什么不「再导出一遍」：那样 `monkeypatch.setattr(backend.agent_tool_outcomes, "…")` 只会改别名
# 命名空间，实现里的引用照旧 —— 老调用点的行为会静默不生效（`backend/agent_core` 那一层踩过）。
#
# 不要在这个文件里写实现：权威实现在已安装的发行物 `yanxu_harness` 里
# （`yanxu_harness/tools/outcomes.py`，随仓库提供的 wheel 与 digest 见 `vendor/harness/` 与
# `scripts/harness_artifact_pins.py`），
# 边界门见 `tests/test_agent_core_boundaries.py::test_the_old_module_aliases_are_not_second_implementations`。

from __future__ import annotations

import sys

from yanxu_harness.tools import outcomes as _implementation

sys.modules[__name__] = _implementation
