"""A live reading link follows the author's document and expires on trash."""

import os
from pathlib import Path

import pytest

from backend import share
from backend.story_state import StoryStateError
from tests.test_document_workspace import _service_for, write


def _shared(service, root, path):
    write(root, path, "# 渡口\n")
    service.register_existing()
    token = share.create_share_token(str(root), path)
    assert token
    return token


@pytest.mark.parametrize("folder", [False, True])
def test_a_reused_name_does_not_inherit_the_trashed_document_link(tmp_path, folder):
    service, root = _service_for(tmp_path)
    token = _shared(service, root, "稿/渡口.md")
    other = _shared(service, root, "稿外/渡口.md")
    service.trash("稿" if folder else "稿/渡口.md", operation_id="discard", confirm_children=True)
    write(root, "稿/渡口.md", "另一篇新稿")
    assert share.get_note_by_token(str(root), token) is None
    assert share.get_note_by_token(str(root), other)["path"] == "稿外/渡口.md"


@pytest.mark.parametrize("folder", [False, True])
def test_moving_a_shared_document_follows_the_same_document_only(tmp_path, folder):
    service, root = _service_for(tmp_path)
    token = _shared(service, root, "稿/渡口.md")
    if folder:
        service.move_folder("稿", "归档", operation_id="move-folder")
    else:
        service.move("稿/渡口.md", "归档/渡口.md", operation_id="move-note")
    write(root, "稿/渡口.md", "另一篇新稿")
    assert share.get_note_by_token(str(root), token)["path"] == "归档/渡口.md"
    assert not share.get_share_info(str(root), "稿/渡口.md")["shared"]


def test_creating_a_new_note_drops_a_dangling_link_from_an_older_version(tmp_path):
    service, root = _service_for(tmp_path)
    token = _shared(service, root, "渡口.md")
    (root / "渡口.md").unlink()
    service.save_path(
        "渡口.md", "另一篇", expected_fingerprint=None, if_absent=True, operation_id="new-note"
    )
    assert share.get_note_by_token(str(root), token) is None


def test_a_move_rollback_keeps_the_link_on_the_original_document(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path)
    token = _shared(service, root, "渡口.md")

    def fail(*_args):
        raise RuntimeError("relocation failed")

    monkeypatch.setattr(service.documents, "relocate", fail)
    with pytest.raises(RuntimeError, match="relocation failed"):
        service.move("渡口.md", "旧稿.md", operation_id="rename")
    assert share.get_note_by_token(str(root), token)["path"] == "渡口.md"
    assert (root / "渡口.md").is_file()


def test_a_failed_share_update_cannot_leave_a_vacated_path_shared(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path)
    token = _shared(service, root, "渡口.md")
    monkeypatch.setattr(share, "save_tokens", lambda *_args: False)
    with pytest.raises(StoryStateError, match="分享"):
        service.trash("渡口.md", operation_id="discard")
    assert (root / "渡口.md").is_file()
    assert share.get_note_by_token(str(root), token)["path"] == "渡口.md"


def test_a_corrupt_share_file_is_not_silently_replaced_with_a_new_one(tmp_path):
    service, root = _service_for(tmp_path)
    _shared(service, root, "渡口.md")
    path = share.get_tokens_file_path(str(root))
    path.write_text('{"broken"', encoding="utf-8")
    with pytest.raises(OSError):
        share.create_share_token(str(root), "渡口.md")
    assert path.read_text(encoding="utf-8") == '{"broken"'


def test_interrupted_revoke_keeps_the_previous_readable_index(tmp_path, monkeypatch):
    service, root = _service_for(tmp_path)
    token = _shared(service, root, "渡口.md")
    index = share.get_tokens_file_path(str(root))
    original = os.replace

    def interrupt(src, dst):
        if Path(dst) == index:
            raise OSError("cannot replace")
        return original(src, dst)

    monkeypatch.setattr(os, "replace", interrupt)
    assert not share.revoke_share_token(str(root), "渡口.md")
    assert share.get_note_by_token(str(root), token)["path"] == "渡口.md"
