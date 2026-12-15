> Source of truth for these two plugins:
> `<REPO>-plugs/note_stats`
> and `<REPO>-plugs/search_open_tasks`
> (two independent open-source repositories). The `.yxplugin` files here are local
> builds for this working copy.

# 🧩 Contributed Plugins

Files in this folder are **not loaded**. The app only runs signed `.yxplugin` packages
installed from **Settings → Plugins**; a raw `.py` file is ignored.

`note_stats_legacy.py` and `search_open_tasks.py` are kept as references for the old
in-process API. The signed packages below are the supported format (publisher fingerprint
`sha256:f27065abe3e6d777d6f3e241609698540b94d496155b8b6f0d763037b6f4c89b`); install them
from Settings → Plugins:

- `note_stats-1.0.0.yxplugin` — note metrics endpoint;
- `search_open_tasks-1.0.0.yxplugin` — `@task` / `@tasks` search hook.

## Installing a contributed plugin

Ask the contributor for a signed `.yxplugin` package, then:

1. Settings → Plugins → 安装插件;
2. review the publisher, public-key fingerprint and requested permissions;
3. choose “信任并安装”.

To publish your own build from this repository:

```bash
python scripts/sign_plugin.py keygen --out publisher-key.json
python scripts/sign_plugin.py pack ./my-plugin-src --key publisher-key.json \
  --out my_plugin-1.0.0.yxplugin
```

The private key stays on your machine; never commit it or put it in a project vault.

## Removing one

Settings → Plugins → 卸载 removes the package and its private storage. Disabling keeps it
installed but stops its hooks and HTTP routes immediately.

## Contributing one

Read [docs/PLUGINS.md](../../docs/PLUGINS.md) for the package layout, manifest, signing
and permission rules. In short:

- one self-contained package; no new dependencies unless shipped as wheels in the package;
- declare only the permissions you need;
- the docstring/README should say what it does, how it is triggered, and any caveats;
- the package must be signed; unsigned files are not loaded.
