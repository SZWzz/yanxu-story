"""Real-query scan reuse and filesystem eligibility regressions."""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from path_links import directory_link
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import story_rag as rag
from backend import story_rag_index_service as service
from backend.story_rag_index_repository import RagIndexRepository
from backend.story_state import StoryStateStore


def project(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    (root / "a.md").write_text("灯塔潮汐灯火。", encoding="utf-8")
    (root / "b.md").write_text("灯塔另一个方向。", encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id="scan")
    rag.ensure_rag_index(root, store, full=True)
    return root, store


def test_one_query_scans_the_tree_once(tmp_path, monkeypatch):
    root, store = project(tmp_path)
    calls = []
    original = os.scandir
    def counted(path):
        if Path(path) == root:
            calls.append(path)
        return original(path)
    monkeypatch.setattr(os, "scandir", counted)
    hits, trace, index = rag._dense_search(root, store, "灯塔", limit=2)
    assert hits and trace["status"] == "succeeded"
    assert index["updated_chunks"] == 0
    assert len(calls) == 1, "one query must not rescan the same directory"


def test_warm_reconcile_reuses_scanned_file_metadata(tmp_path, monkeypatch):
    root, store = project(tmp_path)
    calls = []
    original = Path.stat
    reconciling = [False]
    original_reconcile = service.RagIndexService._reconcile
    def reconcile(*args, **kwargs):
        reconciling[0] = True
        try:
            return original_reconcile(*args, **kwargs)
        finally:
            reconciling[0] = False
    def counted(path, *args, **kwargs):
        if reconciling[0] and path.parent == root and path.suffix == ".md":
            calls.append(path.name)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "stat", counted)
    monkeypatch.setattr(service.RagIndexService, "_reconcile", reconcile)
    _, trace, index = rag._dense_search(root, store, "灯塔", limit=2)
    assert trace["status"] == "succeeded" and index["updated_chunks"] == 0
    assert calls == [], "DirEntry metadata must not be re-statted through Path"


def test_every_query_sees_external_rename_delete_and_edit(tmp_path):
    root, store = project(tmp_path)
    (root / "a.md").rename(root / "renamed.md")
    (root / "b.md").unlink()
    (root / "renamed.md").write_text("信标清晰照亮海湾。", encoding="utf-8")
    hits, trace, index = rag._dense_search(root, store, "信标", limit=3)
    assert trace["status"] == "succeeded"
    assert [hit["path"] for hit in hits] == ["renamed.md"]
    assert "信标" in hits[0]["snippet"]
    assert index["total_documents"] == 1 and index["updated_chunks"] == 1


def test_authorization_does_not_shrink_full_metadata_manifest(tmp_path):
    root, store = project(tmp_path)
    hidden = root / "secret"
    hidden.mkdir()
    (hidden / "c.md").write_text("灯塔最高分的秘密。", encoding="utf-8")
    rag.ensure_rag_index(root, store, full=True)
    hits, _, index = rag._dense_search(root, store, "灯塔", limit=3, exclude_paths=[hidden])
    assert all(not hit["path"].startswith("secret/") for hit in hits)
    assert index["total_documents"] == 3
    (hidden / "c.md").unlink()
    _, _, next_index = rag._dense_search(root, store, "灯塔", limit=3, exclude_paths=[hidden])
    assert next_index["total_documents"] == 2
    with RagIndexRepository(store).store._connect() as connection:
        assert connection.execute("SELECT count(*) FROM story_rag_index_documents WHERE path = 'secret/c.md'").fetchone()[0] == 0


def test_absolute_exclusion_path_through_symlink_is_canonicalized(tmp_path):
    root, store = project(tmp_path)
    hidden = root / "private"
    hidden.mkdir()
    (hidden / "c.md").write_text("灯塔潮汐灯火。", encoding="utf-8")
    rag.ensure_rag_index(root, store, full=True)

    alias = tmp_path / "notes-alias"
    directory_link(alias, root)
    hits, trace, _index = rag._dense_search(
        root, store, "灯塔潮汐灯火", limit=5, exclude_paths=[alias / "private"]
    )

    assert trace["status"] == "succeeded"
    assert all(not hit["path"].startswith("private/") for hit in hits)


