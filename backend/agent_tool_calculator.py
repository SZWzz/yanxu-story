"""A bounded deterministic arithmetic tool for Agent calculations."""

from __future__ import annotations

import ast
from decimal import (
    Context,
    Decimal,
    DecimalException,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    Underflow,
    localcontext,
)
from typing import Any

from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolCancelled, ToolRejected
from .agent_tool_schemas import CalculateArgs

_MAX_AST_NODES = 96
_MAX_AST_DEPTH = 24
_MAX_ABS_EXPONENT = 100
_MAX_ADJUSTED_EXPONENT = 1_000
_DECIMAL_CONTEXT = Context(prec=28, Emin=-_MAX_ADJUSTED_EXPONENT, Emax=_MAX_ADJUSTED_EXPONENT)
_DECIMAL_CONTEXT.traps[DivisionByZero] = True
_DECIMAL_CONTEXT.traps[InvalidOperation] = True
_DECIMAL_CONTEXT.traps[Overflow] = True
_DECIMAL_CONTEXT.traps[Underflow] = True


def _bounded_decimal(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError("结果不是有限数值")
    if value and abs(value.adjusted()) > _MAX_ADJUSTED_EXPONENT:
        raise ValueError("数值超出计算范围")
    return value


def _evaluate_node(node: ast.AST, source: str, *, depth: int, budget: list[int]) -> Decimal:
    budget[0] += 1
    if budget[0] > _MAX_AST_NODES or depth > _MAX_AST_DEPTH:
        raise ValueError("表达式过于复杂")

    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        raw = ast.get_source_segment(source, node)
        if not raw:
            raise ValueError("无法读取数值")
        return _bounded_decimal(Decimal(raw.replace("_", "")))

    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = _evaluate_node(node.operand, source, depth=depth + 1, budget=budget)
        return _bounded_decimal(operand if isinstance(node.op, ast.UAdd) else -operand)

    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
        left = _evaluate_node(node.left, source, depth=depth + 1, budget=budget)
        right = _evaluate_node(node.right, source, depth=depth + 1, budget=budget)
        if isinstance(node.op, ast.Add):
            result = left + right
        elif isinstance(node.op, ast.Sub):
            result = left - right
        elif isinstance(node.op, ast.Mult):
            result = left * right
        elif isinstance(node.op, ast.Div):
            result = left / right
        else:
            if right != right.to_integral_value() or abs(right) > _MAX_ABS_EXPONENT:
                raise ValueError(f"幂指数必须是 -{_MAX_ABS_EXPONENT} 到 {_MAX_ABS_EXPONENT} 的整数")
            result = left ** int(right)
        return _bounded_decimal(result)

    raise ValueError("只支持数字、括号、正负号、加减乘除和整数次幂")


def evaluate_expression(expression: str) -> str:
    source = str(expression or "").strip()
    if not source or len(source) > 512:
        raise ValueError("请提供不超过 512 个字符的算式")
    try:
        tree = ast.parse(source, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > _MAX_AST_NODES:
            raise ValueError("表达式过于复杂")
        with localcontext(_DECIMAL_CONTEXT):
            value = _evaluate_node(tree.body, source, depth=0, budget=[0])
    except (SyntaxError, DecimalException, OverflowError, RecursionError) as exc:
        raise ValueError("算式无效或超出计算范围") from exc

    rendered = "0" if value.is_zero() else format(value.normalize(), "f")
    if len(rendered) > 2_100:
        raise ValueError("结果超出显示范围")
    return rendered


async def calculate(ctx: AgentToolContext, args: CalculateArgs) -> dict[str, Any]:
    """Evaluate a small arithmetic expression without executing Python code."""

    if ctx.is_cancelled is not None and ctx.is_cancelled():
        raise ToolCancelled("The Agent run was cancelled before calculation started.")
    try:
        result = evaluate_expression(args.expression)
    except ValueError as exc:
        raise ToolRejected(f"calculation_invalid: {exc}") from None
    if ctx.is_cancelled is not None and ctx.is_cancelled():
        raise ToolCancelled("The Agent run was cancelled during calculation.")
    return {
        "expression": args.expression.strip(),
        "result": result,
        "precision": "28 位有效数字",
    }
