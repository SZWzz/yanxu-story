# Yanxu Story desktop shell (Electron)

The desktop app is a shell around the existing workspace: it picks one global
workspace root, starts the frozen Python sidecar (`backend.main:app`), waits for
`/health`, and then loads the already-built `frontend/dist` from that loopback
origin. There is **no second frontend and no second backend** here.

- Plan and acceptance notes: [`docs/superpowers/plans/2026-10-24-electron-desktop-workspace-plan.md`](../docs/superpowers/plans/2026-10-24-electron-desktop-workspace-plan.md)
- Progress, artifacts and blockers: [`docs/implementation/electron-desktop-progress.md`](../docs/implementation/electron-desktop-progress.md)
- Runtime resource / licence list: [`docs/implementation/electron-desktop-resources.md`](../docs/implementation/electron-desktop-resources.md)

## Layout

```
desktop/
  src/            main process, preload bridge, pure modules (settings, workspace, ports, sidecar, ipc)
  ui/             boot window (first-run / starting / error), local files only
  sidecar/        frozen sidecar entry point + PyInstaller spec
  scripts/        build-sidecar.py, smoke-sidecar.py, smoke-packaged-app.js, write-artifact-manifest.py
  test/           node:test unit + lifecycle tests (no Electron runtime needed)
  forge.config.js makers + the sidecar architecture guard
  resources/      build output (gitignored): resources/sidecar/ from build-sidecar.py
  out/            build output (gitignored): forged app, .dmg, .zip, Yanxu-Story-<version>-win32-<arch>-Setup.exe
```

## Develop

```bash
npm --prefix desktop install
npm --prefix desktop test                     # unit + sidecar lifecycle (node:test)
python scripts/vendor_assets.py               # offline browser libraries (share page / print preview)
npm --prefix frontend run build               # the shell loads frontend/dist through FastAPI
npm --prefix desktop start                    # dev mode: runs .venv/bin/python desktop/sidecar/main.py
```

`npm start` uses the checkout's virtualenv (`YANXU_PYTHON` overrides the
interpreter). First launch asks for a workspace; cancelling leaves the app on the
boot page with no backend started. Settings live in
`<userData>/desktop-settings.json` and contain only the absolute workspace path
plus desktop preferences — never provider keys or project content.

## Package

Use the project environment and build the frontend first. The sidecar and
llama-server must both match the target OS and architecture. For a native
Windows x64 build, run these commands from the repository root.

```powershell
$python = (Resolve-Path '.venv\Scripts\python.exe').Path
& $python -m pip install -r desktop/requirements-sidecar.txt
& $python desktop/scripts/prepare-llama-server.py --platform win32 --arch x64 --clean
& $python desktop/scripts/build-sidecar.py --clean --require-native-rag
& $python desktop/scripts/smoke-sidecar.py --llama-server desktop/resources/llama/llama-server.exe --require-llama --require-native-rag --plan-loop
npm --prefix desktop run make -- --arch=x64
& $python desktop/scripts/verify-artifacts.py --platform win32 --arch x64
$app = 'desktop/out/Yanxu Story-win32-x64/Yanxu Story.exe'
node desktop/scripts/smoke-first-run.js --app $app
node desktop/scripts/smoke-packaged-app.js --app $app
& $python desktop/scripts/smoke-agent-turn.py --command 'desktop/out/Yanxu Story-win32-x64/resources/sidecar/yanxu-sidecar.exe'
```

The Windows first-run check uses a disposable profile, workspace and publisher
trust file. It verifies the exact signed Note Statistics fixture, installs it
through the packaged API, reopens the workspace, counts three words and removes
the plugin. A working AppContainer is required for this check. The agent smoke
uses a local protocol fixture. These checks leave the OS installation untouched.

For a macOS arm64 build, use the matching runtime and sidecar.

```bash
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/prepare-llama-server.py --platform darwin --arch arm64 --clean
python desktop/scripts/build-sidecar.py --clean     # desktop/resources/sidecar (this machine's arch)
python desktop/scripts/smoke-sidecar.py             # packaged binary, cwd outside the repo
npm --prefix desktop run make -- --arch=arm64       # or x64; DMG maker only on macOS
node desktop/scripts/smoke-packaged-app.js          # packaged app: ready gate, project+note via bundled sidecar, restart
python desktop/scripts/write-artifact-manifest.py --arch arm64 --platform-name darwin
```

PyInstaller cannot cross-compile: an x64 sidecar needs an x64 interpreter (on an
arm64 Mac that means Rosetta plus an x86_64 CPython, and a `lipo`/`codesign`
shim because arm64-only CommandLineTools cannot run those tools as x86_64).
Windows ships an **assisted NSIS installer** (`desktop/out/make/Yanxu-Story-<version>-win32-<arch>-Setup.exe`): the author picks
per-user/per-machine and the install directory, gets Start-menu and desktop shortcuts, and uninstalls from
Control Panel. It is not a bare portable exe — `out/Yanxu Story-win32-x64/Yanxu Story.exe` is only the
unpacked intermediate. electron-builder downloads its own `makensis`, so the installer can also be produced
and structurally checked on macOS/Linux; the install/uninstall interaction still needs a Windows machine
(`.github/workflows/desktop-installers.yml`).

By default every artifact is an **unsigned build**. On macOS, when `MAC_CODESIGN_IDENTITY` is unset, the `postPackage` hook
ad-hoc signs the bundle (`codesign --force --deep --sign -`) so its own seal is
consistent — without that, macOS reports "code has no resources but signature
indicates they must be present", which reads like a damaged download. There is no
Developer ID and no notarization (`spctl` still says `rejected`), so a downloaded
copy needs the usual right-click → Open. When `MAC_CODESIGN_IDENTITY` is set,
`postPackage` signs inside-out with `@electron/osx-sign` (hardened runtime, no `--deep`)
using `desktop/signing/entitlements.*.plist`, and notarizes with `@electron/notarize` when
complete notarization credentials (`APPLE_API_KEY`/`APPLE_API_KEY_ID`, Apple ID, or
`APPLE_KEYCHAIN_PROFILE`) are present. Windows builds are unsigned and
SmartScreen will warn. Do not describe these artifacts as code-signed or notarized; stable release notes must state the unsigned / ad-hoc status.

## Tests that matter

| File | Covers |
| --- | --- |
| `test/settings-store.test.js` | versioned settings, corrupt quarantine, no secrets |
| `test/workspace.test.js` | default location, create/validate, existing vault, unwritable, symlink canonicalization |
| `test/ports.test.js` | loopback origin, free port, health gate (degraded / no UI / exit / timeout) |
| `test/sidecar.test.js` | real child process: health gate, port-conflict retry, crash, process-group kill, force kill, cancel-while-starting, unexpected exit → crashed |
| `test/ipc.test.js` | sender validation, no renderer-supplied paths, per-call allow-list |
| `test/preload.test.js` | channel parity with `src/ipc.js`, minimal surface, no filesystem API |
| `test/paths.test.js` | packaged vs development layout |
| `test/binary-arch.test.js` | Mach-O / PE architecture parsing used by the packaging guard |
| `test/boot-plan.test.js` | no confirmed workspace ⇒ first-run (never a silent start) |
| `test/packaging-contract.test.js` | makers, extraResource, arch guard, CI matrix, no Electron in frontend deps |
