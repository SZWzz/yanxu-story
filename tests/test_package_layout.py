"""The package names make the current engine/legacy boundary explicit."""


def test_storyos_is_the_current_engine_package():
    import storyos
    from storyos.storage.db import open_project

    assert storyos.__version__ == "0.1.1"
    assert callable(open_project)


def test_storyos_legacy_is_the_lite_compatibility_package():
    import storyos_legacy

    assert "Lite" in (storyos_legacy.__doc__ or "")