def test_plain_scan_does_not_resolve_every_file(tmp_path, monkeypatch):
    root, _store = project(tmp_path)
    resolved = []
    original = Path.resolve
    def counted(path, *args, **kwargs):
        if path.parent == root and path.suffix == ".md":
            resolved.append(path.name)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "resolve", counted)
    assert service.walk_notes(root) == ["a.md", "b.md"]
    assert resolved == [], "ordinary entries inherit verified directory membership"


def test_scan_retains_previous_path_order_for_inline_refresh(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    for relative in ("Z.md", "a.md", "a-/x.md", "a/b.md", "a..md"):
        path = root / relative
        path.parent.mkdir(exist_ok=True)
        path.write_text("note", encoding="utf-8")
    expected = [path.relative_to(root).as_posix() for path in sorted(root.rglob("*.md"))]
    assert service.walk_notes(root) == expected


def test_scan_retains_unicode_path_order(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    for name in ("İ.md", "iz.md", "Σa.md", "ςb.md"):
        (root / name).write_text("note", encoding="utf-8")
    expected = [path.relative_to(root).as_posix() for path in sorted(root.rglob("*.md"))]
    assert service.walk_notes(root) == expected


def test_snapshot_for_another_root_is_refused(tmp_path):
    assert hasattr(service, "scan_notes"), "reconcile needs a root-bound metadata scan"
    root, store = project(tmp_path)
    snapshot = service.scan_notes(root)
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="root"):
        rag.ensure_rag_index(other, store, snapshot=snapshot)


def test_hidden_files_and_external_junctions_are_not_sources(tmp_path):
    root, _store = project(tmp_path)
    hidden = root / ".hidden"
    hidden.mkdir()
    (hidden / "secret.md").write_text("secret", encoding="utf-8")
    (root / ".private.md").write_text("private", encoding="utf-8")
    outside = tmp_path / "external"
    outside.mkdir()
    (outside / "leak.md").write_text("leak", encoding="utf-8")
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(outside), str(root / "escape"))
    else:
        (root / "escape").symlink_to(outside, target_is_directory=True)
    assert service.walk_notes(root) == ["a.md", "b.md"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction semantics")
def test_internal_junction_keeps_existing_path_eligibility(tmp_path):
    import _winapi
    root, _store = project(tmp_path)
    child = root / "child"
    child.mkdir()
    (child / "c.md").write_text("灯塔", encoding="utf-8")
    _winapi.CreateJunction(str(child), str(root / "alias"))
    assert service.walk_notes(root) == ["a.md", "alias/c.md", "b.md", "child/c.md"]


def test_unreadable_subtree_keeps_readable_hits_and_does_not_delete_unobserved_rows(tmp_path, monkeypatch):
    root, store = project(tmp_path)
    child = root / "locked"
    child.mkdir()
    (child / "c.md").write_text("灯塔不可读子树。", encoding="utf-8")
    rag.ensure_rag_index(root, store, full=True)
    original = os.scandir
    def unreadable(path):
        if Path(path) == child:
            raise PermissionError("denied")
        return original(path)
    monkeypatch.setattr(os, "scandir", unreadable)
    hits, trace, index = rag._dense_search(root, store, "灯塔", limit=3)
    assert trace["status"] == "succeeded", trace
    assert {hit["path"] for hit in hits} == {"a.md", "b.md"}
    assert index["phase"] == "dirty" and index["total_documents"] == 3
    assert index["errors"] == [{"path": "locked", "reason": "scan_failed"}]
    with RagIndexRepository(store).store._connect() as connection:
        assert connection.execute("SELECT count(*) FROM story_rag_index_documents WHERE path = 'locked/c.md'").fetchone()[0] == 1


@pytest.mark.parametrize("name", ["loop.txt", "loop.md"])
def test_unresolvable_reparse_entry_does_not_poison_other_notes(tmp_path, monkeypatch, name):
    root, store = project(tmp_path)
    (root / name).write_text("unresolvable link", encoding="utf-8")
    original_scan = os.scandir
    original_resolve = Path.resolve
    class ReparseEntry:
        def __init__(self, entry):
            self.name, self.path = entry.name, entry.path
        def stat(self, **kwargs):
            return SimpleNamespace(st_mode=0o120777, st_file_attributes=0x400)
    @contextmanager
    def entries(path):
        with original_scan(path) as iterator:
            yield (ReparseEntry(entry) if entry.name == name else entry for entry in iterator)
    def unresolved(path, *args, **kwargs):
        if path == root / name:
            raise RuntimeError("Symlink loop")
        return original_resolve(path, *args, **kwargs)
    monkeypatch.setattr(os, "scandir", entries)
    monkeypatch.setattr(Path, "resolve", unresolved)
    hits, trace, _index = rag._dense_search(root, store, "灯塔", limit=3)
    assert trace["status"] == "succeeded"
    assert {hit["path"] for hit in hits} == {"a.md", "b.md"}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction replacement")
def test_changed_source_rechecks_junction_boundary_after_snapshot(tmp_path):
    import _winapi
    root, store = project(tmp_path)
    child = root / "child"
    child.mkdir()
    (child / "c.md").write_text("灯塔原本安全。", encoding="utf-8")
    snapshot = service.scan_notes(root)
    child.rename(root / "moved")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "c.md").write_text("EXTERNAL_SECRET", encoding="utf-8")
    _winapi.CreateJunction(str(outside), str(child))
    index = rag.ensure_rag_index(root, store, snapshot=snapshot)
    assert index["updated_chunks"] == 0 and index["phase"] == "dirty"
    assert index["errors"] == [{"path": "child/c.md", "reason": "path_rejected"}]
    with RagIndexRepository(store).store._connect() as connection:
        assert connection.execute("SELECT count(*) FROM story_rag_index_vectors WHERE path = 'child/c.md'").fetchone()[0] == 0


