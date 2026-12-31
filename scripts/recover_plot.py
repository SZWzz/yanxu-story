"""Preview or restore one failed full-graph call. No model or draft is invoked."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.plot_recovery import recover_plot  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="恢复一次失败的剧情图编排。默认只读预览。", allow_abbrev=False)
    for name in ("vault", "project", "session", "turn", "chapter", "call"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--default-project-id", help="资料库根目录所属项目，默认读取 STORY_PROJECT_ID 或 default")
    parser.add_argument("--actor", action="append", default=[], help="[节点ID:]原人物ID=正确人物ID，可重复")
    parser.add_argument("--preserve-route-notes", action="store_true", help="保留路线备注到各自首场")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_const", const=None, dest="apply", help="只读预览")
    mode.add_argument("--apply", metavar="FINGERPRINT", help="使用核对后的预览指纹保存待审图")
    try:
        report = recover_plot(**vars(parser.parse_args()))
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
