# Archived plugin sources

The first-party plugins live in independent open-source repositories (outside this
repository):

- `note_stats` — https://github.com/SZWzz/yanxu-story-plugin-note-stats
- `search_open_tasks` — https://github.com/SZWzz/yanxu-story-plugin-search-open-tasks
- `commandcode_quota` — https://github.com/SZWzz/yanxu-story-plugin-commandcode
- `genre_male_system_mystery` — https://github.com/SZWzz/yanxu-story-plugin-male-system-mystery
- `genre_short_commercial` — https://github.com/SZWzz/yanxu-story-plugin-short-commercial

Each directory here is a read-only vendored snapshot of a standalone Git repository
with its own manifest, tests, signing tool, CI and release workflow. Do not edit it here;
send changes to the plugin's own repository.

The signed `.yxplugin` files in `plugins/contrib/` are local builds. Future releases
are produced by the standalone repositories and published with an official publisher
key; the plugin index lives at https://github.com/SZWzz/yanxu-story-plugins.
