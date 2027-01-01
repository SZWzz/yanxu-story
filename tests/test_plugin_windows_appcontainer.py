"""Windows integration checks. Run only our test fixtures, never a user-installed package."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

from backend.plugin_sandbox import confinement
from backend.plugin_sandbox.runtime import PluginProcess, PluginProcessError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="native Windows AppContainer")


def _worker(tmp_path: Path, source: str, **kwargs) -> PluginProcess:
    package = tmp_path / "测试 plugin"
    (package / "plugin").mkdir(parents=True, exist_ok=True)
    (package / "plugin" / "__init__.py").write_text("", encoding="utf-8")
    (package / "plugin" / "main.py").write_text(source, encoding="utf-8")
    return PluginProcess(
        plugin_id="sandbox_fixture", entry="plugin.main:Plugin",
        package_dir=package, storage_dir=tmp_path / "storage", **kwargs,
    )


def test_profile_probe_is_temporary_and_supports_protected_folders(tmp_path):
    from backend.plugin_sandbox import windows_native as native

    with native.profile() as profile:
        assert profile.sid_string.startswith("S-1-15-2-")
        private = tmp_path / "runtime"
        native.make_directory(private, profile)
        (private / "worker.py").write_text("", encoding="utf-8")
        native.make_directory(private / "scratch", profile, writable=True)
        assert (private / "scratch").is_dir()
        folder = native.profile_folder(profile)
        assert folder.is_dir()
    assert not folder.exists()


_PROBE = """
import ctypes
import os
import socket
from pathlib import Path

class Plugin:
    name = "隔离校验"
    def setup(self, ctx):
        self.package = Path(ctx.plugins_dir)
        self.notes = ctx.notes_dir
    def get_tools(self):
        return {"probe": self.probe}
    def probe(self, args):
        token = ctypes.c_void_p()
        adv = ctypes.windll.advapi32
        assert adv.OpenProcessToken(ctypes.c_void_p(-1), 8, ctypes.byref(token))
        flag = ctypes.c_uint()
        size = ctypes.c_uint()
        try:
            assert adv.GetTokenInformation(token, 29, ctypes.byref(flag), 4, ctypes.byref(size))
        finally:
            ctypes.windll.kernel32.CloseHandle(token)
        private = Path(os.environ["HOME"]) / "private.txt"
        private.write_text("自用", encoding="utf-8")
        results = {
            "appcontainer": flag.value,
            "package": (self.package / "asset.txt").read_text(encoding="utf-8"),
            "private": private.read_text(encoding="utf-8"),
            "work": str(self.package),
            "notes": self.notes,
            "has_secret": "YANXU_TEST_PRIVATE" in os.environ,
        }
        for name, fn in (
            ("read_outside", lambda: Path(args["outside"]).read_text(encoding="utf-8")),
            ("write_package", lambda: (self.package / "changed.txt").write_text("no", encoding="utf-8")),
            ("localhost", lambda: socket.create_connection(("127.0.0.1", args["port"]), timeout=1).close()),
        ):
            try:
                fn()
            except OSError:
                results[name] = "blocked"
            else:
                results[name] = "allowed"
        return results
"""


@pytest.mark.parametrize("permissions", [(), ("network",)])
def test_native_token_allows_package_read_and_private_io_only(tmp_path, monkeypatch, permissions):
    secret = tmp_path / "outside.txt"
    secret.write_text("sentinel", encoding="utf-8")
    monkeypatch.setenv("YANXU_TEST_PRIVATE", "not inherited")
    worker = _worker(tmp_path, _PROBE, permissions=permissions, notes_read_dir=tmp_path)
    (worker.package_dir / "asset.txt").write_text("样稿", encoding="utf-8")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        try:
            try:
                assert worker.start()["name"] == "隔离校验"
            except PluginProcessError as exc:
                pytest.fail(f"{exc}, stderr: {worker.stderr_tail()}")
            data = worker.call_tool("probe", {"outside": str(secret), "port": server.getsockname()[1]})
            assert data["appcontainer"] == 1
            assert data["package"] == "样稿" and data["private"] == "自用"
            assert not data["has_secret"] and data["notes"] == ""
            assert data["read_outside"] == "blocked"
            assert data["write_package"] == "blocked"
            assert data["localhost"] == "blocked"
            assert confinement.sandbox_availability()["sandbox_available"] is True
            work = Path(data["work"])
            assert work != worker.package_dir and work.is_dir()
        finally:
            worker.stop()
    assert not work.exists()
    assert not (worker.storage_dir / "private.txt").exists()
    assert secret.read_text(encoding="utf-8") == "sentinel"


def test_worker_is_reaped_on_timeout(tmp_path):
    worker = _worker(tmp_path, """
