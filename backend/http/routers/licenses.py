"""第三方许可全文的只读出口（P1：安装包必须随附 notices）。

`docs/licenses/` 在开发树、Docker 镜像与 PyInstaller sidecar 里都是同一份只读资源
（`resource_root()/docs/licenses`）。这里只做三件事：列目录、读一个文件、拒绝目录穿越。

为什么不让它走静态挂载：`/static` 只服务 `frontend/dist`，把 notices 拷进产物会让
"构建产物 = 界面"这条约定失真；许可全文是**应用资源**，不是界面资产。
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from ...resource_paths import resource_root

router = APIRouter(prefix="/licenses", tags=["System"])

#: 只允许普通文件名（不含目录分隔符、不以点开头）；实际的穿越防护在 `_resolve` 里再做一次。
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

#: 目录自身的索引页（`docs/licenses/README.md`）：它是给维护者看的清单说明，不是随包的
#: 第三方 notices。列进 `/api/licenses` 会让设置里的许可列表多出一条假条目。
_INDEX_FILES = frozenset({"README.md"})


def licenses_dir() -> Path:
    return resource_root() / "docs" / "licenses"


def _resolve(name: str) -> Path:
    if not _SAFE_NAME.match(name):
        raise HTTPException(status_code=404, detail="license_not_found")
    directory = licenses_dir().resolve()
    candidate = (directory / name).resolve()
    # 符号链接 / 编码绕过都靠这一句兜住：解析后必须仍在目录里。
    if directory not in candidate.parents or not candidate.is_file():
        raise HTTPException(status_code=404, detail="license_not_found")
    return candidate


@router.get("")
def list_licenses() -> dict[str, object]:
    """列出可读的许可全文；目录不存在时给空表（未安装分发的树里是正常状态）。"""

    directory = licenses_dir()
    if not directory.is_dir():
        return {"licenses": []}
    rows = [
        {"name": path.name, "bytes": path.stat().st_size}
        for path in sorted(directory.iterdir(), key=lambda item: item.name)
        if path.is_file() and not path.name.startswith(".") and path.name not in _INDEX_FILES
    ]
    return {
        "licenses": rows,
        "notice": "第三方组件依其原许可分发；完整全文以本列表为准。",
    }


@router.get("/{name}", response_class=PlainTextResponse)
def read_license(name: str) -> PlainTextResponse:
    path = _resolve(name)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        # 许可是给人读的文本；读不动就如实 404，不返回半份字节。
        raise HTTPException(status_code=404, detail="license_not_found") from None
    return PlainTextResponse(text, media_type="text/plain; charset=utf-8")
