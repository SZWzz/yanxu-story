#!/bin/sh
# P01 打包基线的变异证明：证明 pyproject 的显式 packages 清单会静默丢掉 backend 的子包。
# 只在 /tmp 的合成项目里跑，不碰 StoryIDE 仓库、不装依赖进项目 venv。
set -e
PROOF=/tmp/p01_wheel_proof
rm -rf "$PROOF"; mkdir -p "$PROOF/proj/backend/agent_core" "$PROOF/proj/mcp_server" "$PROOF/proj/plugins" "$PROOF/out"
cd "$PROOF/proj"

printf '' > VERSION
printf 'from . import agent_core\n' > backend/__init__.py
printf '__version__ = "0.4.0"\n' > backend/agent_core/__init__.py
printf 'class Agent:\n    pass\n' > backend/agent_core/agent.py
printf '' > mcp_server/__init__.py
printf '' > plugins/__init__.py

make_pyproject() {
  printf '[build-system]\nrequires = ["setuptools>=61.0", "wheel"]\nbuild-backend = "setuptools.build_meta"\n\n' > pyproject.toml
  printf '[project]\nname = "storyide"\nversion = "0.4.0"\n\n' >> pyproject.toml
  printf '[tool.setuptools]\npackages = [%s]\n' "$1" >> pyproject.toml
}

build() {
  rm -f "$PROOF"/out/*.whl
  python3 -c "
import sys
from setuptools import build_meta
sys.argv = ['x']
print(build_meta.build_wheel('$PROOF/out'))
" >/dev/null
}

probe() {
  python3 - "$PROOF"/out/*.whl <<'PY'
import sys, zipfile, glob
w = glob.glob(sys.argv[1]) and glob.glob(sys.argv[1])[0]
names = zipfile.ZipFile(w).namelist()
key = [n for n in names if "agent_core" in n]
print(f"  wheel: {w.split('/')[-1]}  条目 {len(names)}")
print(f"  backend/__init__.py 在内: {'backend/__init__.py' in names}")
print(f"  backend/agent_core/* 在内: {len(key)} 条 {key}")
PY
}

echo "变异前：packages = [\"backend\", \"mcp_server\", \"plugins\"]（与仓库现状同形）"
make_pyproject '"backend", "mcp_server", "plugins"'
build
probe

echo "变异后：显式补上 backend.agent_core"
make_pyproject '"backend", "backend.agent_core", "mcp_server", "plugins"'
build
probe