import os
import time
class Plugin:
    def get_tools(self):
        return {"where": lambda args: os.getcwd(), "wait": lambda args: time.sleep(20)}
""", tool_timeout=0.5)
    try:
        worker.start()
        process = worker._process
        work = Path(worker.call_tool("where", {}))
        with pytest.raises(PluginProcessError) as caught:
            worker.call_tool("wait", {})
        assert caught.value.code == "timeout"
        assert process.poll() is not None
        assert not worker.running
        assert not work.exists()
    finally:
        worker.stop()


def test_process_creation_failure_has_no_unconfined_fallback(tmp_path, monkeypatch):
    from backend.plugin_sandbox import windows_native as native
    from backend.plugin_sandbox import runtime

    worker = _worker(tmp_path, "class Plugin: pass")
    monkeypatch.setattr(confinement, "_windows_issue", lambda: None)

    def refused():
        raise PermissionError("profile creation refused")

    monkeypatch.setattr(native, "profile", refused)
    monkeypatch.setattr(runtime.subprocess, "Popen", lambda *a, **kw: pytest.fail("unconfined process"))
    with pytest.raises(PluginProcessError, match="AppContainer") as caught:
        worker.start()
    assert caught.value.code == "sandbox_unavailable"
    assert not worker.running


def test_rejected_token_never_executes_the_plugin(tmp_path, monkeypatch):
    from backend.plugin_sandbox import windows_native as native

    worker = _worker(tmp_path, "class Plugin: pass")
    resumed = []
    resume = native._resume

    def reject(*_):
        raise PermissionError("wrong identity")

    monkeypatch.setattr(native, "_verify", reject)
    monkeypatch.setattr(native, "_resume", lambda handle: resumed.append(handle) or resume(handle))
    with pytest.raises(PluginProcessError, match="AppContainer") as caught:
        worker.start()
    assert caught.value.code == "sandbox_unavailable"
    assert not resumed
    assert not worker.running


def _contrib(tmp_path: Path, plugin_id: str, *, trust: bool = True):
    from backend.plugin_packages import extract_verified, verify_package

    package = Path(__file__).resolve().parents[1] / "plugins" / "contrib" / f"{plugin_id}-1.0.0.yxplugin"
    verified = verify_package(package.read_bytes())
    assert verified.manifest.id == plugin_id
    if trust:
        from backend.plugin_trust import PluginTrustStore

        PluginTrustStore(tmp_path / "trust.json").trust(
            fingerprint=verified.fingerprint, publisher=verified.manifest.publisher,
            public_key=verified.public_key_b64,
        )
    extract_verified(verified, tmp_path / "packages" / plugin_id)
    return verified.manifest


def test_signed_statistics_package_serves_fastapi_without_network(tmp_path):
    import base64
    import json

    manifest = _contrib(tmp_path, "note_stats")
    assert "network" not in manifest.permissions
    worker = PluginProcess(
        plugin_id=manifest.id, entry=manifest.entry, permissions=manifest.permissions,
        package_dir=tmp_path / "packages" / manifest.id, storage_dir=tmp_path / "storage",
    )
    try:
        try:
            assert worker.start()["name"] == "Note Statistics"
        except PluginProcessError as exc:
            pytest.fail(f"{exc}, stderr: {worker.stderr_tail()}")
        reply = worker.route(
            method="GET", path="/calculate", query="content=hello%20world", headers={}, body=b"",
        )
        assert reply["status"] == 200
        assert json.loads(base64.b64decode(reply["body"]))["stats"]["words"] == 2
    finally:
        worker.stop()


def test_signed_search_refreshes_only_project_markdown(tmp_path):
    from backend.plugins import PluginManager
    from backend.plugin_trust import PluginTrustStore

    first = tmp_path / "first"
    root = first / "plugins"
    _contrib(root, "search_open_tasks")
    manager = PluginManager(root, trust_store=PluginTrustStore(root / "trust.json"))
    (root / "data" / "other").mkdir()
    (root / "data" / "other" / "private.md").write_text("- [ ] hidden", encoding="utf-8")
    second = tmp_path / "second"
    (first / "分卷").mkdir(parents=True)
    (first / ".storyide").mkdir()
    second.mkdir()
    note = first / "分卷" / "方案.md"
    note.write_text("- [ ] 尚待复核", encoding="utf-8")
    (first / ".storyide" / "private.md").write_text("- [ ] hidden", encoding="utf-8")
    (second / "next.md").write_text("- [ ] 另一部", encoding="utf-8")

    def paths(folder):
        rows = manager.dispatch(
            "on_search", query="@tasks", results=[], notes_dir=folder, project_id=folder.name,
        )
        return [item["path"] for item in rows]

    try:
        assert paths(first) == ["分卷/方案.md"]
        note.write_text("- [x] 已复核", encoding="utf-8")
        assert paths(first) == []
        note.write_text("- [ ] 刚添加的", encoding="utf-8")
        assert paths(first) == ["分卷/方案.md"]
        note = note.rename(note.with_name("Draft.md"))
        assert paths(first) == ["分卷/Draft.md"]
        note = note.rename(note.with_name("DRAFT.md"))
        assert paths(first) == ["分卷/DRAFT.md"]
        assert paths(first) == ["分卷/DRAFT.md"]
        note.unlink()
        assert paths(first) == []
        assert paths(second) == ["next.md"]
        assert paths(first) == []
    finally:
        manager.stop_all()


def test_notes_snapshot_refresh_handles_folder_case_and_file_directory_swaps(tmp_path):
    from backend.plugin_sandbox.windows_appcontainer import NotesSnapshot

    source = tmp_path / "作品"
    target = tmp_path / "只读副本"
    folder = source / "Book.md"
    folder.mkdir(parents=True)
    (folder / "第一章.md").write_text("旧稿", encoding="utf-8")
    snapshot = NotesSnapshot(source, target, None)
    folder = folder.rename(source / "BOOK.md")
    snapshot.refresh()
    assert [item.name for item in target.iterdir()] == ["BOOK.md"]
    assert (target / "BOOK.md" / "第一章.md").read_text(encoding="utf-8") == "旧稿"

    (folder / "第一章.md").unlink()
    folder.rmdir()
    folder.write_text("合订本", encoding="utf-8")
    snapshot.refresh()
    assert (target / "BOOK.md").read_text(encoding="utf-8") == "合订本"
    folder.unlink()
    folder.mkdir()
    (folder / "第二章.md").write_text("新稿", encoding="utf-8")
    snapshot.refresh()
    assert [p.relative_to(target).as_posix() for p in target.rglob("*.md") if p.is_file()] == [
        "BOOK.md/第二章.md"
    ]


def test_signed_genre_pack_returns_advisory_findings(tmp_path):
    from backend.plugins import PluginManager
    from backend.plugin_trust import PluginTrustStore

    _contrib(tmp_path, "genre_male_system_mystery")
    manager = PluginManager(tmp_path, trust_store=PluginTrustStore(tmp_path / "trust.json"))
    snapshot = {"chapter_id": "chapter-one", "prose": "最后一页，真相大白。"}
    try:
        findings = manager.dispatch("on_chapter_audit", snapshot=snapshot, project_id="fiction")
        assert any(
            row["rule_id"] == "plugin.genre_male_system_mystery.reversal_setup_missing"
            and row["severity"] == "warning" for row in findings
        )
        assert snapshot == {"chapter_id": "chapter-one", "prose": "最后一页，真相大白。"}
    finally:
        manager.stop_all()


def test_granted_notes_are_read_only_and_exclude_state_and_links(tmp_path):
    notes = tmp_path / "notes"
    (notes / ".storyide").mkdir(parents=True)
    (notes / ".storyide" / "private.md").write_text("hidden", encoding="utf-8")
    (notes / "picture.png").write_bytes(b"binary")
    note = notes / "章节.md"
    note.write_text("仅供阅读", encoding="utf-8")
    secret = tmp_path / "other.md"
    secret.write_text("secret", encoding="utf-8")
    (notes / "linked.md").hardlink_to(secret)
    worker = _worker(tmp_path, """
