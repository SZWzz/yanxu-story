"""HUP-08：让模型**只产出候选文本**，解析/校验仍由服务端做。

边界：

* 模型输出只当数据：不执行、不写计划、不授予权限；解析失败就是显式失败，不猜、不截半。
* 结构收敛在这里：步骤数上限、依赖只能指向更早的步骤、验收预设由服务端补；
  模型给的 `step_id`/权限/预算字段一律忽略。
* 真正的模型调用与预算在 `AgentService.draft_plan`（复用宿主 CoreHarness + 根预算），
  本模块只负责 prompt 与严格解析，便于独立验证"坏输出不会被当成候选"。
"""

from __future__ import annotations

import json
import re
from typing import Any

__all__ = ["PlanDraftError", "draft_prompt", "parse_plan_draft"]

MAX_TITLE = 200
MAX_GOAL = 4000
MAX_INSTRUCTION = 32 * 1024

_DEPENDENCY = re.compile(r"^step-(\d+)$")


class PlanDraftError(RuntimeError):
    """候选生成失败：`code` 是稳定机器码，消息是作者可读的一句话。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def draft_prompt(goal: str, *, title: str = "", max_steps: int = 8) -> str:
    """给模型的唯一指令：只回 JSON，步骤有界，依赖用 1 起的序号。"""

    clean_goal = str(goal or "").strip()
    if not clean_goal:
        raise PlanDraftError("plan_draft_goal_required", "先写一句计划目标，再让模型拟定。")
    clean_title = str(title or "").strip()
    return (
        "你在帮一位作者拟定一份**待审阅**的执行计划。只输出一个 JSON 对象，不要 Markdown 代码围栏，不要解释。\n"
        'JSON 形状：{"title": "短标题", "goal": "一句话目标", '
        '"steps": [{"title": "步骤标题", "instruction": "给执行者的具体说明", "depends_on": [1]}]}\n'
        f"约束：1–{max_steps} 个步骤；每个步骤必须有 title 和 instruction；"
        "depends_on 只能引用**更早**步骤的 1 起序号；不要写工具名、文件路径、密钥、权限或预算字段。\n"
        "步骤要能按依赖顺序执行，最后一步通常是核对来源或结构。\n"
        f"作者目标：{clean_goal}\n"
        + (f"作者给的标题（可沿用）：{clean_title}\n" if clean_title else "")
    )


def _text(value: Any, field: str, *, limit: int, required: bool = True) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise PlanDraftError("plan_draft_invalid_output", f"候选里的 {field} 不是文本。")
    text = value.strip()
    if required and not text:
        raise PlanDraftError("plan_draft_invalid_output", f"候选缺少 {field}。")
    if len(text.encode("utf-8")) > limit:
        raise PlanDraftError("plan_draft_invalid_output", f"候选里的 {field} 超出长度上限。")
    return text


def _json_body(text: str) -> Any:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise PlanDraftError("plan_draft_invalid_output", "模型没有返回 JSON 对象。")
    try:
        return json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise PlanDraftError(
            "plan_draft_invalid_output", "模型返回的 JSON 读不懂，不能作为候选。"
        ) from exc


def parse_plan_draft(text: str, *, goal: str = "", max_steps: int = 8) -> dict[str, Any]:
    """严格解析模型输出；任何不合格都抛 `PlanDraftError`，绝不返回半个计划。"""

    body = _json_body(text)
    if not isinstance(body, dict):
        raise PlanDraftError("plan_draft_invalid_output", "模型返回的不是一个计划对象。")
    fallback_goal = str(goal or "").strip()
    title = _text(body.get("title"), "title", limit=MAX_TITLE, required=False) or (
        fallback_goal[:40] or "待审计划"
    )
    declared_goal = _text(
        body.get("goal"), "goal", limit=MAX_GOAL, required=False
    ) or fallback_goal
    if not declared_goal:
        raise PlanDraftError("plan_draft_invalid_output", "候选没有目标。")

    raw_steps = body.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise PlanDraftError("plan_draft_invalid_output", "候选至少要有一步。")
    if len(raw_steps) > max(1, int(max_steps)):
        raise PlanDraftError("plan_draft_invalid_output", f"候选超过 {max_steps} 步上限。")

    steps: list[dict[str, Any]] = []
    for index, item in enumerate(raw_steps):
        if not isinstance(item, dict):
            raise PlanDraftError("plan_draft_invalid_output", "候选里的步骤不是对象。")
        step_id = f"step-{index + 1}"
        step_title = _text(item.get("title"), f"steps[{index}].title", limit=MAX_TITLE)
        instruction = _text(
            item.get("instruction"), f"steps[{index}].instruction", limit=MAX_INSTRUCTION
        )
        raw_deps = item.get("depends_on") or []
        if not isinstance(raw_deps, list):
            raise PlanDraftError("plan_draft_invalid_output", "候选里的依赖不是数组。")
        dependencies: list[str] = []
        for raw in raw_deps:
            position: int | None = None
            if isinstance(raw, int) and not isinstance(raw, bool):
                position = raw
            elif isinstance(raw, str):
                match = _DEPENDENCY.match(raw.strip())
                if match:
                    position = int(match.group(1))
            if position is None or not 1 <= position <= index:
                # 允许引用更早步骤（1..index），不允许自依赖/向前依赖/未知 id。
                raise PlanDraftError(
                    "plan_draft_invalid_output", "候选里的依赖只能指向更早的步骤。"
                )
            dependency = f"step-{position}"
            if dependency not in dependencies:
                dependencies.append(dependency)
        steps.append(
            {
                "step_id": step_id,
                "title": step_title,
                "instruction": instruction,
                "depends_on": dependencies,
                "acceptance": [
                    {
                        "criterion_id": "candidate_present",
                        "verifier_id": "plan.candidate_present",
                        "verifier_version": "1",
                    }
                ],
            }
        )
    return {"title": title, "goal": declared_goal, "steps": steps}
