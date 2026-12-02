"""`storyide` 命令的入口：启动逻辑放在**包内**，因为它必须能被装出去。

来历（作者裁定 #24）：`pyproject` 写的是 `storyide = "run:main"`，而仓库根的 `run.py` 不在
`[tool.setuptools].packages` 里、也没有 `py-modules` —— 装好的 wheel 里敲这条命令就是
ModuleNotFoundError（实测三条路：`entry_point.load()` / wheel `RECORD` 里没有 `run.py` /
`find_spec('run')` 是 MISSING）。作者选的是「指向包内专用启动函数」，不删声明、不 `py-modules`，
`run.py` 继续留作仓库里的开发入口（`python run.py` 与 `--reload` 行为不变）。

与 `run.py` 有三处**刻意**不同，都是「发行物里不该做的事」：

* 不在 import 失败时替用户 `pip install -r requirements.txt` —— 依赖归安装这一步管，缺就报缺；
* 不 `subprocess` 起 `uvicorn --reload` —— reload 要源码树，装出来的包没有；只在源码检出时才走；
* 不调 `scripts/vendor_assets.py` —— `scripts/` 不在 wheel 里，所以缺资源时**只给指引**，不联网补。

host / port 的解析沿用现有那条链，不另起一份：`backend.main` 在导入期已经把
`STORYIDE_HOST` 与 `config.yaml` 合进 `config['server']`（#22 修的就是它在 site-packages 下的读法），
`PORT` 环境变量是 `run.py` 原有行为里唯一没被 `backend.main` 覆盖的一条，所以在下面补上。
"""

from __future__ import annotations

import os
import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .bootstrap.config import resolve_server_bind


def _is_installed_layout(module_file: str | os.PathLike[str]) -> bool:
    """这个模块是从 site-packages/dist-packages 里加载的吗。

    `reload` 只在源码检出里有意义（uvicorn 要盯着源码重编译），所以「装出去的发行物」必须
    无条件关掉它 —— 传 `reload=True` 又要 app 对象而不是导入字符串，uvicorn 会直接报错。
    """
    parts = Path(str(module_file)).parts
    return any(p in {"site-packages", "dist-packages"} for p in parts)


def resolve_bind() -> tuple[str, int]:
    """返回 (host, port)。优先级与 `run.py` 一致：环境变量 → config.yaml → 默认。"""
    from . import main as backend_main

    server = backend_main.config.get("server") or {}
    return resolve_server_bind(server, os.environ)


def _missing_asset_warnings() -> list[str]:
    """资源缺失只报，不修：两条都是「作者看得见界面吗」的前置。"""
    from . import main as backend_main

    warnings: list[str] = []
    if backend_main._ui_index() is None:
        warnings.append(
            "没有前端构建产物，界面不会加载。构建：npm --prefix frontend run build"
        )
    elif not backend_main._vendored_assets_ready():
        warnings.append(
            "离线前端库缺失，导出页与分享页会是空白框。补齐：python scripts/vendor_assets.py"
        )
    return warnings


def main() -> None:
    """Installed ``storyide`` entry: serve with no arguments, manage vaults explicitly."""

    if Path(sys.argv[0]).name.lower() in {"yanxu-story", "yanxu-story.exe", "storyide", "storyide.exe"}:
        raise SystemExit(cli_main(sys.argv[1:]))
    _run_server()


def _run_server() -> None:
    import uvicorn

    from . import main as backend_main

    host, port = resolve_bind()
    display_host = "localhost" if host in {"127.0.0.1", "::1"} else host
    print(f"📝 Yanxu Story → http://{display_host}:{port}  (Ctrl+C to stop)", flush=True)
    for line in _missing_asset_warnings():
        print(f"WARNING: {line}", flush=True)

    reload_enabled = bool((backend_main.config.get("server") or {}).get("reload", False))
    if reload_enabled and not _is_installed_layout(backend_main.__file__):
        uvicorn.run("backend.main:app", host=host, port=port, reload=True)
        return
    uvicorn.run(backend_main.app, host=host, port=port)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="yanxu-story", description="Yanxu Story local-first writing workspace")
    commands = parser.add_subparsers(dest="command")

    diagnose = commands.add_parser("diagnose", help="read schema metadata without opening a Store")
    diagnose.add_argument("--vault-root", "--vault", dest="vault_root")
    diagnose.add_argument("--project-id")

    preflight = commands.add_parser("preflight", help="simulate migrations on a temporary database copy")
    preflight.add_argument("--vault-root", "--vault", dest="vault_root")
    preflight.add_argument("--project-id")

    upgrade = commands.add_parser("upgrade", help="write a migrated vault copy and pre-upgrade recovery DB")
    upgrade.add_argument("--vault-root", "--vault", dest="vault_root")
    upgrade.add_argument("--project-id")
    upgrade.add_argument("--target", required=True, help="new output vault directory; it must not exist")
    upgrade.add_argument("--backup", required=True, help="new pre-upgrade .sqlite3 backup outside the source vault")

    owner = commands.add_parser(
        "vault-owner",
        help="show which account owns this vault; change it with --rebind (engine stopped)",
    )
    owner.add_argument("--vault-root", "--vault", dest="vault_root")
    owner.add_argument("--project-id")
    action = owner.add_mutually_exclusive_group()
    action.add_argument("--rebind", action="store_true", help="move the vault to --user")
    action.add_argument("--bind", action="store_true", help="claim an unbound vault for --user")
    action.add_argument(
        "--claim-secrets",
        action="store_true",
        help="copy this machine's shared key registry into --user's namespace (keys never leave the machine)",
    )
    owner.add_argument("--user", help="account id, e.g. usr_…")
    owner.add_argument("--reason", default="", help="why the owner changed (required with --rebind)")

    restore = commands.add_parser("restore", help="restore a project ZIP backup into a new vault directory")
    restore.add_argument("backup", help="Yanxu Story project backup .zip")
    restore.add_argument("--target", required=True, help="new or empty target directory")
    restore.add_argument("--project-id")
    return parser