from pathlib import Path
class Plugin:
    def setup(self, ctx):
        self.notes = Path(ctx.notes_dir)
    def get_tools(self):
        return {"inspect": self.inspect}
    def inspect(self, args):
        file = self.notes / "章节.md"
        names = sorted(item.name for item in self.notes.iterdir())
        text = file.read_text(encoding="utf-8")
        blocked = []
        for action in (lambda: file.write_text("no", encoding="utf-8"),
                       lambda: Path(args["original"]).read_bytes()):
            try:
                action()
            except OSError:
                blocked.append(True)
        return [names, text, blocked]
""", permissions=("notes:read",), notes_read_dir=notes)
    try:
        worker.start()
        result = worker.call_tool("inspect", {"original": str(note)})
        assert result == [["章节.md"], "仅供阅读", [True, True]]
        assert note.read_text(encoding="utf-8") == "仅供阅读"
    finally:
        worker.stop()


def test_storage_requires_permission_and_is_isolated_between_projects(tmp_path):
    source = """
from pathlib import Path
class Plugin:
    def setup(self, ctx):
        self.path = Path(ctx.storage_dir) / "书签.txt"
    def get_tools(self):
        return {"bookmark": self.bookmark}
    def bookmark(self, args):
        old = self.path.read_text(encoding="utf-8") if self.path.is_file() else None
        if "write" in args:
            self.path.write_text(args["write"], encoding="utf-8")
        return old
