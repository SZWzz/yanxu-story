"""P07 slice 1: lift the PydanticAI gateway closure out into a shared method.

Behaviour-preserving move only.  The closure body at `agent_tools.py` 1039-1299
becomes `ToolRegistry._invoke_definition`, and the closure becomes a thin
adapter over it.  The proof is the existing host suite: it must stay green.
"""

import io
import re
import sys

PATH = "backend/agent_tools.py"
BODY_START = 1039  # first body line (1-based), after the closure signature
BODY_END = 1299    # last body line: `raise ToolFailed(_tool_failure_message(exc)) from exc`

lines = io.open(PATH, encoding="utf-8").read().split("\n")
body = lines[BODY_START - 1 : BODY_END]

# sanity anchors
assert body[0].strip().startswith("if serialized_size(raw_args)"), body[0]
assert body[-1].strip() == "raise ToolFailed(_tool_failure_message(exc)) from exc", body[-1]

dedented = []
for line in body:
    if line.strip() == "":
        dedented.append("")
        continue
    assert line.startswith(" " * 16), repr(line)
    dedented.append(line[8:])
text = "\n".join(dedented)

# drop the closure-only deps unwrap; the method takes the tool context directly
drop = "        tool_context = replace(ctx.deps, tool_call_id=ctx.tool_call_id)\n"
assert drop in text
text = text.replace(drop, "", 1)

text = text.replace('str(ctx.tool_call_id or "")', "tool_call_id")
text = text.replace("{ctx.tool_call_id or _definition.name}", "{tool_call_id or _definition.name}")
text = text.replace("{ctx.tool_call_id}", "{tool_call_id}")
assert "ctx." not in text, [ln for ln in text.split("\n") if "ctx." in ln]

method = (
    "    async def _invoke_definition(\n"
    "        self,\n"
    "        _definition: ToolDefinition,\n"
    "        tool_context: AgentToolContext,\n"
    "        tool_call_id: str,\n"
    "        raw_args: Mapping[str, Any],\n"
    "    ) -> Any:\n"
    '        """PydanticAI 与 Python core 共用的一段网关。\n'
    "\n"
    "        授权判定、args 指纹与 preview 冻结、operation 幂等、lease/unknown 结算、\n"
    "        结果大小限制只有一份实现；两遍网关是 0.4.0 之后最先腐坏的形状。\n"
    '        """\n'
    + text
    + "\n"
)

anchor = "    def model_tools(self, context: AgentToolContext | None = None) -> list[Tool[Any]]:\n"
assert text.count(anchor) == 0
whole = "\n".join(lines)
assert whole.count(anchor) == 1
whole = whole.replace(anchor, method + "\n" + anchor, 1)

old_closure = "\n".join(lines[1033:BODY_END])
assert whole.count(old_closure) == 1
wrapper = (
    "            async def invoke(\n"
    "                ctx: RunContext[AgentToolContext],\n"
    "                _definition: ToolDefinition = definition,\n"
    "                **raw_args: Any,\n"
    "            ) -> Any:\n"
    "                return await self._invoke_definition(\n"
    "                    _definition,\n"
    "                    replace(ctx.deps, tool_call_id=ctx.tool_call_id),\n"
    "                    str(ctx.tool_call_id or \"\"),\n"
    "                    raw_args,\n"
    "                )"
)
whole = whole.replace(old_closure, wrapper, 1)

io.open(PATH, "w", encoding="utf-8").write(whole)
print("patched", PATH, "->", len(whole.split("\n")), "lines")
