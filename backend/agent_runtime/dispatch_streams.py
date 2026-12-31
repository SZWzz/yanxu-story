"""Stream adapters for refusal, retry and settlement of a single dispatch."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Mapping

from ..agent_core.types import AssistantMessage, StopReason
from .provider import provider_failure


async def mark_dispatch_unknown(meter: Any, reservation: Any, exc: BaseException) -> None:
    """Do not leak adapter messages or mask the original exception."""
    try:
        await meter.unknown(reservation, f"dispatch outcome unknown: {type(exc).__name__}")
    except Exception:
        pass


class _DisconnectRecoveryStream:
    """Retry transient stream disconnects only before visible text or tool calls."""

    def __init__(
        self,
        initial: Any,
        initial_raw: Any,
        recover: Callable[
            [Any, int, AssistantMessage, bool, bool, int],
            Awaitable[tuple[Any, Any, int] | None],
        ],
        *,
        initial_ordinal: int = 1,
    ) -> None:
        self._active = initial
        self._active_raw = initial_raw
        self._active_ordinal = initial_ordinal
        self._recover = recover
        self._final: AssistantMessage | None = None

    async def __aiter__(self):
        emitted_start = False
        retry_index = 0
        while True:
            saw_visible_text = False
            saw_tool_call = False
            saw_error = False
            error_frame: Any = None
            async for frame in self._active:
                kind = frame.get("type") if isinstance(frame, Mapping) else getattr(frame, "type", None)
                if kind == "error":
                    saw_error = True
                    error_frame = frame
                    break
                if kind == "start":
                    if emitted_start:
                        continue
                    emitted_start = True
                elif kind == "text_delta":
                    text_delta = (
                        frame.get("text_delta")
                        if isinstance(frame, Mapping)
                        else getattr(frame, "text_delta", "")
                    )
                    if str(text_delta or ""):
                        saw_visible_text = True
                elif kind in {"toolcall_start", "toolcall_delta", "toolcall_end"}:
                    saw_tool_call = True
                yield frame
            final = await self._active.result()
            retry_index += 1
            recovered = await self._recover(
                self._active_raw,
                self._active_ordinal,
                final,
                saw_visible_text,
                saw_tool_call,
                retry_index,
            )
            if recovered is not None:
                self._active, self._active_raw, self._active_ordinal = recovered
                continue
            self._final = final
            if saw_error and error_frame is not None:
                yield error_frame
            return

    async def result(self) -> AssistantMessage:
        if self._final is None:
            self._final = await self._active.result()
        return self._final


class _ContextOverflowRecoveryStream:
    """Hide only a clean, explicit provider context rejection while one retry is prepared."""

    def __init__(
        self,
        initial: Any,
        recover: Callable[[AssistantMessage, bool], Awaitable[Any | None]],
        on_retry_final: Callable[[AssistantMessage], Awaitable[None]] | None = None,
    ) -> None:
        self._initial = initial
        self._recover = recover
        self._on_retry_final = on_retry_final
        self._active = initial
        self._final: AssistantMessage | None = None
        self._retry_final_notified = False

    async def _notify_retry_final(self) -> None:
        if (
            self._active is self._initial
            or self._on_retry_final is None
            or self._retry_final_notified
            or self._final is None
        ):
            return
        self._retry_final_notified = True
        await self._on_retry_final(self._final)

    async def __aiter__(self):
        saw_frame = False
        async for frame in self._initial:
            kind = frame.get("type") if isinstance(frame, Mapping) else getattr(frame, "type", None)
            if kind == "error":
                final = await self._initial.result()
                retry_stream = await self._recover(final, saw_frame)
                if retry_stream is not None:
                    self._active = retry_stream
                    async for retry_frame in retry_stream:
                        yield retry_frame
                    self._final = await retry_stream.result()
                    await self._notify_retry_final()
                    return
                self._final = final
                yield frame
                return
            saw_frame = True
            yield frame
        self._final = await self._initial.result()
        retry_stream = await self._recover(self._final, saw_frame)
        if retry_stream is not None:
            self._active = retry_stream
            async for retry_frame in retry_stream:
                yield retry_frame
            self._final = await retry_stream.result()
            await self._notify_retry_final()

    async def result(self) -> AssistantMessage:
        if self._final is None:
            self._final = await self._active.result()
        await self._notify_retry_final()
        return self._final


class _RequestUsageStream:
    """Keep provider input usage tied to the exact request that produced it."""

    def __init__(self, stream: Any, on_result: Callable[[AssistantMessage], Awaitable[None]]) -> None:
        self._stream = stream
        self._on_result = on_result
        self._reported = False

    async def __aiter__(self):
        async for frame in self._stream:
            yield frame

    async def result(self) -> AssistantMessage:
        final = await self._stream.result()
        if not self._reported:
            self._reported = True
            await self._on_result(final)
        return final


class _RunDeadlineStream:
    """期限到点时的核心流：不再派发，给模型循环一个明确的失败终态。

    与 `BudgetRejectedStream` 同一个形状（`StopReason.ERROR` + `代码: 人话`），宿主的
    `_finish` 因此按同一条路取出 `max_runtime_exceeded`；**不是**「跑完了但没答案」。
    """

    def __init__(self, model: Any, deadline_at: float | None) -> None:
        self._result = AssistantMessage(
            provider=str(getattr(model, "provider", "") or ""),
            model=str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            stop_reason=StopReason.ERROR,
            error_message=(
                "max_runtime_exceeded: 这一跑的期限已到，已停止派发新的模型请求；"
                "已发生的效果与证据保留在账本里，请缩小任务或重新发起。"
                + (f"（期限 {deadline_at:.0f}）" if deadline_at is not None else "")
            ),
        )

    async def __aiter__(self):
        yield {"type": "error"}

    async def result(self) -> AssistantMessage:
        return self._result


class _MeteredStream:
    """把"一次真实派发"接到 typed 预算：成功消费后 settle，流里炸了就 unknown。

    为什么包一层而不是在 `report_usage` 里结算：`report_usage` 只在拿到终态消息时跑，
    连接中断/迭代器抛错那条路根本不经过它 —— 那正是"请求已经发出去、结果不可证"的形状，
    必须落 `unknown` 继续占额，而不是悄悄释放。
    """

    def __init__(self, inner: Any, *, meter: Any, reservation: Any) -> None:
        self._inner = inner
        self._meter = meter
        self._reservation = reservation
        self._settled = False

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        try:
            async for frame in self._inner:
                yield frame
        except BaseException as exc:  # noqa: BLE001 - 任何中断都是"结果不可证"
            await self._mark_unknown(exc)
            raise

    async def _mark_unknown(self, exc: BaseException) -> None:
        if self._settled:
            return
        self._settled = True
        await mark_dispatch_unknown(self._meter, self._reservation, exc)

    async def result(self) -> Any:
        try:
            final = await self._inner.result()
        except BaseException as exc:  # noqa: BLE001
            await self._mark_unknown(exc)
            raise
        if not self._settled:
            self._settled = True
            try:
                await self._meter.settle(self._reservation)
            except Exception:  # noqa: BLE001 - 结算失败不改写这次请求已经发生的事实
                pass
        return final


class _DispatchRefusedStream:
    """宿主闸门拒绝派发时的核心流：不碰 Provider，给循环一个明确的失败终态。

    闸门回的是 `代码: 人话`（例如 `child-budget-exhausted: ...`），`_finish` 因此按同一条路
    取出那个码；**不是**「跑完了但没答案」，也不是重试 —— 拒绝的事实已经落账。
    """

    def __init__(self, model: Any, refusal: str) -> None:
        code, _, detail = str(refusal).partition(":")
        message = f"{code.strip()}: {detail.strip()}" if detail.strip() else str(refusal)
        self._result = AssistantMessage(
            provider=str(getattr(model, "provider", "") or ""),
            model=str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            stop_reason=StopReason.ERROR,
            error_message=message,
        )

    async def __aiter__(self):
        yield {"type": "error"}

    async def result(self) -> AssistantMessage:
        return self._result


class _CancelledBeforeDispatchStream:
    """取消已经落地时的核心流：**不再派发**，给循环一个明确的取消终态。

    包内契约把「取消」的检查放在模型流与工具批次上（`_drive_loop` 只在回合边界看信号，
    工具批次被打断之后同一回合的动作链还会走到下一次请求），所以宿主这一层的派发闸门必须
    自己看信号：已经取消就不再发请求，回一个 `ABORTED` 终态（`_finish` 把它落成 `canceled`）。
    这不是失败，也不是「跑完了」：它是「这一跑被取消，请求没有发出去」。
    """

    def __init__(self, model: Any, reason: str = "") -> None:
        self._result = AssistantMessage(
            provider=str(getattr(model, "provider", "") or ""),
            model=str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            stop_reason=StopReason.ABORTED,
            error_message=reason or "cancelled: 这一跑已取消，不再派发新的模型请求。",
        )

    async def __aiter__(self):
        yield {"type": "aborted"}

    async def result(self) -> AssistantMessage:
        return self._result


class _ContextOverflowRejectedStream:
    """A local second gate rejection with the same recoverable context error contract."""

    def __init__(self) -> None:
        self._final = AssistantMessage(
            content=[],
            stop_reason=StopReason.ERROR,
            error_message=provider_failure(
                "provider_context_overflow",
                "压缩后仍超出模型上下文窗口；已完成的工具操作不会重复执行，请缩小任务或换用窗口更大的模型。",
            ),
        )

    async def __aiter__(self):
        yield {"type": "error"}

    async def result(self) -> AssistantMessage:
        return self._final