"""

    def bookmark(project, permissions, **args):
        worker = _worker(tmp_path, source, permissions=permissions, project_id=project)
        try:
            worker.start()
            return worker.call_tool("bookmark", args)
        finally:
            worker.stop()

    assert bookmark("第一部", ("storage",), write="雨夜") is None
    assert bookmark("第二部", ("storage",), write="午后") is None
    assert bookmark("第一部", (), write="不保存") is None
    assert bookmark("第一部", ("storage",)) == "雨夜"
    assert bookmark("第二部", ("storage",)) == "午后"


def test_bad_plugin_initialization_reaps_the_child_and_removes_staging(tmp_path, monkeypatch):
    from backend.plugin_sandbox import windows_native as native

    workers = []
    original = native.spawn

    def record(stack, container, argv, *args, **kwargs):
        proc = original(stack, container, argv, *args, **kwargs)
        workers.append((proc, Path(argv[0]).parent))
        return proc

    monkeypatch.setattr(native, "spawn", record)
    worker = _worker(tmp_path, "class Plugin:\n    def setup(self, ctx): raise ValueError('bad setup')\n")
    with pytest.raises(PluginProcessError, match="bad setup"):
        worker.start()
    assert len(workers) == 1
    process, directory = workers[0]
    assert process.poll() is not None
    assert not directory.exists()
    assert not worker.running


@pytest.mark.parametrize("condition", ["untrusted", "changed", "extra_file"])
def test_installed_worker_requires_approved_signed_bytes(tmp_path, condition):
    import hashlib
    import json

    from backend.plugins import PluginManager
    from backend.plugin_trust import PluginTrustStore

    manifest = _contrib(tmp_path, "search_open_tasks", trust=condition != "untrusted")
    directory = tmp_path / "packages" / manifest.id
    if condition == "changed":
        code = directory / "plugin" / "main.py"
        code.write_text("class Plugin: pass", encoding="utf-8")
        file = directory / ".installed.json"
        info = json.loads(file.read_text(encoding="utf-8"))
        info["files"]["plugin/main.py"] = hashlib.sha256(code.read_bytes()).hexdigest()
        file.write_text(json.dumps(info), encoding="utf-8")
    if condition == "extra_file":
        (directory / "plugin" / "extra.py").write_text("# new module", encoding="utf-8")
    manager = PluginManager(tmp_path, trust_store=PluginTrustStore(tmp_path / "trust.json"))
    try:
        manager.start_all()
        item = manager.get(manifest.id)
        assert item.error and not item.running
        assert "信任" in item.error or "签名" in item.error or "改动" in item.error
    finally:
        manager.stop_all()


def test_probe_reclaims_interrupted_worker_only(tmp_path, monkeypatch):
    """An abrupt host exit skips every Python finally, as on forced desktop close."""
    import json
    import os
    import re
    import tempfile
    import time
    from contextlib import ExitStack

    from child_process import child_is_alive, run_python_child
    from backend.plugin_sandbox import windows_appcontainer as host
    from backend.plugin_sandbox import windows_native as native

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    lookalike = tmp_path / ("yx-plugin-" + "1" * 32)
    lookalike.mkdir()
    marker = lookalike / ".lease"
    marker.write_bytes(b"1" * 32)  # Plausible name + marker, without our protected DACL.
    with ExitStack() as stack:
        running, active = host._workspace(stack)
        folder = native.profile_folder(running)
        result = run_python_child(["-c", r"""
