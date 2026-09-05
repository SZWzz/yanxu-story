"""PyInstaller entry point preserving the StoryOS package context."""

from storyos_v1.__main__ import main


if __name__ == "__main__":
    raise SystemExit(main())
