"""Keep the opt-in real-vault guard compatible with supported pytest versions."""

import os
from pathlib import Path
import shutil
import textwrap
from types import SimpleNamespace

import pytest
import vaultguard
from child_process import child_interpreter, run_python_child


def test_vaultguard_uses_pytest_exit_code_when_a_real_vault_touch_is_seen(tmp_path, capsys):
    log = tmp_path / "events.jsonl"
    log.write_text('["test-vaultguard", "open", "story.sqlite3"]', encoding="utf-8")
    session = SimpleNamespace(exitstatus=pytest.ExitCode.OK)

    vaultguard._check_accesses(session, log)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
    assert "story.sqlite3" in capsys.readouterr().out


def test_test_process_starts_with_throwaway_storage():
    # A child inheriting this environment can import backend.main without
    # booting the application against the checkout's configured notes.
    for setting in ("NOTES_DIR", "PLUGINS_DIR"):
        root = Path(os.environ[setting])
        assert root.is_absolute() and root.is_dir()
        assert not root.is_relative_to(Path(__file__).resolve().parents[1] / "data")


def _probe(tmp_path, code):
    """Run a genuine pytest session with a synthetic, disposable 'real' vault."""
    tests = tmp_path / "tests"
    tests.mkdir()
    plugin = Path(vaultguard.__file__)
    shutil.copy2(plugin, tests)
    bootstrap = plugin.with_name("vaultguard_bootstrap")
    if bootstrap.is_dir():
        shutil.copytree(bootstrap, tests / bootstrap.name, ignore=shutil.ignore_patterns("__pycache__"))
    root = tmp_path / "data" / ".storyide"
    root.mkdir(parents=True)
    db = root / "story.sqlite3"
    db.write_bytes(b"untouched")
    (tmp_path / "test_example.py").write_text(
        "import os, sqlite3, subprocess\nfrom pathlib import Path\n"
        f"interpreter = {child_interpreter()!r}\n"
        "db = Path('data/.storyide/story.sqlite3')\n" + textwrap.dedent(code),
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(tests), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    result = run_python_child(
        ["-m", "pytest", "-q", "-p", "vaultguard", "test_example.py"], cwd=tmp_path, env=env, timeout=30,
    )
    return result, db


def test_another_process_advancing_the_clock_does_not_blame_the_running_test(tmp_path):
    result, _ = _probe(tmp_path, """
        def test_active():
            env = {**os.environ, "PYTHONPATH": ""}
            subprocess.run([interpreter, "-I", "-c",
                "import os, sys; os.utime(sys.argv[1], (2000000000, 2000000000))", str(db)],
                env=env, check=True)
            assert db.stat().st_mtime == 2000000000
    """)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("attempt", [
    "db.read_bytes()",
    "db.with_suffix('.sqlite3-wal').write_bytes(b'bad')",
    "sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True).close()",
    "Path('replacement').replace(db)",
    "db.unlink()",
])
def test_attempts_are_denied_before_io_and_fail_even_when_caught(tmp_path, attempt):
    result, db = _probe(tmp_path, f"""
        def test_caught():
            Path('replacement').write_bytes(b"bad")
            try:
                {attempt}
            except PermissionError:
                pass
    """)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert "blocked vault accesses" in result.stdout and "test_caught" in result.stdout
    assert db.read_bytes() == b"untouched" and not db.with_suffix(".sqlite3-wal").exists()


def test_python_child_cannot_write_the_guarded_vault(tmp_path):
    result, db = _probe(tmp_path, """
        def test_child():
            child = subprocess.run([interpreter, "-c",
                "from pathlib import Path\\ntry: Path('data/.storyide/story.sqlite3').write_bytes(b'bad')"
                "\\nexcept PermissionError: pass"])
            assert child.returncode == 0
    """)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert "blocked vault accesses" in result.stdout and "test_child" in result.stdout
    assert db.read_bytes() == b"untouched"


def test_api_client_uses_the_fixture_registry_for_real_requests(api_client, tmp_path):
    from backend import main

    runtime = api_client.app.state.runtime
    assert runtime.project_contexts is main._project_contexts
    assert Path(runtime.config["storage"]["notes_dir"]) == tmp_path
    assert api_client.get("/api/config").status_code == 200


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks requires privileges on Windows")
def test_link_removal_checks_the_entry_but_reading_follows_the_link(tmp_path):
    result, _ = _probe(tmp_path, """
        def test_outside_link():
            link = Path("alias")
            link.symlink_to(db)
            link.unlink()
    """)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks requires privileges on Windows")
def test_reading_a_link_into_the_vault_is_reported(tmp_path):
    result, _ = _probe(tmp_path, """
        def test_link_read():
            link = Path("alias")
            link.symlink_to(db)
            try:
                link.read_bytes()
            except PermissionError:
                pass
    """)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert "blocked vault accesses" in result.stdout and "test_link_read" in result.stdout


@pytest.mark.skipif(not hasattr(os, "fork"), reason="POSIX fork only")
def test_a_fork_cannot_hide_a_blocked_read(tmp_path):
    result, _ = _probe(tmp_path, """
        def test_fork():
            pid = os.fork()
            if not pid:
                try:
                    db.read_bytes()
                except PermissionError:
                    os._exit(0)
                os._exit(2)
            assert os.waitpid(pid, 0)[1] == 0
    """)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert "blocked vault accesses" in result.stdout and "test_fork" in result.stdout


def test_caught_read_during_session_cleanup_is_still_reported(tmp_path):
    result, _ = _probe(tmp_path, """
        def test_cleanup(pytestconfig):
            def cleanup():
                try:
                    db.read_bytes()
                except PermissionError:
                    pass
            pytestconfig.add_cleanup(cleanup)
    """)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert "blocked vault accesses" in result.stdout


def test_renaming_the_whole_vault_is_blocked(tmp_path):
    result, db = _probe(tmp_path, """
        def test_move():
            try:
                db.parent.parent.rename('other')
            except PermissionError:
                pass
    """)
    assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stdout + result.stderr
    assert db.read_bytes() == b"untouched"
