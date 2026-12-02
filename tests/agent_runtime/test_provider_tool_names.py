"""Provider-only tool aliases: legal wire names, canonical gateway/history identities."""
from __future__ import annotations

import json
import re

import pytest

from test_provider_openai_compat import (
    AgentContext, AgentLoopConfig, AssistantMessage, Model, RecordingSink,
    StopReason, SystemMessage, TextContent, ToolCall, ToolResultMessage,
    UserMessage, WireFixture, call_stream, delta, done_frame, fn_for,
    frame, make_tool, ok_result, requests_of, run, run_agent_loop, stream_plan,
    to_tool_declaration,
)
from backend.agent_runtime.history import core_history_json, core_history_objects
from backend.agent_runtime.provider import OpenAICompatStreamFn, build_wire_payload


def _history(names):
    return [SystemMessage(content='Use registered tools.', tools_added=[
        to_tool_declaration(make_tool(n, ok_result)) for n in names
    ]), UserMessage(content='Inspect the result.')]


def _names(payload, protocol):
    return [t['function']['name'] if protocol == 'openai-chat-completions' else t['name'] for t in payload['tools']]


@pytest.mark.parametrize('protocol', ['openai-chat-completions', 'openai-responses', 'anthropic-messages'])
def test_wire_names_are_legal_unique_and_replayable_without_changing_internal_history(protocol):
    names = ['artifact.read', 'artifact_read', '资料.读取', 'a' * 100]
    history = _history(names)
    history += [AssistantMessage(content=[ToolCall(id='c1', name='artifact.read', arguments={})], stop_reason=StopReason.TOOL_USE),
                ToolResultMessage(tool_call_id='c1', tool_name='artifact.read', content=[TextContent(text='original')])]
    saved = core_history_json(history)
    fn = OpenAICompatStreamFn(base_url='http://127.0.0.1:1', endpoint_kind=protocol)
    payload = fn.build_payload(Model(id='fixture-model'), history, {})
    aliases = _names(payload, protocol)
    assert all(re.fullmatch(r'[A-Za-z0-9_-]{1,64}', n) for n in aliases), aliases
    assert len(set(aliases)) == len(names)
    assert aliases[1] == 'artifact_read', 'A normal tool must not steal the dotted tool identity'
    if protocol == 'openai-chat-completions':
        assert payload['messages'][-2]['tool_calls'][0]['function']['name'] == aliases[0]
        assert payload['messages'][-1]['tool_call_id'] == 'c1'
        assert build_wire_payload(Model(id='fixture-model'), history, {}) == payload
    elif protocol == 'openai-responses':
        assert next(i for i in payload['input'] if i.get('type') == 'function_call')['name'] == aliases[0]
    else:
        assert payload['messages'][-2]['content'][0]['name'] == aliases[0]
    assert core_history_json(history) == saved
    restored = core_history_objects(json.loads(json.dumps(saved)))
    assert fn.build_payload(Model(id='fixture-model'), restored, {}) == payload
    # Adding a real tool whose canonical name equals a generated alias cannot collide.
    expanded = fn.build_payload(Model(id='fixture-model'), _history([*names, aliases[0]]), {})
    assert len(set(_names(expanded, protocol))) == len(names) + 1


