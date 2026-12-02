"""Exercise a real frozen Agent round trip against a loopback protocol fixture."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from stub_openai_server import StubProvider  # noqa: E402


def call(base, method, route, payload=None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request = urllib.request.Request(base + route, data=data, method=method, headers={'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode('utf-8'))


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--command', required=True)
    args = parser.parse_args()
    executable = Path(args.command).resolve()
    resources = executable.parent / '_internal'
    with tempfile.TemporaryDirectory(prefix='yanxu-agent-turn-') as temporary:
        temp = Path(temporary)
        workspace = temp / '新建工作区 with spaces'
        workspace.mkdir()
        readonly_probe = temp / 'fsync-probe'
        readonly_probe.write_bytes(b'probe')
        try:
            with readonly_probe.open('rb') as handle:
                os.fsync(handle.fileno())
            print('diagnostic: fsync read-only file passed')
        except OSError as exc:
            print(f'diagnostic: fsync read-only file {type(exc).__name__}: {exc}')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        env = {**os.environ, 'NOTES_DIR': str(workspace), 'PLUGINS_DIR': str(temp / 'plugins'), 'STORYIDE_CONFIG_FILE': str(resources / 'config.yaml'), 'STORYIDE_RESOURCE_ROOT': str(resources), 'STORYIDE_HOST': '127.0.0.1', 'PORT': str(port), 'AUTHENTICATION_ENABLED': 'false', 'DEMO_MODE': 'false', 'PYTHONIOENCODING': 'utf-8', 'PYTHONUNBUFFERED': '1', 'STORYIDE_PROVIDER_CONFIG_FILE': str(temp / 'providers.json'), 'OPENCODE_AUTH_FILE': str(temp / 'auth.json'), 'XDG_CONFIG_HOME': str(temp / 'config')}
        env.pop('PYTHONPATH', None)
        log_path = temp / 'sidecar.log'
        with log_path.open('w', encoding='utf-8') as log:
            child = subprocess.Popen([str(executable)], cwd=temp, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    if child.poll() is not None:
                        raise AssertionError(f'sidecar exited: {child.returncode}')
                    try:
                        status, health = call(base, 'GET', '/health')
                        if status == 200:
                            break
                    except (OSError, ValueError):
                        pass
                    time.sleep(0.2)
                else:
                    raise AssertionError('health timed out')
                status, config = call(base, 'GET', '/api/config')
                assert status == 200, (status, config)
                project = config['story']['projectId']
                scope = f'?project_id={project}'
                status, tasks = call(base, 'GET', '/api/agent/tasks' + scope)
                print('task list:', status, json.dumps(tasks, ensure_ascii=False)[:1000])
                assert status == 200, (status, tasks)
                status, sessions = call(base, 'GET', '/api/agent/sessions' + scope)
                print('session list:', status, json.dumps(sessions, ensure_ascii=False)[:1000])
                assert status == 200, (status, sessions)
                with StubProvider(text='Packaged Agent round trip verified.') as stub:
                    status, settings = call(base, 'PUT', '/api/story/model-settings' + scope, {'provider': 'openai', 'base_url': stub.base_url, 'model': 'stub-writer', 'api_key': 'local-protocol-fixture', 'timeout_seconds': 30})
                    assert status == 200, (status, settings)
                    status, session = call(base, 'POST', '/api/agent/sessions' + scope, {'title': 'packaged Agent regression'})
                    print('session create:', status)
                    assert status == 200, (status, session)
                    route = f"/api/agent/sessions/{session['id']}"
                    status, submission = call(base, 'POST', route + '/messages' + scope, {'request_id': 'packaged-turn-check', 'content': '请只回复一句确认，不修改文件。'})
                    print('message submission:', status, json.dumps(submission, ensure_ascii=False)[:1500])
                    assert status in (200, 202), (status, submission)
                    deadline = time.monotonic() + 90
                    while time.monotonic() < deadline:
                        status, timeline = call(base, 'GET', route + scope)
                        assert status == 200, (status, timeline)
                        turns = timeline.get('turns', [])
                        if turns and turns[-1]['status'] in {'succeeded', 'failed', 'canceled', 'outcome_unknown'}:
                            print('final turn:', json.dumps(turns[-1], ensure_ascii=False)[:2500])
                            assert turns[-1]['status'] == 'succeeded', turns[-1]
                            assert 'Packaged Agent round trip verified.' in json.dumps(timeline, ensure_ascii=False)
                            print('packaged Agent turn: passed')
                            return 0
                        time.sleep(0.25)
                    raise AssertionError('Agent round trip timed out')
            finally:
                child.terminate()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=10)
                print('---- frozen sidecar log ----')
                print(log_path.read_text(encoding='utf-8', errors='replace')[-15000:])
                database = workspace / '.storyide' / 'agent.sqlite3'
                if database.is_file():
                    connection = sqlite3.connect(database)
                    try:
                        for table in ['agent_v2_submissions', 'agent_v2_turns', 'agent_v2_attempts']:
                            try:
                                rows = connection.execute(f'SELECT status, error_code, error_message FROM {table}').fetchall()
                                print(table, rows)
                            except sqlite3.Error as exc:
                                print(table, type(exc).__name__)
                    finally:
                        connection.close()


if __name__ == '__main__':
    raise SystemExit(main())
