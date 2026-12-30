> Source of truth for the first-party plugins: their independent open-source
> repositories (outside this repository). The `.yxplugin` files here are official
> signed releases (or local snapshots) for this working copy.

# 🧩 Contributed Plugins

Files in this folder are **not loaded automatically**. The app only runs signed `.yxplugin` packages
installed from **Settings → Plugins**; a raw `.py` file is ignored.

`note_stats_legacy.py` and `search_open_tasks.py` are kept as references for the old
in-process API. The signed packages below are the supported format; install them
from Settings → Plugins:

- `note_stats-1.0.0.yxplugin` — note metrics endpoint (publisher fingerprint `sha256:f27065abe3e6d777d6f3e241609698540b94d496155b8b6f0d763037b6f4c89b`);
- `search_open_tasks-1.0.0.yxplugin` — `@task` / `@tasks` search hook (same publisher);
- `genre_male_system_mystery-1.0.0.yxplugin` — 官方示例题材包 #1（schema 3，`story:read` + `log`，审计钩子）；
- `genre_short_commercial-1.0.0.yxplugin` — 官方示例题材包 #2（schema 3，`declarative`，零权限，全平台）。

两个题材包的发布者是官方第一方密钥（公钥指纹
`sha256:ad6eff768d4876936325a232ef79d6eaf43c805aea0172390e5eaab1c92a4562`）。
对应的 GitHub Release 与 `SHA256SUMS`：
[genre_male_system_mystery](https://github.com/SZWzz/yanxu-story-plugin-male-system-mystery/releases)（本地旁挂 `genre_male_system_mystery-1.0.0.SHA256SUMS`）与
[genre_short_commercial](https://github.com/SZWzz/yanxu-story-plugin-short-commercial/releases)（`genre_short_commercial-1.0.0.SHA256SUMS`）。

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
