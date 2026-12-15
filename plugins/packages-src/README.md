# Archived plugin sources

The first-party plugins now live in two independent open-source repositories:

    <REPO>-plugs/note_stats
    <REPO>-plugs/search_open_tasks

Each directory is its own Git repository with its own manifest, tests, signing tool,
CI and release workflow. This directory is kept only as a vendored snapshot for the
application's existing local packages; do not edit it here.

The signed `.yxplugin` files in `plugins/contrib/` are local builds. Future releases
are produced by the standalone repositories and published with an official publisher
key.
