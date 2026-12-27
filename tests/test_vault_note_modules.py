"""Behaviour lock for the modules split out of ``backend/utils.py``.

Plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md
The split is a pure move (D3 proves the bodies are byte-identical), so what is
worth testing is the part a move can still break: module-level state (the shared
per-file caches), the ``note_index`` lazy-import seam, and the public behaviour
of the `vault_*` / `note_templates` / `pagination` surface. Uses a throwaway
vault under ``tmp_path`` — never the real one.
"""

from __future__ import annotations

from pathlib import Path

from backend import note_templates, pagination, utils, vault_folders, vault_notes, vault_paths, vault_scan


def _vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    (root / "_templates").mkdir(parents=True)
    (root / "_templates" / "novel.md").write_text(
        "# {{title}}\n\n{{date}} in {{folder}}\n", encoding="utf-8"
    )
    return root


def test_note_round_trip_and_shared_per_file_caches(tmp_path):
    root = _vault(tmp_path)
    assert vault_notes.save_note(str(root), "a.md", "# A\n\nbody keyword\n") is True
    assert "# A" in vault_notes.get_note_content(str(root), "a.md")
    # The caches are module-level singletons; the facade and the owner must be
    # the very same dicts, otherwise a write could invalidate a stale copy.
    assert utils._tag_cache is vault_scan._tag_cache
    assert utils._links_cache is vault_scan._links_cache
    assert utils._SCAN_WALK_CACHE is vault_scan._SCAN_WALK_CACHE

    # Warm the per-file cache, then write through ``save_note`` and prove the
    # write path refreshes the cache owned by the *scan* module.
    file_path = root / "a.md"
    vault_scan.get_tags_and_links_cached(file_path, "a.md", str(root))
    assert str(file_path) in vault_scan._tag_cache
    assert vault_notes.save_note(
        str(root), "a.md", "---\ntags: [alpha]\n---\n\n# A\n\nbody keyword\n"
    ) is True
    assert vault_scan._tag_cache[str(file_path)][1] == ["alpha"]

    # ... and that a write drops the TTL scan cache populated by the scan.
    vault_scan.scan_notes_fast_walk(str(root))
    assert vault_scan._SCAN_WALK_CACHE, "a scan should populate the TTL cache"
    assert vault_notes.save_note(str(root), "c.md", "# C\n") is True
    assert vault_scan._SCAN_WALK_CACHE == {}, "a write must invalidate the TTL scan cache"


def test_tag_extraction_and_index_backed_queries(tmp_path):
    root = _vault(tmp_path)
    vault_notes.save_note(str(root), "a.md", "---\ntags: [alpha, beta]\n---\n\nbody\n")

    assert vault_scan.parse_tags("---\ntags: [Alpha, beta]\n---\n") == ["alpha", "beta"]
    assert vault_scan.parse_tags("---\ntags:\n  - Alpha\n  - beta\n---\n\nbody\n") == ["alpha", "beta"]
    assert vault_scan.parse_tags("no frontmatter here\n") == []

    tags = vault_scan.get_all_tags(str(root))
    assert tags.get("alpha") == 1 and tags.get("beta") == 1
    by_tag = vault_scan.get_notes_by_tag(str(root), "ALPHA")
    assert [note["path"] for note in by_tag] == ["a.md"]
    assert by_tag[0]["tags"] == ["alpha", "beta"]


def test_search_and_backlinks_use_the_index(tmp_path):
    root = _vault(tmp_path)
    vault_notes.save_note(str(root), "a.md", '# A\n\nthe "keyword" & <tag> lives here\n')
    vault_notes.save_note(str(root), "b.md", "see [[a]] for details\n")

    hits = vault_notes.search_notes(str(root), "keyword")
    assert [hit["path"] for hit in hits] == ["a.md"]
    match = hits[0]["matches"][0]
    context = match["context"]
    assert '<mark class="search-highlight">keyword</mark>' in context
    assert match["line_number"] == 3
    assert "plain_snippet" in match
    assert "<mark" not in match["plain_snippet"]
    assert '"keyword" & <tag>' in match["plain_snippet"]
    assert match["highlights"]
    start, end = match["highlights"][0]
    assert match["plain_snippet"][start:end].lower() == "keyword"

    backlinks = vault_notes.get_backlinks(str(root), "a.md")
    assert [link["path"] for link in backlinks] == ["b.md"]
    assert backlinks[0]["name"] == "b"
    assert backlinks[0]["references"]


