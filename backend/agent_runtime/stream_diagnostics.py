"""Bounded transport metadata only: never retain headers, payloads or text."""
from __future__ import annotations

import re
import threading
import time
from typing import Any, Mapping

_ID_HEADERS = ('x-request-id', 'request-id', 'x-trace-id', 'cf-ray')
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')
_NUMBERS = frozenset({
    'schema_version', 'request_ordinal', 'http_status', 'sse_bytes_received',
    'frames_received', 'pending_event_chars', 'text_chars', 'thinking_chars',
    'first_byte_ms', 'last_byte_ms', 'elapsed_ms', 'close_after_last_byte_ms',
})
_CLOSE = frozenset({'terminal', 'eof', 'timeout', 'transport_error', 'http_error',
                    'protocol_error', 'provider_error', 'cancelled', 'reader_ended'})
_EVENTS = frozenset({'thinking', 'text', 'tool_call', 'finish', 'usage', 'other', 'invalid_json', 'done', 'error'})
_FINISH = frozenset({'stop', 'end', 'end_turn', 'tool_calls', 'tool_use', 'function_call', 'length', 'max_tokens', 'content_filter', 'pause_turn', 'other'})


def _safe_id(value: Any, secret: str = '') -> str | None:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        return None
    if value.lower().startswith(('sk-', 'bearer', 'api_key', 'token-')) or (secret and secret in value):
        return None
    return value


def public_stream_diagnostics(value: Any) -> dict[str, Any]:
    """Explicit allowlist for both stored host events and browser projections."""
    if not isinstance(value, Mapping):
        return {}
    result: dict[str, Any] = {}
    for key in _NUMBERS:
        item = value.get(key)
        if key in value and (item is None or (type(item) is int and 0 <= item <= 10**12)):
            result[key] = item
    for key, allowed in (('close_reason', _CLOSE), ('last_event', _EVENTS),
                         ('finish_reason', _FINISH),
                         ('content_type', frozenset({'text/event-stream', 'application/json', 'other'}))):
        item = value.get(key)
        if key in value and (item is None or isinstance(item, str) and item in allowed):
            result[key] = item
    if type(value.get('done_seen')) is bool:
        result['done_seen'] = value['done_seen']
    local_id = _safe_id(value.get('model_request_id'))
    if local_id:
        result['model_request_id'] = local_id
    ids = value.get('upstream_request_ids')
    if isinstance(ids, Mapping):
        result['upstream_request_ids'] = {
            key: clean for key in _ID_HEADERS
            if (clean := _safe_id(ids.get(key))) is not None
        }
    return result


class StreamDiagnostics:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._started: float | None = None
        self._last: float | None = None
        self._data: dict[str, Any] = {
            'schema_version': 1, 'http_status': None, 'content_type': None,
            'upstream_request_ids': {}, 'sse_bytes_received': 0, 'frames_received': 0,
            'pending_event_chars': 0, 'done_seen': False, 'last_event': None,
            'finish_reason': None, 'close_reason': None, 'text_chars': 0, 'thinking_chars': 0,
            'first_byte_ms': None, 'last_byte_ms': None, 'elapsed_ms': None,
            'close_after_last_byte_ms': None,
        }

    def begin(self) -> None:
        with self._lock:
            self._started = time.monotonic()

    def headers(self, response: Any, secret: str) -> None:
        # Read only these individual fields; never copy the header collection.
        with self._lock:
            self._data['http_status'] = response.status
            content_type = str(response.getheader('content-type') or '').split(';', 1)[0].strip().lower()
            self._data['content_type'] = content_type if content_type in ('text/event-stream', 'application/json') else 'other'
            self._data['upstream_request_ids'] = {
                key: clean for key in _ID_HEADERS
                if (clean := _safe_id(response.getheader(key), secret)) is not None
            }

    def received(self, raw: bytes) -> None:
        with self._lock:
            if self._data['close_reason'] is not None or self._started is None:
                return
            now = time.monotonic()
            millis = max(0, int((now - self._started) * 1000))
            if self._data['first_byte_ms'] is None:
                self._data['first_byte_ms'] = millis
            self._data['last_byte_ms'] = millis
            self._last = now
            self._data['sse_bytes_received'] += len(raw)

    def pending(self, chars: int) -> None:
        with self._lock:
            if self._data['close_reason'] is None:
                self._data['pending_event_chars'] = chars

    def frame(self, payload: Any = None, *, done: bool = False) -> None:
        with self._lock:
            if self._data['close_reason'] is not None:
                return
            self._data['frames_received'] += 1
            if done:
                self._data.update(last_event='done', done_seen=True)
                return
            kind = 'invalid_json' if payload is None else 'other'
            if isinstance(payload, Mapping):
                event_type = payload.get('type')
                if event_type in ('response.completed', 'response.incomplete', 'message_stop'):
                    kind = 'finish'
                elif event_type in ('response.output_text.delta',):
                    kind = 'text'
                elif event_type in ('response.reasoning_text.delta', 'response.reasoning_summary_text.delta'):
                    kind = 'thinking'
                elif event_type in ('response.output_item.added', 'response.function_call_arguments.delta'):
                    kind = 'tool_call'
                elif event_type == 'error' or isinstance(payload.get('error'), Mapping):
                    kind = 'error'
                choices = payload.get('choices')
                choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], Mapping) else {}
                patch = choice.get('delta') if isinstance(choice.get('delta'), Mapping) else {}
                if choice.get('finish_reason'):
                    kind = 'finish'
                elif patch.get('reasoning_content') or patch.get('reasoning'):
                    kind = 'thinking'
                elif patch.get('content'):
                    kind = 'text'
                elif patch.get('tool_calls'):
                    kind = 'tool_call'
                elif isinstance(payload.get('usage'), Mapping):
                    kind = 'usage'
            self._data['last_event'] = kind

    def finish(self, reason: str, parser: Any) -> None:
        with self._lock:
            if self._data['close_reason'] is not None or self._started is None:
                return
            now = time.monotonic()
            raw_finish = parser.raw_finish
            self._data.update(
                close_reason=reason,
                finish_reason=raw_finish if raw_finish in _FINISH or raw_finish is None else 'other',
                text_chars=sum(map(len, parser.text)), thinking_chars=sum(map(len, parser.thinking)),
                elapsed_ms=max(0, int((now - self._started) * 1000)),
                close_after_last_byte_ms=max(0, int((now - self._last) * 1000)) if self._last is not None else None,
            )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return public_stream_diagnostics(self._data) if self._started is not None else {}
