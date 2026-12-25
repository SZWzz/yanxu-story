"""Bounded transport evidence, without Provider payloads, secrets, or extra requests."""
from __future__ import annotations

import asyncio
import json

import pytest

from test_provider_openai_compat import (
    AgentContext, Model, StopReason, UserMessage, WireFixture, delta, done_frame,
    fn_for, requests_of, run, stream_plan, SENTINEL_KEY,
)
from wire_fixture import _Handler


def _headers(monkeypatch, request_id='req-upstream-123'):
    end = _Handler.end_headers
    def end_headers(self):
        self.send_header('X-Request-ID', request_id)
        self.send_header('Set-Cookie', 'private-cookie-sentinel')
        self.send_header('X-Debug-Secret', 'private-header-sentinel')
        return end(self)
    monkeypatch.setattr(_Handler, 'end_headers', end_headers)


def _read(fn):
    async def scenario():
        stream = await fn(Model(id='fixture-model'), AgentContext(messages=[UserMessage(content='private-input-sentinel')]), {})
        async for _event in stream:
            pass
        final = await stream.result()
        return final, getattr(stream, 'transport_diagnostics', {})
    return run(asyncio.wait_for(scenario(), 15))


@pytest.mark.parametrize('mode,reason,finish,done,tail', [
    ('normal', 'terminal', 'stop', True, False),
    ('thinking_eof', 'eof', None, False, False),
    ('missing_done', 'eof', 'stop', False, False),
    ('pending_tail', 'eof', None, False, True),
])
def test_diagnostics_distinguish_eof_from_normal_finish_and_incomplete_tail(monkeypatch, mode, reason, finish, done, tail):
    _headers(monkeypatch)
    secret_thought = 'private-thought-sentinel'
    frames = [delta(reasoning=secret_thought)]
    if mode in ('normal', 'missing_done'):
        frames += [delta(content='private-output-sentinel'), delta(finish_reason='stop')]
    if mode == 'normal':
        frames += [done_frame()]
    if mode == 'pending_tail':
        frames += ['data: {"private":"unterminated-sentinel"}']
    with WireFixture([stream_plan(*frames, close_without_done=True)]) as fixture:
        final, diag = _read(fn_for(fixture))
        assert len(requests_of()) == 1
    assert diag['close_reason'] == reason
    assert diag['http_status'] == 200
    assert diag['upstream_request_ids'] == {'x-request-id': 'req-upstream-123'}
    assert diag['finish_reason'] == finish and diag['done_seen'] is done
    assert bool(diag['pending_event_chars']) == tail
    assert diag['thinking_chars'] == len(secret_thought)
    assert diag['sse_bytes_received'] == sum(len(f.encode('utf-8')) for f in frames)
    assert diag['first_byte_ms'] <= diag['last_byte_ms'] <= diag['elapsed_ms']
    assert diag['close_after_last_byte_ms'] >= 0
    assert (final.stop_reason is StopReason.STOP) == (mode == 'normal')
    raw = json.dumps(diag)
    for secret in (SENTINEL_KEY, 'private-cookie-sentinel', 'private-header-sentinel', 'private-input-sentinel', secret_thought, 'private-output-sentinel', 'unterminated-sentinel'):
        assert secret not in raw


@pytest.mark.parametrize('request_id', [SENTINEL_KEY, 'unsafe/value?token=hidden', 'x' * 200])
def test_untrusted_request_ids_cannot_leak_secrets_or_unbounded_header_values(monkeypatch, request_id):
    _headers(monkeypatch, request_id)
    with WireFixture([stream_plan(delta(reasoning='private'), close_without_done=True)]) as fixture:
        _, diag = _read(fn_for(fixture))
    assert diag['upstream_request_ids'] == {}


