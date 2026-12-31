import { describe, expect, it } from 'vitest';
import type { AgentEventPayload } from './agentStream';
import { projectTurnTranscript } from './turnTranscript';

const e = (sequence: number, type: string, payload: Record<string, unknown> = {}): AgentEventPayload => ({
  sequence, type, turn_id: 't1', attempt_id: 'a1', payload,
});
const project = (events: AgentEventPayload[], text = '', outcome = 'running' as const) =>
  projectTurnTranscript(events, { assistantText: text, answerFinal: outcome !== 'running', outcome });

describe('chronological turn transcript', () => {
  it('drops only the rejected attempt’s streamed answer and keeps earlier answers, tools and the retry', () => {
    const events = [
      e(1, 'run_started'),
      e(2, 'assistant_message_delta', { text_delta: '请确认。' }),
      e(3, 'run_waiting'),
      { ...e(4, 'run_started'), attempt_id: 'a2' },
      { ...e(5, 'assistant_thinking_delta', { thinking_delta: '核对资料' }), attempt_id: 'a2' },
      { ...e(6, 'tool_requested', { tool_call_id: 'read-1', tool_name: 'read_chapter' }), attempt_id: 'a2' },
      { ...e(7, 'assistant_message_delta', { text_delta: 'stream error: ' }), attempt_id: 'a2' },
      { ...e(8, 'assistant_message_delta', { text_delta: 'stream disconnected before completion' }), attempt_id: 'a2' },
      { ...e(9, 'run_failed', { code: 'provider_invalid_output', partial_text: null }), attempt_id: 'a2' },
    ];
    const failed = projectTurnTranscript(events, {
      assistantText: 'stream error: stream disconnected before completion', answerFinal: false, outcome: 'failed',
    });
    expect(failed.map(p => p.kind)).toEqual(['answer', 'thinking', 'tools']);
    expect(failed[0]).toMatchObject({ text: '请确认。' });
    const retried = projectTurnTranscript([...events,
      { ...e(10, 'run_retry'), attempt_id: 'a3' },
      { ...e(11, 'assistant_message_delta', { text_delta: '正常回复' }), attempt_id: 'a3' },
    ], { assistantText: '正常回复', answerFinal: false, outcome: 'running' });
    expect(retried.filter(p => p.kind === 'answer').map(p => p.text)).toEqual(['请确认。', '正常回复']);
  });

  it('keeps a partial answer that the failed event explicitly preserves', () => {
    const parts = projectTurnTranscript([
      e(1, 'assistant_message_delta', { text_delta: '半段正文' }),
      e(2, 'run_failed', { code: 'provider_invalid_output', partial_text: '半段正文' }),
    ], { assistantText: '', answerFinal: false, outcome: 'failed' });
    expect(parts).toEqual([expect.objectContaining({ kind: 'answer', text: '半段正文' })]);
  });

  it('keeps thinking, answers and tool batches in their actual order, merging only adjacent deltas', () => {
    const parts = project([
      e(1, 'run_started'), e(2, 'context_dispatched'),
      e(3, 'assistant_thinking_delta', { thinking_delta: '先核对' }),
      e(4, 'assistant_thinking_delta', { thinking_delta: '资料。' }),
      e(5, 'assistant_message_delta', { text_delta: '我先读取。' }),
      e(6, 'tool_requested', { tool_name: 'read_chapter', tool_call_id: 'read-1' }),
      e(7, 'tool_finished', { tool_name: 'read_chapter', tool_call_id: 'read-1' }),
      e(8, 'context_dispatched'),
      e(9, 'assistant_thinking_delta', { thinking_delta: '现在核对关系。' }),
      e(10, 'assistant_message_delta', { text_delta: '关系' }),
      e(11, 'assistant_message_delta', { text_delta: '已核对。' }),
      e(12, 'assistant_message_completed', { text: '我先读取。关系已核对。' }),
    ], '我先读取。关系已核对。');
    expect(parts.map(p => p.kind)).toEqual(['thinking', 'answer', 'tools', 'thinking', 'answer']);
    expect(parts.filter(p => p.kind === 'answer').map(p => p.text)).toEqual(['我先读取。', '关系已核对。']);
    expect(parts.filter(p => p.kind === 'thinking').map(p => p.events.filter(e => e.type === 'assistant_thinking_delta').map(e => e.payload?.thinking_delta).join('')))
      .toEqual(['先核对资料。', '现在核对关系。']);
  });

  it('opens a new live thought after an answer and a new model request', () => {
    const parts = project([
      e(1, 'assistant_message_delta', { text_delta: '先查资料。' }),
      e(2, 'tool_requested', { tool_name: 'search_story_context', tool_call_id: 's1' }),
      e(3, 'tool_finished', { tool_name: 'search_story_context', tool_call_id: 's1' }),
      e(4, 'context_dispatched'),
    ]);
    expect(parts.map(p => p.kind)).toEqual(['answer', 'tools', 'thinking']);
    expect(parts.at(-1)?.closed).toBe(false);
    expect(parts[0].closed).toBe(true);
  });

  it('updates a delayed tool result in its original batch without moving it below the next thought', () => {
    const parts = project([
      e(1, 'tool_requested', { tool_name: 'web_search', tool_call_id: 'search' }),
      e(2, 'assistant_thinking_delta', { thinking_delta: '继续检查。' }),
      e(3, 'tool_finished', { tool_name: 'web_search', tool_call_id: 'search', result: { ok: true } }),
    ]);
    expect(parts.map(p => p.kind)).toEqual(['tools', 'thinking']);
    expect(parts[0].events.filter(e => e.type.startsWith('tool_')).map(e => e.type)).toEqual(['tool_requested', 'tool_finished']);
    expect(parts[1].closed).toBe(false);
  });

  it('keeps completed canonical text when only rows or a retained tail survive recovery', () => {
    const parts = projectTurnTranscript([e(5, 'assistant_message_delta', { text_delta: '尾段' })], {
      assistantText: '完整回答包含尾段', answerFinal: true, outcome: 'succeeded',
    });
    expect(parts.filter(p => p.kind === 'answer').map(p => p.text)).toEqual(['完整回答包含尾段']);
    expect(projectTurnTranscript([], { assistantText: '旧回答', answerFinal: true, outcome: 'succeeded' }))
      .toEqual([expect.objectContaining({ kind: 'answer', text: '旧回答', closed: true })]);
  });

  it('preserves the saved partial answer of a failed turn after event history was truncated', () => {
    const parts = projectTurnTranscript([
      e(9, 'assistant_message_delta', { text_delta: '已保存的末段。' }),
      e(10, 'run_failed'),
    ], { assistantText: '前面已经输出。已保存的末段。', answerFinal: false, outcome: 'failed' });
    expect(parts.filter(p => p.kind === 'answer').map(p => p.text)).toEqual(['前面已经输出。已保存的末段。']);
    expect(parts.every(p => p.closed)).toBe(true);
  });

  it('does not combine thoughts across approval resumes or retries, and keeps stable disclosure keys', () => {
    const first = [e(1, 'run_started'), e(2, 'assistant_thinking_delta', { thinking_delta: '批准前' })];
    const oldKey = project(first)[0].key;
    const parts = project([...first, e(3, 'run_waiting'), { ...e(4, 'run_started'), attempt_id: 'a2' },
      { ...e(5, 'assistant_thinking_delta', { thinking_delta: '批准后' }), attempt_id: 'a2' }]);
    expect(parts.map(p => p.kind)).toEqual(['thinking', 'thinking']);
    expect(parts[0].key).toBe(oldKey);
    expect(parts[0].closed).toBe(true);
    expect(parts[1].closed).toBe(false);
  });

  it('settles an approved call in its original position across attempts', () => {
    const parts = project([
      e(1, 'run_started'),
      e(2, 'assistant_message_delta', { text_delta: '请确认写入。' }),
      e(3, 'tool_requested', { tool_name: 'write_chapter', tool_call_id: 'approved-call' }),
      e(4, 'approval_required', { approvals: [{ tool_name: 'write_chapter', tool_call_id: 'approved-call' }] }),
      e(5, 'run_waiting'),
      { ...e(6, 'run_started'), attempt_id: 'a2' },
      { ...e(7, 'tool_finished', { tool_name: 'write_chapter', tool_call_id: 'approved-call' }), attempt_id: 'a2' },
      { ...e(8, 'context_dispatched'), attempt_id: 'a2' },
      { ...e(9, 'assistant_thinking_delta', { thinking_delta: '核对写入回执。' }), attempt_id: 'a2' },
    ]);
    expect(parts.map(p => p.kind)).toEqual(['answer', 'tools', 'thinking']);
    expect(parts[1].events.some(e => e.type === 'tool_finished')).toBe(true);
  });
});
