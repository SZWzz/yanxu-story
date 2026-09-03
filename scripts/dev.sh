#!/bin/sh
# StoryOS Lite 开发服务启动脚本: 兼容预览器追加的 --port/--host 参数。
PORT="${PORT:-8765}"
while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --port=*) PORT="${1#*=}"; shift ;;
    *) shift ;;  # 忽略 --host 等其它参数, 服务固定监听 127.0.0.1
  esac
done
cd "$(dirname "$0")/.." || exit 1
exec python3 server.py --project ./demo-novel --port "$PORT"
