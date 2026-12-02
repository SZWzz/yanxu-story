"""测试不许往仓库根目录写文件（2026-11-25 盘点未跟踪文件时发现）。

`tests/test_tool_access_continuation.py` 里有一句：

```python
notes_root=store.root if hasattr(store, "root") else Path("."),
```

`StoryStateStore` **没有** `.root` 属性（它有 `vault_root`），所以这句永远回退到
`Path(".")` —— 那是**仓库根目录**。于是跑一次测试就在工作树里留下
`人物.md`（27KB）和 `世界.md`，它们出现在 `git status` 的未跟踪列表里，
看起来像「作者数据」或「忘了提交的源码」。

2026-11-25 盘点 463 个未跟踪文件时，根目录那份 `人物.md` 就是这么来的 ——
它的 204 个实体 ID 在真实 vault 里一个都不存在，因为它是测试夹具，不是作者数据。

这一文件守的是「测试的写入范围」这一层：测试可以写 `tmp_path`，不许写仓库。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

#: 把「当前目录」当写入根用的写法。`Path(".")` / `Path.cwd()` / `os.getcwd()`。
_CWD_AS_ROOT = re.compile(r"""(?:notes_root|workspace_root|root|notes)\s*=\s*(?:Path\(\s*["']\.["']\s*\)|Path\.cwd\(\)|os\.getcwd\(\))""")


def _test_files() -> list[Path]:
    return sorted(TESTS.rglob("*.py"))


def test_no_test_uses_the_repository_root_as_a_write_target():
    """测试不许把 `Path(".")` 当写入根 —— 那是仓库根目录。"""

    offenders = []
    for path in _test_files():
        source = path.read_text(encoding="utf-8")
        for match in _CWD_AS_ROOT.finditer(source):
            line = source[:match.start()].count("\n") + 1
            offenders.append(f"{path.relative_to(ROOT)}:{line}  {match.group(0).strip()}")

    assert not offenders, (
        "这些地方把当前目录当写入根，跑测试会污染工作树：\n  " + "\n  ".join(offenders)
    )


def test_the_scan_actually_reads_the_test_tree():
    """一条空扫描会让上面那条永远绿。"""

    files = _test_files()
    assert len(files) > 300, f"只扫到 {len(files)} 个测试文件，扫描器坏了"


def test_the_repository_root_has_no_stray_author_documents():
    """仓库根目录不该出现 `人物.md` / `世界.md` 这类测试夹具产物。

    它们属于 `tmp_path`，不属于工作树。真实 vault 在 `data/` 下。
    """

    stray = [
        name
        for name in ("人物.md", "世界.md", "关系.md", "故事线.md")
        if (ROOT / name).exists()
    ]
    assert not stray, (
        f"仓库根目录有测试夹具产物：{stray}；"
        "它们应该写在 tmp_path 里（见 tests/test_tool_access_continuation.py 的 notes_root）"
    )