def _configured_vault(project_id: str | None) -> tuple[Path, str]:
    from .bootstrap.config import load_config_snapshot

    snapshot = load_config_snapshot()
    config = snapshot.as_dict()
    root = Path(config["storage"]["notes_dir"]).expanduser()
    if not root.is_absolute():
        root = Path.cwd() / root
    return root.resolve(), str(project_id or snapshot.project_id)


def _explicit_vault(vault_root: str, project_id: str | None) -> tuple[Path, str]:
    resolved_project = project_id or os.environ.get("STORY_PROJECT_ID") or "default"
    return Path(vault_root).expanduser().resolve(), str(resolved_project)


def _vault_owner_command(args) -> int:
    """Show or change the vault's owning account.

    Deliberately local-only: there is no HTTP route for this, because being able to move
    a workspace between accounts over the network would defeat the check it protects.
    """

    from .vault_owner import bind_owner_in_vault, read_owner_in_vault, rebind_owner_in_vault

    try:
        if getattr(args, "claim_secrets", False):
            from .provider_credentials import claim_legacy_credentials

            if not args.user:
                print("storyide: --user usr_… is required", file=sys.stderr, flush=True)
                return 2
            claimed = claim_legacy_credentials(args.user)
            _print_report({"status": "claimed", "user": args.user, **claimed})
            return 0
        if args.vault_root:
            root, _project_id = _explicit_vault(args.vault_root, args.project_id)
        else:
            root, _project_id = _configured_vault(args.project_id)
        if not args.rebind and not args.bind:
            _print_report({"status": "ok", "vault": str(root), **read_owner_in_vault(root).public()})
            return 0
        if not args.user:
            print("storyide: --user usr_… is required", file=sys.stderr, flush=True)
            return 2
        if args.bind:
            owner = bind_owner_in_vault(root, user_id=args.user, source="provisioning")
            _print_report({"status": "bound", "vault": str(root), **owner.public()})
            return 0
        owner = rebind_owner_in_vault(root, args.user, reason=args.reason)
        _print_report({"status": "rebound", "vault": str(root), **owner.public()})
        return 0
    except Exception as exc:  # noqa: BLE001 - the CLI reports, never tracebacks at the author
        print(f"storyide: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 2


def _print_report(report: dict) -> None:
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2), flush=True)


def cli_main(argv: Sequence[str] | None = None) -> int:
    """Dispatch the installed CLI without importing the app for read-only commands."""

    args = _parser().parse_args(argv)
    if args.command is None:
        _run_server()
        return 0

    if args.command == "vault-owner":
        return _vault_owner_command(args)

    try:
        from .upgrade import UpgradeError, diagnose_database, preflight_upgrade, upgrade_vault

        if args.command == "restore":
            from .story_backup import restore_story_backup

            if args.project_id:
                project_id = str(args.project_id)
            else:
                _configured_root, project_id = _configured_vault(None)
            result = restore_story_backup(args.backup, args.target, project_id=project_id)
            _print_report({"status": "restored", **result})
            return 0

        if args.vault_root:
            root, project_id = _explicit_vault(args.vault_root, args.project_id)
        else:
            root, project_id = _configured_vault(args.project_id)
        if args.command == "diagnose":
            report = diagnose_database(root, project_id=project_id)
            _print_report(report)
            return 0 if report["status"] in {"supported", "new_vault"} else 2
        if args.command == "preflight":
            report = preflight_upgrade(root, project_id=project_id)
            _print_report(report)
            return 0 if report["status"] in {"upgrade_required", "up_to_date", "new_vault"} else 2
        if args.command == "upgrade":
            report = upgrade_vault(
                root,
                args.target,
                args.backup,
                project_id=project_id,
            )
            _print_report(report)
            return 0
    except Exception as exc:
        print(f"storyide: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(cli_main())
