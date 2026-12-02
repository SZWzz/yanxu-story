"""Offline/local HTTP EOF diagnostics. No credentials or author data are read."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for extra in (ROOT, ROOT / 'tests', ROOT / 'tests/agent_core', ROOT / 'tests/agent_runtime'):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from test_provider_openai_compat import call_stream, fn_for, UserMessage
from wire_fixture import WireFixture, delta, done_frame, stream_plan


def collect():
    thought = 'diagnostic thinking ' * 20
    answer = 'diagnostic answer'
    cases = {
        'normal_lf': ([delta(reasoning=thought), delta(content=answer), delta(finish_reason='stop'), done_frame()], 'stop', 'stop', True),
        'normal_crlf': ([f.replace('\n', '\r\n') for f in [delta(reasoning=thought), delta(content=answer), delta(finish_reason='stop'), done_frame()]], 'stop', 'stop', True),
        'thinking_then_eof': ([delta(reasoning=thought)], 'error', None, False),
        'answer_and_finish_but_no_done': ([delta(content=answer), delta(finish_reason='stop')], 'error', 'stop', True),
        'done_without_final_separator': ([delta(content=answer), delta(finish_reason='stop'), 'data: [DONE]\n'], 'error', 'stop', True),
        'pending_answer_finish_without_separator': ([delta(reasoning=thought), delta(content=answer, finish_reason='stop').rstrip('\n')], 'error', None, False),
        'answer_then_eof_without_finish': ([delta(content=answer)], 'error', None, True),
    }
    results = []
    for name, (frames, expected_stop, expected_raw, has_answer) in cases.items():
        with WireFixture([stream_plan(*frames, close_without_done=True)]) as fixture:
            kinds, final = call_stream(fn_for(fixture), [UserMessage(content='local protocol diagnostic')])
        text = ''.join(getattr(b, 'text', '') for b in final.content)
        thinking = ''.join(getattr(b, 'thinking', '') for b in final.content)
        stop = getattr(final.stop_reason, 'value', final.stop_reason)
        assert stop == expected_stop, (name, stop)
        assert final.raw_stop_reason == expected_raw, (name, final.raw_stop_reason)
        assert bool(text) == has_answer, (name, text)
        results.append({'case': name, 'stop_reason': stop, 'raw_stop_reason': final.raw_stop_reason,
                        'text_chars': len(text), 'thinking_chars': len(thinking), 'last_event': kinds[-1],
                        'error_code': (final.error_message or '').split(':', 1)[0] if final.error_message else None})
    return {'remote_provider_requests': 0, 'local_http_cases': results}


def test_eof_patterns_are_distinguished_and_never_report_incomplete_content_as_success():
    assert len(collect()['local_http_cases']) == 7


if __name__ == '__main__':
    print(json.dumps(collect(), ensure_ascii=False, indent=2))