def test_host_persists_diagnostics_for_each_exact_request_before_failed_terminal(tmp_path, monkeypatch):
    from test_core_service_flow import _service, _submit_and_wait
    _headers(monkeypatch)
    (tmp_path / 'a.md').write_text('private-source-sentinel', encoding='utf-8')
    first = stream_plan(
        delta(tool_calls=[{'index': 0, 'id': 'c1', 'function': {'name': 'read_file', 'arguments': '{"path":"a.md"}'}}]),
        delta(finish_reason='tool_calls'), done_frame(),
    )
    eof = stream_plan(delta(reasoning='private-thought-sentinel'), close_without_done=True)
    # runner.py 对未产生可见文本/工具调用的 EOF 断流默认重试 2 次（DISCONNECT_RETRY_DELAYS_SECONDS = (0.5, 1.5)）。
    with WireFixture([first, eof, eof, eof]) as fixture:
        service, journal, _ = _service(tmp_path, stream=fn_for(fixture), calls={'core': 0})
        session = service.create_session('alpha')
        turn = _submit_and_wait(service, session['id'], 'diag-eof', '读取 a.md 后回答', {'succeeded', 'failed'})
        assert len(requests_of()) == 4
        events = journal.list_events(session['id'], limit=200)
    diagnostics = [e for e in events if e['type'] == 'provider_stream_diagnostics']
    assert len(diagnostics) == 4
    dispatch = [e['payload'] for e in events if e['type'] == 'context_dispatched']
    assert [e['payload']['model_request_id'] for e in diagnostics] == [e['model_request_id'] for e in dispatch]
    assert [e['payload']['close_reason'] for e in diagnostics] == ['terminal', 'eof', 'eof', 'eof']
    assert [e['payload']['request_ordinal'] for e in diagnostics] == [1, 1, 2, 3]
    assert diagnostics[-1]['sequence'] < next(e['sequence'] for e in events if e['type'] == 'run_failed')
    assert turn['status'] == 'failed' and turn['error_code'] == 'provider_failed'
    assert 'private-source-sentinel' not in json.dumps(diagnostics)


def test_public_diagnostics_are_an_allowlist_not_a_dump_of_stream_state():
    from backend.agent_contracts import public_event
    event = public_event({'type': 'provider_stream_diagnostics', 'payload': {
        'model_request_id': 'local-123', 'request_ordinal': 1, 'close_reason': 'eof',
        'http_status': 200, 'upstream_request_ids': {'x-request-id': 'req-123', 'authorization': SENTINEL_KEY},
        'headers': {'Authorization': SENTINEL_KEY}, 'raw_tail': 'private-tail',
        'private_future_field': 'do-not-publish',
    }})
    raw = json.dumps(event)
    assert event['payload']['model_request_id'] == 'local-123'
    assert event['payload']['close_reason'] == 'eof'
    for private in (SENTINEL_KEY, 'private-tail', 'do-not-publish', 'authorization'):
        assert private not in raw


@pytest.mark.parametrize('plan,reason,status,last_event', [
    ({'kind': 'status', 'code': 503, 'message': 'private-error-body'}, 'http_error', 503, None),
    (stream_plan('data: broken-json\n\n'), 'protocol_error', 200, 'invalid_json'),
    ({'kind': 'hang', 'seconds': 1.3}, 'timeout', None, None),
])
def test_http_protocol_and_timeout_are_distinct_without_retry(plan, reason, status, last_event):
    with WireFixture([plan]) as fixture:
        final, diag = _read(fn_for(fixture, timeout_seconds=1))
        assert len(requests_of()) == 1
    assert final.stop_reason is StopReason.ERROR
    assert diag['close_reason'] == reason
    assert diag['http_status'] == status and diag['last_event'] == last_event
    assert 'private-error-body' not in json.dumps(diag)


def test_request_id_reflecting_the_actual_nonstandard_key_is_rejected(monkeypatch):
    key = 'customSecretValue123'
    _headers(monkeypatch, 'req-' + key)
    with WireFixture([stream_plan(delta(content='ok'), done_frame())]) as fixture:
        _, diag = _read(fn_for(fixture, api_key=key))
    assert diag['upstream_request_ids'] == {}