def _tool_frames(protocol, name):
    def event(d):
        return frame('data: ' + json.dumps(d) + '\n\n')
    if protocol == 'openai-responses':
        return stream_plan(
            event({'type': 'response.output_item.added', 'output_index': 0, 'item': {'type': 'function_call', 'id': 'fc1', 'call_id': 'c1', 'name': name, 'arguments': ''}}),
            event({'type': 'response.completed', 'response': {'output': [{'type': 'function_call', 'id': 'fc1', 'call_id': 'c1', 'name': name, 'arguments': '{}'}]}}),
        )
    if protocol == 'anthropic-messages':
        return stream_plan(
            event({'type': 'message_start', 'message': {}}),
            event({'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'tool_use', 'id': 'c1', 'name': name, 'input': {}}}),
            event({'type': 'message_delta', 'delta': {'stop_reason': 'tool_use'}}),
            event({'type': 'message_stop'}),
        )
    return stream_plan(
        delta(tool_calls=[{'index': 0, 'id': 'c1', 'function': {'name': name[:8], 'arguments': ''}}]),
        delta(tool_calls=[{'index': 0, 'function': {'name': name[8:], 'arguments': '{}'}}]),
        delta(finish_reason='tool_calls'), done_frame(),
    )


@pytest.mark.parametrize('protocol', ['openai-chat-completions', 'openai-responses', 'anthropic-messages'])
def test_response_alias_is_restored_before_core_sees_the_tool_call(protocol):
    history = _history(['artifact.read', 'artifact_read'])
    probe = OpenAICompatStreamFn(base_url='http://127.0.0.1:1', endpoint_kind=protocol)
    alias = _names(probe.build_payload(Model(id='fixture-model'), history, {}), protocol)[0]
    assert alias != 'artifact.read'
    with WireFixture([_tool_frames(protocol, alias)]) as fixture:
        _, final = call_stream(fn_for(fixture, endpoint_kind=protocol), history)
    calls = [b for b in final.content if isinstance(b, ToolCall)]
    assert [(c.name, c.id, c.arguments) for c in calls] == [('artifact.read', 'c1', {})]


def test_aliased_call_executes_the_right_tool_and_returns_canonical_durable_history():
    executed = []
    async def read_artifact(*args):
        executed.append('artifact.read')
        return await ok_result(*args)
    async def wrong_tool(*args):
        executed.append('artifact_read')
        return await ok_result(*args)
    tools = [make_tool('artifact.read', read_artifact), make_tool('artifact_read', wrong_tool)]
    history = _history(['artifact.read', 'artifact_read'])
    probe = OpenAICompatStreamFn(base_url='http://127.0.0.1:1')
    alias = probe.build_payload(Model(id='fixture-model'), history, {})['tools'][0]['function']['name']
    assert re.fullmatch(r'[A-Za-z0-9_-]{1,64}', alias)
    with WireFixture([_tool_frames('openai-chat-completions', alias), stream_plan(delta(content='Read complete.'), delta(finish_reason='stop'), done_frame())]) as fixture:
        config = AgentLoopConfig(stream_fn=fn_for(fixture), tools=tools, model=Model(id='fixture-model'))
        messages = run(run_agent_loop([history[1]], AgentContext(messages=[history[0]], tools=tools), config, None, RecordingSink()))
        bodies = [r['body'] for r in requests_of()]
    assert executed == ['artifact.read']
    assert messages[-1].content[0].text == 'Read complete.'
    results = [m for m in messages if isinstance(m, ToolResultMessage)]
    assert results[0].tool_name == 'artifact.read' and not results[0].is_error
    assert bodies[1]['messages'][-2]['tool_calls'][0]['function']['name'] == alias
    assert bodies[1]['messages'][-1]['tool_call_id'] == 'c1'
    assert alias not in json.dumps(core_history_json(messages))


def test_alias_collision_is_refused_before_sending_a_request(monkeypatch):
    from backend.agent_runtime import provider
    monkeypatch.setattr(provider, '_wire_tool_name', lambda _name: 'same_wire_name')
    with WireFixture([]) as fixture:
        with pytest.raises(ValueError, match='alias collision'):
            call_stream(fn_for(fixture), _history(['artifact.read', 'artifact_read']))
        assert requests_of() == []


def test_child_harness_executes_the_canonical_tool_and_persists_its_own_history(tmp_path):
    from pydantic import BaseModel
    from backend.agent_tools import AgentToolRegistry, ToolDefinition
    from test_child_readonly_runner import _setup, _runner, _run, _request

    class NoArgs(BaseModel):
        pass

    _story, journal, turn, _entity, context = _setup(tmp_path)
    seen = []
    def handler(child_context, _args):
        seen.append((child_context.run_id, child_context.attempt_id))
        return {'findings': 'Read artifact successfully.'}
    registry = AgentToolRegistry([ToolDefinition(
        name='artifact.read', description='Read a result.', args_model=NoArgs,
        category='context.read', access='read', handler=handler,
    )])
    probe = OpenAICompatStreamFn(base_url='http://127.0.0.1:1')
    alias = probe.build_payload(Model(id='fixture-model'), _history(['artifact.read']), {})['tools'][0]['function']['name']
    with WireFixture([
        _tool_frames('openai-chat-completions', alias),
        stream_plan(
            delta(content='Read artifact successfully through artifact.read.'),
            delta(finish_reason='stop'),
            done_frame(),
        ),
    ]) as fixture:
        runner, _unused_script = _runner(
            tmp_path, journal, context, registry=registry,
            stream_fn=fn_for(fixture), model=Model(id='fixture-model'),
            visible_tool_names=('artifact.read',),
        )
        result = _run(runner.delegate(_request(tools=('artifact.read',), budget=2.0)))
        bodies = [r['body'] for r in requests_of()]
    assert result['status'] == 'succeeded', result
    assert result['findings'] == 'Read artifact successfully through artifact.read.'
    child = journal.list_child_runs(turn['id'])[0]
    assert seen == [(child['run_id'], child['current_attempt_id'])]
    assert child['budget_used'] == 2
    attempt = journal.get_child_attempt(child['current_attempt_id'])
    tool_results = [m for m in attempt['history'] if m.get('role') == 'toolResult']
    assert tool_results[0]['tool_name'] == 'artifact.read'
    assert not tool_results[0]['is_error']
    assert alias not in json.dumps(attempt['history'])
    assert len(bodies) == 2
    assert bodies[0]['tools'][0]['function']['name'] == alias
    # 收尾请求会多一条系统消息（真实剩余次数 + 要求交付缺项），所以按内容找那条带工具调用的
    # assistant 消息，而不是写死下标 —— 下标会随宿主注入的消息数而漂移。
    called_names = [
        call['function']['name']
        for message in bodies[1]['messages']
        for call in (message.get('tool_calls') or ())
    ]
    assert called_names == [alias], called_names
    # Terminal duplicate execution must reuse the durable result and spend nothing.
    again = _run(runner.execute(child['child_run_id']))
    assert again['status'] == 'succeeded' and again['duplicate']
    assert journal.get_child_run(child['child_run_id'])['budget_used'] == 2
