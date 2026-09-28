from scripts.k01_context_baseline import _path_is_within


def test_baseline_temp_root_accepts_database_path_through_symlink_alias(tmp_path):
    target = tmp_path / "private-temp"
    target.mkdir()
    alias = tmp_path / "temp-alias"
    alias.symlink_to(target, target_is_directory=True)
    database = target / "main" / "story.sqlite3"

    assert _path_is_within(database, alias)