def test_source_that_becomes_a_cyclic_link_after_snapshot_is_an_explicit_error(tmp_path, monkeypatch):
    root, store = project(tmp_path)
    source = root / "new.md"
    source.write_text("灯塔新来源。", encoding="utf-8")
    snapshot = service.scan_notes(root)
    original = Path.resolve
    def cyclic(path, *args, **kwargs):
        if path == source:
            raise RuntimeError("Symlink loop")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "resolve", cyclic)
    index = rag.ensure_rag_index(root, store, snapshot=snapshot)
    assert index["phase"] == "dirty" and index["updated_chunks"] == 0
    assert index["errors"] == [{"path": "new.md", "reason": "read_failed"}]


def test_unreadable_directory_metadata_is_not_evidence_of_subtree_deletion(tmp_path, monkeypatch):
    root, store = project(tmp_path)
    child = root / "locked"
    child.mkdir()
    (child / "c.md").write_text("灯塔子树。", encoding="utf-8")
    rag.ensure_rag_index(root, store, full=True)
    original = os.scandir
    class UnreadableEntry:
        def __init__(self, entry):
            self.name, self.path = entry.name, entry.path
        def stat(self, **kwargs):
            raise PermissionError("directory metadata unavailable")
    @contextmanager
    def entries(path):
        with original(path) as iterator:
            yield (UnreadableEntry(entry) if Path(entry.path) == child else entry for entry in iterator)
    monkeypatch.setattr(os, "scandir", entries)
    hits, trace, index = rag._dense_search(root, store, "灯塔", limit=3)
    assert trace["status"] == "succeeded"
    assert {hit["path"] for hit in hits} == {"a.md", "b.md"}
    assert index["errors"] == [{"path": "locked", "reason": "scan_failed"}]
    assert index["total_documents"] == 3
    with RagIndexRepository(store).store._connect() as connection:
        assert connection.execute("SELECT count(*) FROM story_rag_index_documents WHERE path = 'locked/c.md'").fetchone()[0] == 1
