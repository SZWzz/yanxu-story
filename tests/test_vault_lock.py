"""A2 判据：一个 vault 只允许一个引擎进程。

桌面端靠「只启动一个 sidecar」保证这一点；服务端有 supervisor，但 supervisor 崩了、
被人手工起了两次、或者两个容器挂了同一个卷时，最后一道防线必须是 vault 自己。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from child_process import popen_python_child

HOLDER_SCRIPT = """
import sys, time
from pathlib import Path
from backend.vault_lock import vault_instance_lock
root = Path(sys.argv[1])
with vault_instance_lock(root):
    print("READY", flush=True)
    time.sleep(300)
"""


def _wait_ready(process) -> None:
    line = process.stdout.readline() if process.stdout else ""
    assert "READY" in line, f"holder did not start: {line!r}"


def test_a_second_holder_on_the_same_vault_is_refused(tmp_path):
    from backend.vault_lock import VaultInUseError, vault_instance_lock

    with vault_instance_lock(tmp_path):
        with pytest.raises(VaultInUseError) as caught:
            with vault_instance_lock(tmp_path):
                pass

    # 独立仓库的 supervisor 按 stderr 里的这个标记停止重试（不复制任意引擎输出）。
    assert "vault_in_use" in str(caught.value)


def test_the_lock_is_released_when_the_holder_exits(tmp_path):
    from backend.vault_lock import vault_instance_lock

    with vault_instance_lock(tmp_path):
        pass
    with vault_instance_lock(tmp_path):
        pass


def test_different_vaults_do_not_conflict(tmp_path):
    from backend.vault_lock import vault_instance_lock

    with vault_instance_lock(tmp_path / "first"), vault_instance_lock(tmp_path / "second"):
        pass


def test_app_startup_is_refused_while_a_process_holds_its_vault(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.vault_lock import VaultInUseError

    vault = tmp_path / "vault"
    vault.mkdir()
    holder = popen_python_child(["-c", HOLDER_SCRIPT, str(vault)])
    try:
        _wait_ready(holder)
        app = main.create_app(_snapshot(tmp_path, vault))
        with pytest.raises(VaultInUseError):
            with TestClient(app):
                pass
    finally:
        holder.kill()
        holder.wait(timeout=10)


def test_a_killed_holder_does_not_leave_a_dead_lock(tmp_path):
    from backend.vault_lock import vault_instance_lock

    vault = tmp_path / "vault"
    vault.mkdir()
    holder = popen_python_child(["-c", HOLDER_SCRIPT, str(vault)])
    try:
        _wait_ready(holder)
        holder.kill()
        holder.wait(timeout=10)
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=10)

    with vault_instance_lock(vault):
        pass


def _snapshot(root: Path, vault: Path):
    from backend.bootstrap.config import load_config_snapshot

    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        "app:\n  name: Vault Lock\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {vault}\n  plugins_dir: {root / 'plugins'}\n"
        "authentication:\n  enabled: false\n  password: ''\n  api_key: ''\n  secret_key: ''\n"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("9.0.0-test\n", encoding="utf-8")
    return load_config_snapshot(
        source_root=root,
        cwd=root,
        environ={"STORYIDE_CONFIG_FILE": str(config_path)},
    )
