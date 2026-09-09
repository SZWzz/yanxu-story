from pathlib import Path

from backend.project_context import ProjectContext, ProjectContextRegistry
from backend.story_state import StoryStateStore


def test_project_context_is_the_current_backend_boundary(tmp_path):
    registry = ProjectContextRegistry(default_project_id="default")

    default = registry.get(tmp_path, "default")
    alpha = registry.get(tmp_path, "alpha")
    again = registry.get(tmp_path, "alpha")

    assert isinstance(default, ProjectContext)
    assert alpha is again
    assert default.vault_root == Path(tmp_path).resolve()
    assert default.notes_root == Path(tmp_path).resolve()
    assert alpha.notes_root == Path(tmp_path).resolve() / ".storyide" / "projects" / "alpha" / "notes"
    assert alpha.story_store is again.story_store
    assert alpha.story_store.project_id == "alpha"


def test_story_state_exposes_schema_migration_and_safe_backup(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_entity(kind="character", name="顾宁")

    info = store.schema_info()
    assert info["schema_name"] == "storyide-story-state"
    assert info["schema_version"] == 1
    assert info["project_id"] == "alpha"

    report = store.dry_run_migration()
    assert report["status"] == "up_to_date"
    assert report["current_version"] == report["target_version"] == 1
    assert report["project_id"] == "alpha"

    backup = store.backup_to(tmp_path / "backups" / "story.sqlite3")
    assert backup["schema_version"] == 1
    assert Path(backup["path"]).exists()
    assert Path(backup["path"]).read_bytes()