def test_templates_lists_and_renders(tmp_path):
    root = _vault(tmp_path)
    templates = note_templates.get_templates(str(root))
    assert [template["name"] for template in templates] == ["novel"]
    assert templates[0]["path"] == "_templates/novel.md"

    content = note_templates.get_template_content(str(root), "novel")
    assert content is not None
    rendered = note_templates.apply_template_placeholders(content, "shelf/mine.md")
    assert rendered.startswith("# mine")
    assert " in shelf" in rendered
    assert "{{" not in rendered

    # A typo in a strftime format stays visible instead of being swallowed.
    kept = note_templates.apply_template_placeholders("{{date:%Q}}", "x.md")
    assert kept == "{{date:%Q}}"
    assert note_templates.apply_template_placeholders("{{date:%Y}}", "x.md").isdigit()
    assert note_templates.apply_template_placeholders("{{date:%%Q}}", "x.md") == "%Q"


def test_paths_naming_and_media_types(tmp_path):
    root = _vault(tmp_path)
    assert vault_paths.get_media_type("a.PNG") == "image"
    assert vault_paths.get_media_type("a.md") is None
    assert vault_paths.sanitize_filename('a:b?.md') == "a_b.md"
    assert vault_paths.sanitize_filename("") == ""

    inside = root / "a.md"
    assert vault_paths.validate_path_security(str(root), inside) is True
    assert vault_paths.validate_path_security(str(root), root / ".." / "x.md") is False
    assert vault_paths.resolve_vault_folder(str(root), "") == root
    assert vault_paths.resolve_vault_folder(str(root), "..") is None
    assert vault_paths.resolve_vault_folder(str(root), ".git") is None

    assert vault_paths.get_attachment_dir(str(root), "shelf/a.md") == root / "shelf" / "_attachments"
    assert vault_paths.get_attachment_dir(str(root), "") == root / "_attachments"

    (root / "shelf").mkdir()
    (root / "shelf" / "note.md").write_text("x", encoding="utf-8")
    (root / "shelf" / ".hidden.md").write_text("x", encoding="utf-8")
    collected, total_bytes = vault_paths.collect_folder_files(str(root), root / "shelf")
    assert [rel for _, rel in collected] == ["note.md"]
    assert total_bytes == 1


def test_scan_sees_notes_and_reports_folders(tmp_path):
    root = _vault(tmp_path)
    (root / "chapters").mkdir()
    vault_notes.save_note(str(root), "chapters/one.md", "# One\n")
    notes, folders = vault_scan.scan_notes_fast_walk(str(root))
    assert {note["path"] for note in notes} >= {"chapters/one.md"}
    assert "chapters" in folders
    assert notes[0]["tags"] == [] or isinstance(notes[0]["tags"], list)


def test_scan_excludes_root_system_plugins_dir_but_keeps_nested_plugins_folder(tmp_path):
    root = _vault(tmp_path)
    (root / "plugins" / "demo").mkdir(parents=True)
    (root / "plugins" / "demo" / "README.md").write_text("# Plugin\n", encoding="utf-8")
    (root / "chapters" / "plugins").mkdir(parents=True)
    vault_notes.save_note(str(root), "chapters/plugins/note.md", "# Nested\n")

    notes, folders = vault_scan.scan_notes_fast_walk(str(root), use_cache=False)
    paths = {note["path"] for note in notes}
    assert "plugins/demo/README.md" not in paths
    assert "plugins" not in folders
    assert "chapters/plugins/note.md" in paths
    assert "chapters/plugins" in folders


def test_pagination_clamps_offset(tmp_path):
    page = pagination.paginate(list(range(10)), limit=3, offset=99)
    assert page.items == []
    assert page.offset == 10
    assert page.has_more is False
    assert page.to_dict() == {"limit": 3, "offset": 10, "total": 10, "has_more": False}

    everything = pagination.paginate(["b", "a"])
    assert everything.items == ["b", "a"]
    assert everything.limit is None and everything.has_more is False


def test_folders_moves_and_deletes(tmp_path):
    root = _vault(tmp_path)
    assert vault_folders.create_folder(str(root), "sub") is True
    assert (root / "sub").is_dir()

    vault_notes.save_note(str(root), "b.md", "# B\n")
    assert vault_notes.move_note(str(root), "b.md", "sub/b.md") == (True, "")
    assert (root / "sub" / "b.md").is_file()

    assert vault_folders.rename_folder(str(root), "sub", "sub2") == (True, "")
    assert (root / "sub2" / "b.md").is_file()

    assert vault_notes.delete_note(str(root), "sub2/b.md") is True
    assert not (root / "sub2" / "b.md").exists()
    assert vault_folders.delete_folder(str(root), "sub2") is True
    assert not (root / "sub2").exists()
