import json
import os
from pathlib import Path
from child_process import run_python_child
from test_bootstrap_runtime import _snapshot


def test_factory_does_not_copy_plugins_from_started_default_app(tmp_path):
    first = _snapshot(tmp_path / 'first', 'First', 'first-project')
    second = _snapshot(tmp_path / 'second', 'Second', 'second-project')
    plugins = Path(first.as_dict()['storage']['plugins_dir'])
    plugins.mkdir(parents=True)
    (plugins / 'private_probe.py').write_text(
        "from fastapi import APIRouter\n"
        "class Plugin:\n"
        "    enabled = True\n"
        "    def get_routes(self):\n"
        "        router = APIRouter()\n"
        "        @router.get('/origin')\n"
        "        async def origin(): return {'owner': 'FIRST_PRIVATE_PLUGIN'}\n"
        "        return router\n", encoding='utf-8')
    script = '''
import json, os
from pathlib import Path
from fastapi.testclient import TestClient
from backend import main
from backend.bootstrap.config import load_config_snapshot
main._sweep_stale_archives = lambda: None
with TestClient(main.app) as first_client:
    first = first_client.get('/api/plugins/private_probe/origin')
    root = Path(os.environ['SECOND_CONFIG']).parent
    snapshot = load_config_snapshot(source_root=root, cwd=root, environ={'STORYIDE_CONFIG_FILE':os.environ['SECOND_CONFIG']})
    second_app = main.create_app(snapshot)
    with TestClient(second_app) as second_client:
        second = second_client.get('/api/plugins/private_probe/origin')
        print(json.dumps({'first': first.status_code, 'second': second.status_code, 'body': second.text}))
'''
    env = dict(os.environ)
    env.update(STORYIDE_CONFIG_FILE=str(tmp_path/'first/config.yaml'),
               NOTES_DIR=str(tmp_path/'first/vault'), PLUGINS_DIR=str(plugins),
               SECOND_CONFIG=str(tmp_path/'second/config.yaml'))
    result = run_python_child(['-c',script], env=env, timeout=25)
    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout.strip().splitlines()[-1])
    assert row['first'] == 200, row
    assert 'FIRST_PRIVATE_PLUGIN' not in row['body'], row


def test_provider_batching_has_a_bounded_flush_for_small_slow_frames():
    import asyncio
    from backend.agent_runtime.provider import OpenAICompatStream, _Parser
    from backend.agent_service import ASSISTANT_DELTA_BATCH_CHARS

    async def scenario():
        parser = _Parser(model_id='fixture', provider='openai')
        stream = OpenAICompatStream(parser, text_delta_batch_chars=ASSISTANT_DELTA_BATCH_CHARS)
        stream.attach(asyncio.get_running_loop(), asyncio.Event())
        async def read_delta():
            async for event in stream:
                if event['type'] == 'text_delta':
                    return event['text_delta']
        reader = asyncio.create_task(read_delta())
        parser.text.append('首个短片段')
        stream._push('delta', ('text_delta', '首个短片段'))
        completed, _ = await asyncio.wait({reader}, timeout=0.2)
        emitted_before_completion = bool(completed)
        stream._push('done', parser.snapshot(terminal=True))
        text = await asyncio.wait_for(reader, timeout=1)
        assert text == '首个短片段'
        assert emitted_before_completion, '已收到正文，但200ms后仍无text_delta；必须等1024字符或done才能刷新'
    asyncio.run(scenario())


def test_failed_project_file_removal_can_be_retried(tmp_path, monkeypatch):
    import pytest
    import backend.project_service as projects
    from backend.bootstrap.runtime import AppRuntime
    from backend.project_context import context_for_runtime
    runtime = AppRuntime(_snapshot(tmp_path/'delete', 'Delete', 'default'))
    projects.create_project(runtime, {'project_id':'novel', 'name':'小说'})
    context = context_for_runtime(runtime, 'novel')
    (context.notes_root/'chapter.md').write_text('正文', encoding='utf-8')
    original = projects.shutil.rmtree
    def fail(*args, **kwargs):
        raise PermissionError('injected sharing violation')
    monkeypatch.setattr(projects.shutil, 'rmtree', fail)
    with pytest.raises(PermissionError):
        projects.delete_project(runtime, 'novel', {'confirm':True})
    monkeypatch.setattr(projects.shutil, 'rmtree', original)
    result = projects.delete_project(runtime, 'novel', {'confirm':True})
    assert result['storage_removed']
    assert not context.notes_root.exists()
