from __future__ import annotations

import errno
from pathlib import Path
import sqlite3

import pytest

from backend import agent_database
from backend.agent_store import AgentStore
from backend.project_context import ProjectContext


def _windows_file_sync(monkeypatch, *, fail_writable=False):
    """Model the CRT _commit contract observed on the native Windows runner."""
    real_open = Path.open
    real_fsync = agent_database.os.fsync
    handles = []
    synced = []

    def tracked_open(path, *args, **kwargs):
        handle = real_open(path, *args, **kwargs)
        if path.name == 'agent.sqlite3' and path.parent.name.startswith('.agent-migration-'):
            handles.append(handle)
        return handle

    def windows_fsync(fd):
        for handle in handles:
            if not handle.closed and handle.fileno() == fd:
                if not handle.writable():
                    raise OSError(errno.EBADF, 'Bad file descriptor')
                if fail_writable:
                    raise OSError(errno.EIO, 'sync failed')
                synced.append(fd)
        return real_fsync(fd)

    monkeypatch.setattr(Path, 'open', tracked_open)
    monkeypatch.setattr(agent_database.os, 'fsync', windows_fsync)
    return synced


def test_new_agent_database_is_published_with_windows_file_sync(tmp_path, monkeypatch):
    context = ProjectContext(tmp_path / '新建工作区 with spaces', 'alpha')
    store = context.story_store
    assert not context.agent_db_path.exists()
    synced = _windows_file_sync(monkeypatch)

    agents = AgentStore(store)
    session = agents.create_session(title='new Windows workspace')

    assert synced, 'the file durability barrier must remain in place'
    assert agents.get_session(session['id'])['title'] == 'new Windows workspace'
    reopened = AgentStore(ProjectContext(context.vault_root, 'alpha').story_store)
    assert reopened.get_session(session['id']) is not None


def test_failed_sync_does_not_publish_a_partial_agent_database(tmp_path, monkeypatch):
    context = ProjectContext(tmp_path / '新建工作区 with spaces', 'alpha')
    store = context.story_store
    _windows_file_sync(monkeypatch, fail_writable=True)

    with pytest.raises(OSError, match='sync failed'):
        AgentStore(store)

    assert not context.agent_db_path.exists()
    with sqlite3.connect(context.story_db_path) as connection:
        assert connection.execute('PRAGMA quick_check').fetchone()[0] == 'ok'


def test_new_workspace_tasks_and_sessions_load_with_windows_file_sync(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main
    from test_desktop_workspace_contract import _snapshot

    vault = tmp_path / '新建工作区 with spaces'
    app = main.create_app(_snapshot(tmp_path / 'config', notes_dir=str(vault)))
    _windows_file_sync(monkeypatch)
    with TestClient(app) as client:
        config = client.get('/api/config').json()
        project = config['story']['projectId']
        scope = f'?project_id={project}'
        tasks = client.get('/api/agent/tasks' + scope)
        assert tasks.status_code == 200, tasks.text
        assert tasks.json()['tasks'] == []
        sessions = client.get('/api/agent/sessions' + scope)
        assert sessions.status_code == 200, sessions.text
        created = client.post('/api/agent/sessions' + scope, json={'title': 'new workspace'})
        assert created.status_code == 200, created.text
