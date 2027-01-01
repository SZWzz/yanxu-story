from path_links import directory_link
from scripts.k01_context_baseline import _path_is_within


def test_baseline_temp_root_accepts_database_path_through_symlink_alias(tmp_path):
    target = tmp_path / "private-temp"
    target.mkdir()
    alias = tmp_path / "temp-alias"
    directory_link(alias, target)
    database = target / "main" / "story.sqlite3"

    assert _path_is_within(database, alias)