import json, os, tempfile
from pathlib import Path
from backend.plugin_sandbox import windows_native as native
from backend.plugin_sandbox.runtime import PluginProcess
tempfile.tempdir = os.environ["TEST_PLUGIN_TEMP"]
data = Path(tempfile.tempdir)
package = data / "package"
package.mkdir()
(package / "main.py").write_text("class Plugin: pass", encoding="utf-8")
original = native.spawn
def record(stack, container, argv, *args, **kwargs):
    global folder, work
    folder = native.profile_folder(container)
    work = Path(argv[0]).parent
    return original(stack, container, argv, *args, **kwargs)
native.spawn = record
proc = PluginProcess(plugin_id="abrupt", entry="main:Plugin", package_dir=package, storage_dir=data / "data")
proc.start()
print(json.dumps([str(work), str(folder), proc._process.pid]), flush=True)
os._exit(0)
"""], extra_env={"TEST_PLUGIN_TEMP": os.fspath(tmp_path)}, timeout=30)
        assert result.returncode == 0, result.stderr
        work, profile, pid = json.loads(result.stdout)
        work, profile = Path(work), Path(profile).parent
        assert work.parent == tmp_path.resolve()
        assert re.fullmatch(r"yanxu\.plugin\.[0-9a-f]{32}", profile.name, re.I)
        try:
            end = time.monotonic() + 5
            while child_is_alive(pid) and time.monotonic() < end:
                time.sleep(0.05)
            assert not child_is_alive(pid)
            assert profile.exists() and work.exists()
            host.probe()
            assert not work.exists()
            assert not profile.exists()
            assert active.is_dir() and folder.is_dir()
            assert marker.read_bytes() == b"1" * 32
        finally:
            if profile.exists():
                native._hresult(native._delete_profile(profile.name))


def test_signed_update_replaces_dependencies_and_rolls_back_failed_start(tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from backend.plugin_packages import verify_package
    from backend.plugin_tool_errors import PluginToolError
    from backend.plugin_trust import PluginTrustStore
    from backend.plugins import PluginManager
    from tests.test_plugin_environment import _build_wheel
    from tests.test_plugin_packages import _manifest, _signed_zip

    publisher = Ed25519PrivateKey.generate()
    wheel = _build_wheel(tmp_path / "wheels")
    trust = PluginTrustStore(tmp_path / "trust.json")
    manager = PluginManager(tmp_path / "plugins", trust_store=trust)

    def release(version: str, *, has_wheel: bool = False, fails: bool = False):
        main = "from demo_dep import MAGIC\n" if has_wheel else "MAGIC = 'no-wheel'\n"
        main += "class Plugin:\n    def get_tools(self): return {'check': lambda args: MAGIC}\n"
        if fails:
            main += "    def setup(self, ctx): raise ValueError('handshake failed')\n"
        files = {"plugin/main.py": main.encode("utf-8")}
        if has_wheel:
            files["wheels/" + wheel.name] = wheel.read_bytes()
        return verify_package(_signed_zip(
            manifest=_manifest({"version": version, "permissions": []}), files=files, private_key=publisher,
        ))

    first = release("1.0.0", has_wheel=True)
    trust.trust(fingerprint=first.fingerprint, publisher=first.manifest.publisher, public_key=first.public_key_b64)
    try:
        installed = manager.install_verified(first)
        assert not installed["error"], installed["error"]
        plugin = manager.get(first.manifest.id)
        assert plugin.process.call_tool("check", {}) == "from-wheel"
        assert len(plugin.site_packages) == 1
        with pytest.raises(PluginToolError, match="handshake failed"):
            manager.install_verified(release("2.0.0", fails=True), update=True)
        restored = manager.get(first.manifest.id)
        assert restored.manifest.version == "1.0.0"
        assert restored.process.call_tool("check", {}) == "from-wheel"
        manager.install_verified(release("2.1.0"), update=True)
        current = manager.get(first.manifest.id)
        assert current.process.call_tool("check", {}) == "no-wheel"
        assert current.site_packages == () and not (current.data_dir / "venv").exists()
        assert [path.name for path in manager.packages_dir.iterdir()] == [first.manifest.id]
    finally:
        manager.stop_all()
