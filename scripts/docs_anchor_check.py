#!/usr/bin/env python3
"""查文档里的 `path/file.py:123` 这类锚点还成不成立 —— 行号是会烂的，代码往前走它就烂。

0.6.0 的记录里有一批这种引用（「守卫见 agent_service.py:1053-1063」「main.py:3535 那句」）。
它们写的那天是对的；每次在这个文件里加行，它们就往后滑。本脚本把「对不对」做成两问：

1. 文件在不在、行号越不越界；
2. 引用那行（或那一段）**附近**还能不能找到同一句里点名的那个标识符
   （函数名 / 类名 / 常量名，从反引号里取）。找不到就在整个文件里找它，
   报「实际在第 N 行」—— 这是最有用的输出：它告诉我该改哪个数。

另一种写法是**符号引用** `path.py#symbol`（可选 `:N` 点第几处定义）：它不写行号，
所以不会被后来加进去的代码顶偏；解析出来之后照样把当前行号印出来给人核对。
记录里对同一个函数「写了改、改了写」三轮，才补了这一种语法 —— 详见 `check_symbol`。

**按哪棵树量**由文档自己声明，不然三类引用会互相诬陷（判据与用例见 `tests/test_docs_anchor_check.py`）：
* 不声明 → 工作树（讲当前代码的文档，默认）；
* 文档头部写一行 `> 锚点基准：`640cfb4`…` → 那些行号按**那一棵 commit 树**量（P01 的宿主审计写的
  是 0.6.0 之前的形状，拿今天的尺子量会全部「漂移」，而文档没错）；基准不是通行证：同一格在旧树里
  也是错的行号，照样报「行号已漂移」；
* 带目录的上游 TS 路径（`src/harness/session/types.ts:473`）→ 按 `scripts/p01_vendor_reference.py`
  钉的那个 commit 在上游整包里量。上游整包只挂在作者那台机器上，不在的机器（CI / 别人的）先退到
  仓库内 vendored 的那 11 份（`docs/reference/pi-0.86.1/upstream/`，同一 commit 的同一批字节），
  顶不上才单列一档「上游不可核对」：不算通过，也不算缺陷。顺序不能反：本地只 vendored 了 11 个
  文件，拿**同名**本地文件量一条上游路径会报出一条根本不存在的「越界」；而写全的本地路径被上游
  路由接管，会变成「我自己补的引用自己验不了」。

判定不了的那些（附近与全文都没有可识别的标识符）单列成「无从判断」，不假装通过。

用法：
    .venv/bin/python scripts/docs_anchor_check.py                 # 默认查 0.6.0 那批文档
    .venv/bin/python scripts/docs_anchor_check.py docs/.../*.md   # 查指定文件
退出码：0 = 没有「文件不存在 / 越界 / 行号已漂移 / 符号不存在 / 符号多处定义」；1 = 有；
2 = 用法错误，**或这棵 clone 读不到历史基准**（浅克隆：那些引用一格都没被核过，别说门过了）。
"""

from __future__ import annotations

import re
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[1]
DEFAULT_DOCS = [
    "docs/implementation/v0.6.0-python-pi-agent-core-progress.md",
    "docs/implementation/v0.6.0-p01-perf-packaging-baseline.md",
    "docs/implementation/v0.6.0-p01-host-audit.md",
    "docs/implementation/v0.6.0-p01-port-matrix.md",
    "docs/implementation/v0.6.0-p01-p02-contract-scope.md",
    "docs/implementation/v0.6.0-p01-provider-capabilities.md",
    "docs/implementation/v0.6.0-p01-reference-lock.md",
    "docs/implementation/rebuild-progress.md",
    # 追加在表尾：tests/test_docs_anchor_check.py 里有一条按 **位置** 取 DEFAULT_DOCS[2]
    # 的用例，插在中间等于悄悄换掉它扫的语料。
    "docs/implementation/v0.6.0-frontend-workspace-progress.md",
    # 独立 Harness 接入这一族的记录：**在做这份接入期间**它们每轮都会加引用，不进语料
    # 就等于这一族的锚点全免检（含 C4 决策页里那些"读实现量到"的落点）。
    "docs/implementation/standalone-harness-adoption-baseline.md",
    "docs/implementation/standalone-harness-adoption-contracts.md",
    "docs/implementation/standalone-harness-adoption-progress.md",
    "docs/implementation/standalone-harness-adoption-handoff.md",
    "docs/implementation/standalone-harness-adoption-acceptance.md",
    "docs/implementation/standalone-harness-adoption-c4-decision.md",
    "docs/implementation/standalone-harness-context-migration-plan.md",
    "docs/implementation/standalone-harness-local-install.md",

    # 2026-09-26 起记录统一到这份主档案（规则 2：唯一记录入口）。入口不在语料里，
    # 等于新写的每一条引用都免检 —— 由 test_the_record_entry_itself_is_inside_the_scanned_corpus 钉住。
    "docs/DEVELOPMENT.md",
    # 2026-12-30：净室规程与 0.6.4a3 工作包进度记录纳入锚点门语料（追加在表尾，不动前面按位置取语料的用例）。
    "docs/clean-room/PROTOCOL.md",
    "docs/clean-room/RESTRICTED_SOURCES.md",
    "docs/clean-room/SPEC_TEMPLATE.md",
    "docs/implementation/0.6.4a3-implementation-progress.md",
]
# `path.py:123` / `path.py:123-456`；也吃中文冒号。同一行里跟在后面的第二个行号由
# `TRAILING_RE` 负责（`/`、`,`、`，` 三种分隔符），它造出的是**独立的一格**，各自要过判定。
ANCHOR_RE = re.compile(
    r"(?:(?P<rev>[0-9a-f]{7,40})[:：])?(?P<file>[A-Za-z0-9_./\-]*\.(?:py|ts|tsx|js|jsx|toml|ya?ml|json|sh|md))"
    r"\s*[:：]\s*(?P<start>\d{1,5})(?:\s*[-–]\s*(?P<end>\d{1,5}))?"
)
# 续写：`main.py:3006/3018`、`agent_harness.py:1252,1287`，以及中文逗号 / 又带冒号的写法（`, :1287`）。
# 分隔符必须**紧贴**前一个行号，数字必须紧跟分隔符 —— 否则「，共 6 处」这类散文会被吃成第二格。
# 以前这里只认 `/`：语料实测 46 处逗号续写（host-audit 12 / port-matrix 23 / reference-lock 11），
# 逗号后面那个行号从来没被量过 —— 不是假绿，是**一条引用只验了一半**。
TRAILING_RE = re.compile(r"^[/,，]\s*[:：]?\s*(?P<start>\d{1,5})(?:\s*[-–]\s*(?P<end>\d{1,5}))?")
# 符号引用：`path.py#symbol` 或 `path.py::symbol`（pytest 节点名那一派写法，文档里已经存在几十条），
# 可带 `:N` 点第几处定义（`check_symbol` 讲为什么要这一种语法）。
# 扩展名那一格里**故意没有 md**：文档之间的 `[链接](另一篇.md#小节)` 是 markdown 锚点，
# 拿它当代码符号查只能造出假红。`agent-loop.ts#L305` 那个 `(?!L\d)` 也一样 —— 参考锁定那份
# 文档里真写着 GitHub 的行锚点。
SYMBOL_RE = re.compile(
    r"(?:(?P<rev>[0-9a-f]{7,40})[:：])?(?P<file>[A-Za-z0-9_./\-]*\.(?:py|ts|tsx|js|jsx|toml|ya?ml|json|sh))"
    r"(?:#|::)(?![Ll]\d+\b)(?P<symbol>[A-Za-z_][A-Za-z0-9_]{2,})(?::(?P<occ>\d{1,3}))?"
)
# `compaction/{a,b,utils}.ts:1` 这种简写：目录前缀与花括号里的名字分别取出来，后缀由 ANCHOR_RE 那格给。
BRACE_RE = re.compile(r"(?P<dir>[A-Za-z0-9_./,\-]*?)(?P<base>[A-Za-z0-9_.\-]*)\{(?P<names>[^{}]+)\}$")
IDENT_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]{2,})`")
# 文档头部这一行就是「本文讲的形状属于哪一棵树」；只在前面 60 行里认，正文里提一次 commit 不算声明基准。
BASIS_RE = re.compile(r"锚点基准[：:].{0,24}?`?([0-9a-f]{7,40})`?")
BASIS_LOOK_AHEAD_LINES = 60
# 上游整包：与 `scripts/p01_vendor_reference.py` 钉的是同一个 commit，两处各写一份会被漂移发现
# （那条文档锚点体检本身就会量到不一致）。
UPSTREAM_COMMIT = "c7cdb460aa8a0cebef3446c4166729b8a0d97ead"
UPSTREAM_CANDIDATES = (
    [Path(os.environ["YANXU_PI_REPO"])] if os.environ.get("YANXU_PI_REPO") else []
)
# 矩阵里的上游路径是**包内相对**写的（`src/harness/session/types.ts`），那个 commit 上包在
# `packages/agent/`，后来的 HEAD 又把它挪到 `agent/` —— 两种前缀都试，包级文件再加一层。
UPSTREAM_PREFIXES = ("packages/agent/", "agent/", "packages/", "")
# 仓库内 vendored 的那 11 份上游文件：`scripts/p01_vendor_reference.py --verify` 逐字节核过
# commit `c7cdb46`。上游整包只挂在作者那台机器的 `YANXU_PI_REPO` checkout 上，CI 与别人的机器读不到它 ——
# 对**这几份文件**来说仓库内副本就是字节的唯一来源，所以落「上游不可核对」之前先问它。
# 这一层不是放水：它只把"读哪一份字节"换了个来源，判定与档位全部走同一条流水线。
VENDORED_UPSTREAM = REPO / "docs" / "reference" / "pi-0.86.1" / "upstream"
# 反引号里这些词不是标识符，别拿它们去找行号。
STOPWORDS = {
    "True", "False", "None", "test", "TODO", "FIXME", "line", "file", "src", "and", "the",
    "P01", "P02", "P03", "P04", "P05", "P06", "P07", "P08", "P09", "P10", "B05", "SSE",
    "RED", "GREEN", "wheel", "venv", "python", "pytest", "http", "https", "json", "yaml",
}


class Spot(NamedTuple):
    """一行里的一个「位置声明」，两种语法共用同一条判定流水线。

    `path:123[-456]` 给行号（`line`/`upto`）；`path#symbol` 给符号名（`symbol`，`occ` 是
    「第几处定义」而**不是行号**）。`start`/`end` 一直是字符区间 —— 符号归属
    `_tokens_by_anchor` 靠它算距离。
    """

    start: int
    end: int
    cited: str
    line: int | None = None
    upto: int | None = None
    rev: str | None = None
    symbol: str | None = None
    occ: int | None = None


def _rel(path: Path) -> str:
    """相对仓库根的路径，**分隔符固定为 `/`**。

    这一格不是排版好看：这批文档里的引用一律写 `path:line`，而 Windows 上 `str(Path)` 给的是
    `docs\\reference\\…` —— 任何按 `/` 比较或前缀判断的代码在作者的机器上过、在 CI/Windows 上
    静默失效（实测：一条 `startswith("docs/")` 的排除就是这么漏的）。
    """
    try:
        return path.relative_to(REPO).as_posix()
    except ValueError:
        return path.as_posix()


@lru_cache(maxsize=256)
def _commit_present(repo: Path, rev: str) -> bool:
    """这棵 clone 里到底有没有那个提交 —— 浅克隆里它没有，而那时「读不到」不是「不存在」。"""
    return subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{rev}^{{commit}}"],
                          capture_output=True).returncode == 0


def _blob_from_commit(repo: Path, rev: str, rel: str) -> str | None:
    """`git show <rev>:<path>` 的内容；不在树里返回 None（不抛）。

    `encoding` 必须写死 utf-8：git 输出的是 UTF-8，而 `text=True` 不带 encoding 时用**本地
    编码**，中文 Windows 上是 GBK —— 解码异常死在 reader 线程里，`stdout` 变成 None，
    于是"读得到"的格子被算成「文件不存在（基准那棵树里没有这份文件）」。那是假缺陷，
    正是「基准不可读」那一档禁止的形状，只是这次由操作系统语言区而不是浅克隆造成的。
    """
    proc = subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{rel}"],
                          capture_output=True, text=True, encoding="utf-8")
    return proc.stdout if proc.returncode == 0 else None


def _lines_at_commit(rev: str, cited: str) -> tuple[list[str], str] | None:
    """本仓库某棵历史树上的那份文件。找不到给 None，让调用方退回工作树那套判定去报缺失。"""
    for rel in _local_candidates(cited):
        body = _blob_from_commit(REPO, rev, rel)
        if body is not None:
            return body.splitlines(), f"基准 {rev[:7]}"
    return None


def _vendored_upstream(rel: str) -> tuple[Path, list[str]] | None:
    """仓库内 vendored 副本里的这一份；路径按 UPSTREAM_PREFIXES 折，与上游那一条同规则。"""
    candidate = VENDORED_UPSTREAM / rel
    if candidate.is_file():
        return candidate, candidate.read_text(encoding="utf-8", errors="replace").splitlines()
    for prefix in UPSTREAM_PREFIXES:
        candidate = VENDORED_UPSTREAM / (prefix + rel)
        if candidate.is_file():
            return candidate, candidate.read_text(encoding="utf-8", errors="replace").splitlines()
    return None


def _lines_upstream(cited: str) -> tuple[list[str], str] | None:
    for root in UPSTREAM_CANDIDATES:
        if not root.is_dir():
            continue
        for prefix in UPSTREAM_PREFIXES:
            body = _blob_from_commit(root, UPSTREAM_COMMIT, prefix + cited)
            if body is not None:
                return body.splitlines(), f"上游整包 {UPSTREAM_COMMIT[:7]}"
    found = _vendored_upstream(cited)
    if found is not None:
        return found[1], f"仓库内 vendored 副本 {UPSTREAM_COMMIT[:7]}"
    return None


@lru_cache(maxsize=8)
def _upstream_paths(root: Path) -> tuple[str, ...]:
    proc = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "--name-only", UPSTREAM_COMMIT],
                          capture_output=True, text=True, encoding="utf-8")
    return tuple(proc.stdout.splitlines()) if proc.returncode == 0 else ()


def _upstream_by_suffix(cited: str) -> list[tuple[Path, str, list[str]]]:
    """包内相对写法（`session/types.ts`）在钉住的 commit 里按后缀找全部候选。

    唯一命中就直接验；多处命中时**只有一份能对上的**也算验过（note 里点名用的哪一份），
    多份都对得上或都对不上才落「上游多处同名」—— 一律放行是不行的。"""
    rel = cited.lstrip("./")
    for root in UPSTREAM_CANDIDATES:
        if not root.is_dir():
            continue
        hits = [path for path in _upstream_paths(root) if path == rel or path.endswith("/" + rel)]
        out: list[tuple[Path, str, list[str]]] = []
        for path in hits:
            body = _blob_from_commit(root, UPSTREAM_COMMIT, path)
            if body is not None:
                out.append((root, path, body.splitlines()))
        if out:
            return out
    # 「按后缀折」这一层**不接** vendored 副本：那 11 份是一个样本，不是整包。上游 commit 里
    # `types.ts` 有好几份（`packages/agent/src/`、`packages/agent/src/session/`…），整包搜索
    # 得到的是「上游多处同名」或唯一命中，样本搜索只会得到「这里只有一份，就是它」——
    # 于是 `types.ts:333` 这一格在没挂上游树的机器上被量成一条**假**的「行号已漂移」
    # （实测 2 条，见 reference-lock:616/619）。按包内路径写的引用由 `_lines_upstream` 的
    # 前缀折叠去接 vendored 副本，那条没有歧义。
    return []


def _resolves_upstream(cited: str, start: int, stop: int, tokens: list[str]) -> tuple[list[str], str] | str | None:
    """返回 (行, 说明基准) / 「上游多处同名:候选…」 / None。"""
    cands = _upstream_by_suffix(cited)
    if not cands:
        return None
    if len(cands) == 1:
        root, path, lines = cands[0]
        return lines, f"{_basis_label(root)} {UPSTREAM_COMMIT[:7]}（按 {path} 匹配）"
    good = [(root, path, lines) for root, path, lines in cands
            if any(_definition_pattern(token).search(row)
                   for token in tokens for row in lines[max(0, start - 13):stop + 12])]
    if len(good) == 1:
        root, path, lines = good[0]
        return lines, f"{_basis_label(root)} {UPSTREAM_COMMIT[:7]}（唯一对得上的一份：{path}）"
    return "上游多处同名:" + ",".join(path for _root, path, _lines in cands[:4])


def _basis_label(root: Path | None) -> str:
    """这一格的字节是从哪一棵树读的 —— 印出来，别让 vendored 副本冒充上游整包。"""
    return "仓库内 vendored 副本" if root == VENDORED_UPSTREAM else "上游整包"


def _upstream_tree_present() -> bool:
    return any(root.is_dir() for root in UPSTREAM_CANDIDATES)


def _local_candidates(cited: str) -> list[str]:
    """文档里可能写全路径、只写文件名，或者少写一层 `backend/`。"""
    name = Path(cited).name
    out = [cited]
    for root in ("backend", "tests", "scripts", "mcp_server", "frontend/src", "docs/reference"):
        out.append(f"{root}/{name}")
    return list(dict.fromkeys(out))


def resolve(cited: str) -> Path | None:
    """把文档里写的路径折成仓库里的真实路径（允许只写文件名，或前缀重复）。"""
    candidates = [REPO / cited, REPO / "backend" / Path(cited).name]
    if cited.startswith("backend/"):
        candidates.append(REPO / cited.removeprefix("backend/"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    name = Path(cited).name
    if "/" in cited:
        # 带目录的引用不能按裸名兜底：`session/types.ts` 折到本地那份同名 `types.ts` 上，
        # 就会把一条正确的上游行号量成「越界」（§33 的头号缺陷）。
        return None
    # 只写文件名的引用（`runner.py:238`）先看代码目录，再看上游参考树；文档/fixture 里的同名
    # 文件不算，否则一次 rglob 就把整棵 vault 走一遍。
    for root in ("backend", "tests", "scripts", "mcp_server", "frontend/src", "plugins",
                 "docs/reference", "docs/implementation"):
        matches = sorted((REPO / root).rglob(name))
        if len(matches) == 1:
            return matches[0]
    return None


def _ts_like(cited: str) -> bool:
    """TS/TSX 与包清单：这批文档里它们指上游整包是常态（本工程自己的前端清单会带目录写）。"""
    return Path(cited).suffix in {".ts", ".tsx", ".js", ".jsx"} or Path(cited).name == "package.json"


def _is_upstream_shaped(cited: str) -> bool:
    """那是上游整包内部的形状，本地只 vendored 了少数几个文件：带目录的 TS、包清单（裸写的
    `package.json` 在这批文档里一律指上游包 —— 本工程那份叫 `frontend/package.json`），
    以及 `agent/`、`packages/` 打头的仓库根配置。"""
    if cited == "package.json" or cited.startswith(("agent/", "packages/")):
        return True
    if "/" not in cited and Path(cited).suffix in {".json", ".ts", ".tsx", ".js", ".jsx", ".toml",
                                                   ".yaml", ".yml"}:
        # 裸写的配置文件名在这批文档里都是上游包的那一份（`tsconfig.build.json:2`、
        # `vitest.config.ts:5`）—— 本工程自己的会带目录写。少了这一支，上游树不在的机器上
        # 它们会掉到「文件不存在」，把一道本该 0 缺陷的门弄红（本轮接 CI 时实测）。
        return True
    return "/" in cited and (cited.endswith((".ts", ".tsx")) or Path(cited).name.endswith(".json"))


def _tokens_by_anchor(text: str, spots: list[tuple[int, int, str, int, int | None]]) -> list[set[str]]:
    """把一行的反引号标识符分给**离它最近**的那个位置声明。

    表格里的写法有两种邻居关系：`file.py:123` 的 `foo`（符号在后）与
    `| \\`foo\\` | \\`file.py:123\\` |`（符号在前）。整行取标识符会让一格的符号被另一格
    的锚点背上（「retries 的定义在 :741」被算到同一行另一头的 `:20` 头上），按字符距离
    归给最近的那个就不会；等距时归给**前面**那个，因为「`file.py:123` 的 foo」更常见。
    """
    buckets: list[set[str]] = [set() for _ in spots]
    for match in IDENT_RE.finditer(text):
        token = match.group(1)
        if token in STOPWORDS:
            continue
        center = (match.start() + match.end()) / 2
        best, best_gap = None, None
        for index, (start, end, *_rest) in enumerate(spots):
            gap = min(abs(center - start), abs(center - end))
            if best_gap is None or gap < best_gap:
                best, best_gap = index, gap
        if best is not None:
            buckets[best].add(token)
    return buckets


_IMPORT_START_RE = re.compile(r"^\s*(?:import|export)\b")
_IMPORT_END_RE = re.compile(r"\bfrom\b|;")


def _registration_sites(lines: list[str], token: str) -> list[int]:
    """`import` / `export` 语句里出现这个名字的行号 —— barrel 清单那一档量的是这个。

    语句边界靠「起于 import/export、止于带 `from` 或 `;` 的那一行」认，所以多行
    `export type {` 块里每一行各归各行：整块放行会让「指错行」全绿。
    """
    mention = re.compile(rf"\b{re.escape(token)}\b")
    sites: list[int] = []
    inside = False
    for index, line in enumerate(lines):
        if not inside:
            inside = bool(_IMPORT_START_RE.match(line))
        if not inside:
            continue
        if mention.search(line):
            sites.append(index + 1)
        if _IMPORT_END_RE.search(line) or not line.strip():
            inside = False
    return sites


def _definition_pattern(token: str) -> re.Pattern[str]:
    """「这个名字在这份文件里被定义」的七种形状。`_verdict` 与 scan 的两遍归属共用它，
    免得两份规则各自漂移。"""
    return re.compile(
        rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(token)}\b"
        rf"|^\s*{re.escape(token)}\s*[:=]"
        rf"|\b(?:export\s+)?(?:async\s+)?function\s+{re.escape(token)}\b"
        rf"|\b(?:const|let|var)\s+{re.escape(token)}\s*="
        rf"|^\s*(?:export\s+)?(?:interface|type)\s+{re.escape(token)}\b"
        # `export class Agent {` / `export abstract class …`：第一臂锚在行首（那是 Python 的形状），
        # TS 的类带 `export` 前缀就落不进去 —— #58 量出来的，症状是「符号不存在」的假红。
        rf"|^\s*export\s+(?:default\s+)?(?:abstract\s+|declare\s+)?class\s+{re.escape(token)}\b"
        # JSON / TOML 的键就是它的「定义」，否则 `package.json:6` 那一格永远无从判断。
        rf"|^\s*[\"']{re.escape(token)}[\"']\s*:"
    )


def _source_lines(cited: str, basis: str | None, rev: str | None) -> list[str] | None:
    """按这一格该用的那棵树取内容；取不到返回 None（调用方给不出证据就不判红）。"""
    if _is_upstream_shaped(cited):
        found = _lines_upstream(cited)
        return found[0] if found else None
    use = rev or (None if cited.endswith(".md") else basis)
    if use:
        found = _lines_at_commit(use, cited)
        return found[0] if found else None
    path = resolve(cited)
    return path.read_text(encoding="utf-8", errors="replace").splitlines() if path else None


_COMMENT_ONLY_RE = re.compile(r"^\s*(?:#|//|/\*|\*(?:\s|$))")


_NO_INFO_RE = re.compile(r"[\s)\]}<>,.~`'\"#!*/;:=_-]*")


def _row_has_information(region: str) -> bool:
    """被引区间里到底有没有可读的东西。

    §48 就把这条瞎点写在纸上过：「引到一个空行同样只判无从判断，所以行号差一的错在门里是
    看不见的」。第五十三次真去量：690 格里 28 格落在空行或纯符号行，另有 **5 格拿到了 OK**
    —— 因为「行内含名」与「调用处」那两档看的是**文档自己那一行**有没有写标识符，
    从不问被指的那一行有没有内容。一条指着空行的引用比一条不可核的引用更坏：它冒充已验。
    判据只写这一份，`_verdict` 与 `_cause_of` 共用 —— 成因分类不许用第二套标准。
    """
    return bool(region.strip()) and not _NO_INFO_RE.fullmatch(region)


def _is_comment_line(line: str) -> bool:
    """整行只是注释：Python 的 `#`、TS/JS 的 `//`、块注释的起 `/*` 与 `*` 续行。

    只认**行首**就是注释标记的行 —— `x = foo()  # 顺带提一句 foo` 是代码行，那一行的调用是真的。
    收紧的对象是「一整句散文里出现过这个名字」，它可以离真正的调用四十行。
    `*` 那一支要求后面跟空白或行尾：TS 类体里的生成器方法写成 `*gen() {`，那不是注释。
    """
    return bool(_COMMENT_ONLY_RE.match(line))


def _verdict(lines: list[str], start: int, stop: int, tokens: list[str], own: list[str],
             where: str, basis: str) -> tuple[str, str]:
    if start > len(lines):
        return "越界", f"{where} 只有 {len(lines)} 行，引用了 {start}-{stop}（{basis}）"
    checked: list[str] = []
    drifted: list[str] = []
    for token in tokens:
        # 只有「在目标文件里真的是个定义」的词才拿来判漂移，否则 `README`、`detail` 这类
        # 反引号里的普通词会造出一堆假红。
        definition = _definition_pattern(token)
        hits = [i + 1 for i, line in enumerate(lines) if definition.search(line)]
        if not hits:
            # 不是定义不等于没法验：移植清单里 909 格指的是「这个名字从哪行进来的」。
            # 但注册位**只作正面证据** —— 一条 import 语句里挂着几十个名字，谁都不是那格的
            # 主语；拿它当反面证据造出的是假红（本轮实测：108 条，见 §39）。
            # 但「既不是定义也不在注册位」仍然不等于「看不出来」：调用行、上游的语句行、旧树里的
            # 使用行都是这个形状。名字就在**被引的那一行/区间之内**出现，是「位置写对了」的一等
            # 证据 —— 它不声称这里是定义，所以档位写在标签里；而且只收归属到本锚点的符号，
            # 别人家的符号凑在同一行不算（它救了哪一档多少格由本脚本自己印：见「OK 里的证据档位」那一行）。
            sites = _registration_sites(lines, token)
            if any(start <= site <= stop for site in sites):
                checked.append(f"{token}(注册位)")
            elif token in own and any(re.search(rf"\b{re.escape(token)}\b", line) for line in lines[start - 1:stop]):
                checked.append(f"{token}(行内含名)")
            continue
        if any(start - 12 <= hit <= stop + 12 for hit in hits):
            checked.append(f"{token}(定义位)")  # 四档证据都要落名字，否则「靠哪一档过的」看不出来
            continue
        # 引用点也可能是**调用处**（「output = _final_text(...) 在 runner.py:357」），
        # 那附近出现这个名字就是引对了；只有名字整段都不在、定义却在别处，才叫行号漂了。
        # 但「附近有一行注释提到它」不算：那一档声称的是**代码形状**，而注释是散文 ——
        # 一句「这里以前用过 foo」可以离真正的调用四十行，还能把一条写错的行号判成绿（§50 量到的洞）。
        mention = re.compile(rf"\b{re.escape(token)}\b")
        window = range(max(0, start - 13), min(len(lines), stop + 13))
        if any(mention.search(lines[i]) for i in window if not _is_comment_line(lines[i])):
            checked.append(f"{token}(调用处)")
            continue
        # 「它的定义在别处」这句话只有在这个名字全文件基本只定义一次时才成立：
        # `requires_approval` 在 `agent_tools.py` 里有 29 处定义，用它判行号是诬陷。
        # 这种名字不作反面证据（正面证据在上面那步已经收进来了），否则判据不可靠。
        if len(hits) > 2:
            continue
        drifted.append(f"{token} 的定义在 :{hits[0]}{'' if len(hits) == 1 else f'（共 {len(hits)} 处）'}")
    # 「这一格指错了行」这句话只有归属到本锚点的符号才配说；同行的另一个符号若真的落在本锚点附近，
    # 上面那步已经把它当成 OK 证据收了进来（位置对了就是对了，不管它写在哪一格）。
    drifted = [line for line in drifted if re.split(r" 的(?:定义|导入/导出位)在", line)[0] in own]
    if drifted:
        return "行号已漂移", f"{where}:{start}-{stop} ← {'；'.join(drifted)}（{basis}）"
    if checked:  # 这里不该再加「被引行没有信息」的守卫：见 tests 里 MX102 那笔账（这一档结构上到不了空行）
        return "OK", f"{where}:{start}-{stop} 含 {'、'.join(checked[:3])}（{basis}）"
    return "无从判断", (f"{where}:{start}-{stop} 附近无可识别标识符"
                f"（既非定义位、也不在导入/导出注册行、名字也不在被引那一行内）（{basis}）")


def _tree_for(cited_file: str, start: int, end: int | None, tokens: list[str], basis: str | None,
              per_cite_basis: str | None, at: str) -> tuple[list[str] | None, str, str]:
    """按这一格该用的那棵树取内容：行号引用与符号引用**必须**走同一条取树路径。

    分两家写的代价很具体 —— 一条 `path#sym` 若不会吃「文档声明的基准」或「按后缀折回上游整包」，
    它在本该成立的那棵树里会被报成「文件不存在」，那我就只能为了过门把引用改坏。
    返回 (行, 相对路径 / 终态, 基准说明 / 终态说明)；取不到内容时第一格是 None。
    """
    if cited_file.endswith(".md"):
        # 文档引文档：基准那一格声明的是「本文讲的是哪棵代码树」，不是别篇文档的位置。
        basis = None
    use_basis = per_cite_basis or basis
    if use_basis:
        if not _commit_present(REPO, use_basis):
            # 「这棵 clone 里没有那个提交」与「那份文件不在那棵树里」是两件不同的事，混起来的代价很具体：
            # CI 的默认浅克隆里，221 格好端端的引用会被读成「文件不存在」并以退出码 1 失败，
            # 于是下一次有人会去把**对的**引用改坏（评审 astra 2026-09-24 第 2 条）。
            return None, "基准不可读", (f"{cited_file}{at}（基准 {use_basis[:7]} 不在这棵 clone 里 —— "
                                       f"浅克隆？这一步需要 fetch-depth: 0；这一格按环境没法判，不算文档缺陷）")
        source = _lines_at_commit(use_basis, cited_file)
        if source is None:
            return None, "文件不存在", f"{cited_file}{at}（基准 {use_basis[:7]} 的那棵树里没有这份文件）"
        lines, basis_note = source
        return lines, cited_file, basis_note
    # 取树的顺序：**本地精确路径 → 上游整包 / 仓库内 vendored 副本（含按后缀折）→ 「这里读不到上游字节」
    # 才降级 → 本地裸名**。顺序颠倒过两次，两次的代价都实测过：
    # * 写全的本地路径先被上游路由接管 → 「上游未 vendored」，我自己补的引用自己验不了
    #   （`docs/reference/pi-0.86.1/upstream/...types.ts:55` 那一格）。
    # * 上游的包内相对路径被本地同名文件顶掉 → §33 那条「越界」假红。
    exact = REPO / cited_file
    bare = "/" not in cited_file
    if exact.is_file() and not bare:
        return exact.read_text(encoding="utf-8", errors="replace").splitlines(), _rel(exact), "工作树"
    # 裸名先当上游看，再看本地同名：这批文档里 `package.json:6`、`session/types.ts:473` 写的都是
    # 上游整包（本工程自己的清单会带目录写），而 `agentStream.ts` 这种上游没有的会落到下面那格。
    upstream = _lines_upstream(cited_file)
    if upstream is None:
        upstream = _resolves_upstream(cited_file, start, end or start, tokens)
    if isinstance(upstream, str):
        return None, "上游多处同名", f"{cited_file}{at}（commit 里按后缀命中多份：{upstream.split(':', 1)[1]}）"
    if upstream is not None:
        lines, basis_note = upstream
        return lines, cited_file, basis_note
    if _is_upstream_shaped(cited_file) and not _upstream_tree_present() and not _readable_locally(cited_file):
        # 上游参考树不在（CI、别人的机器、任何没有 <UPSTREAM> 的地方），vendored 副本里
        # 也没有这一份，本地又折不出同名文件 —— 这一格**没法判**，只能落「不可核对」这一档。
        # 不许折到本地同名文件上：仓库根自己就有一份 5 行的 package.json（npm workspaces 那层），
        # 于是 `package.json:6` 会在 CI 第一趟报「越界」、`agent/tsconfig.build.json:2` 报
        # 「文件不存在」，而那 15 格里没有一条是记录写错（本轮接 CI 时实测出来的）。
        # 但「本地折得出同名」不能省：`agentStream.ts` 是**本工程** `frontend/src/domain/` 那个文件，
        # 上游整包与 vendored 里都没有它，一律降级就把一格本来验得出的引用说成了判不了（CI 实测）。
        return None, "上游不可核对", f"{cited_file}{at}（上游参考树不在，这一格按定义没法核对）"
    if exact.is_file():
        return exact.read_text(encoding="utf-8", errors="replace").splitlines(), _rel(exact), "工作树"
    if bare:
        local = resolve(cited_file)
        if local is not None and local.is_file():
            return local.read_text(encoding="utf-8", errors="replace").splitlines(), _rel(local), "工作树"
    if _ts_like(cited_file):
        if not _upstream_tree_present():
            return None, "上游不可核对", f"{cited_file}{at}（上游参考树不在，没量过）"
        return None, "上游未 vendored", f"{cited_file}{at}"
    return None, "文件不存在", f"{cited_file}{at}"


def _readable_locally(cited: str) -> bool:
    """这份引用能不能在**本机读到的本工程代码**里落到一个真实文件上（不含上游整包）。

    两条排除各挡一个诱饵，两个诱饵都实测过：
    * `resolve()` 第一条候选就是仓库根同名文件 —— 根上那份 5 行的 `package.json`（npm
      workspaces 那层）会让 `package.json:6` 从「不可核对」变成一条假的「越界」。
    * `docs/**` 里的是**别的仓库**的字节样本：裸写的 `types.ts` 折到 vendored 那一份上，
      等于拿 11 份样本冒充整包里的唯一同名文件，而整包 `types.ts` 有好几份 —— 量出来是
      两条假的「行号已漂移」（reference-lock:616/619）。
    """
    if "/" in cited:
        return (REPO / cited).is_file()
    local = resolve(cited)
    if local is None or not local.is_file():
        return False
    # 用 Path 比，不用字符串：Windows 上 `_rel()` 给的是反斜杠，`startswith("docs/")` 在那儿
    # 永远为假 —— 这条排除会在作者的机器上生效、在 CI/Windows 上静默失效。
    return local != REPO / cited and REPO / "docs" not in local.parents


def check_line(tokens: list[str], own: list[str], cited_file: str, start: int, end: int | None,
               basis: str | None = None, per_cite_basis: str | None = None) -> tuple[str, str]:
    """行号引用那一套。状态 ∈ OK / 文件不存在 / 上游未 vendored / 上游不可核对 / 上游多处同名 /
    越界 / 行号已漂移 / 无从判断。"""
    stop = end or start
    lines, where, basis_note = _tree_for(cited_file, start, end, tokens, basis, per_cite_basis, f":{start}")
    if lines is None:
        return where, basis_note
    return _verdict(lines, start, stop, tokens, own, where, basis_note)


def check_symbol(symbol: str, cited_file: str, occ: int | None, basis: str | None,
                 per_cite_basis: str | None) -> tuple[str, str]:
    """`path#symbol`：现算这个名字在**该用的那棵树**里的第几行，并把行号印出来给人核对。

    为什么要单独一种语法：进度记录里对 `scripts/p10_engine_contract_probe.py` 的函数引用连着
    三轮被我自己新写的代码顶偏（那个文件每轮在头部加几十行），而每次「修锚点」改的都是**记录**
    —— 记录不该带「行号」这个会烂的维度。代价是符号名只在唯一时才有意义，于是两条硬规则：

    * 查不到定义 = 缺陷。不许退成「无从判断」，否则这条引用等于白写，门照样绿。
    * 多处定义 = 缺陷，要求写 `#symbol:N` 点名第几处 —— `:N` 用的是**出现次序**而不是行号，
      否则只是把会烂的那个数字换了个写法。
    * 全文件查不到定义时，**唯一**的 import/export 再导出位也算验过，但档位写作 `符号注册位`：
      与行号引用那一档同一条边界（注册位只作正面证据，绝不拿来定罪），所以「查不到」仍然是缺陷。
    """
    at = f" 里的 {symbol}" + (f":{occ}" if occ else "")
    lines, where, basis_note = _tree_for(cited_file, 1, None, [symbol], basis, per_cite_basis, at)
    if lines is None:
        return where, basis_note
    hits = [i + 1 for i, row in enumerate(lines) if _definition_pattern(symbol).search(row)]
    tier = "符号位"
    what = "定义"
    if not hits:
        # 只看定义会漏掉 barrel：`index.ts` 的 `export type { … }` 块里名字不是被定义的，是被
        # 再导出的，而移植清单大量一格问的正是「这个名字从哪行进来」。与行号引用那一档同一条
        # 边界（MX40/MX41 守着）：注册位**只作正面证据**，全文件查不到仍然是缺陷，不降级放行。
        hits = _registration_sites(lines, symbol)
        tier, what = "符号注册位", "再导出/导入位"
    listed = "、".join(str(hit) for hit in hits[:6])
    if not hits:
        return "符号不存在", f"{where}{at} 在这份文件里找不到定义（{basis_note}）"
    if occ:
        if occ > len(hits):
            return "符号不存在", (f"{where}{at}：这个名字只有 {len(hits)} 处{what}（第 {listed} 行），"
                             f"没有第 {occ} 处（{basis_note}）")
        return "OK", (f"{where}{at}({tier}) 第 {occ} 处{what}，现在在第 {hits[occ - 1]} 行"
                      f"（{basis_note}）")
    if len(hits) > 1:
        return "符号多处定义", (f"{where}{at} 有 {len(hits)} 处{what}（第 {listed} 行），"
                           f"写成 {cited_file}{at}:N 点名要第几处（{basis_note}）")
    return "OK", f"{where}{at}({tier}) 现在在第 {hits[0]} 行（{basis_note}）"


def _locations(text: str) -> list["Spot"]:
    """一行里所有「位置声明」：`path.ext:NNN[-MMM]`、沿用前一个文件名的续写 `/NNN`，
    以及符号声明 `path.ext#symbol`（可带 `:N` 点第几处定义）。

    返回按字符起点排序的 Spot。续写挂在前一个文件名上 —— 文档就是这么写的。
    """
    found: list[Spot] = []
    for match in ANCHOR_RE.finditer(text):
        cited, span = match.group("file"), (match.start(), match.end())
        if cited.startswith("."):
            # 花括号简写 `compaction/{a,b,utils}.ts:1`：`ANCHOR_RE` 只能吃到 `.ts`，往回看把它
            # 展开成逐格 —— 每一格各自要过同一套判定，不是「读不懂就放行」。
            brace = BRACE_RE.search(text[:span[0]])
            if brace:
                prefix, names = brace.group("dir"), [n.strip() for n in brace.group("names").split(",")]
                for name in names:
                    if name:
                        found.append(Spot(*span, f"{prefix}{name}{cited}", int(match.group("start")),
                                          int(match.group("end")) if match.group("end") else None,
                                          match.group("rev")))
                continue
        found.append(Spot(*span, cited, int(match.group("start")),
                          int(match.group("end")) if match.group("end") else None, match.group("rev")))
    # 续写只在「紧跟在某个位置声明后面」时才认，否则 `第 3:20 到 3:40 段` 这种普通文字会被读成锚点。
    # 走链时必须**跟着偏移走**：`main.py:3006/3018/3143` 的第三段如果仍按第一个锚点的末尾算坐标，
    # 它的字符区间就会落到前一格里面去，而 `_tokens_by_anchor` 正是按字符距离归属主语的 ——
    # 那样主语会被错格认领。（这个偏移 bug 在本轮之前就在，只是斜杠链最多两处时看不出来。）
    extra: list[Spot] = []
    for spot in found:
        if spot.line is None:
            continue
        at = spot.end
        while True:
            cont = TRAILING_RE.match(text[at:])
            if not cont:
                break
            extra.append(Spot(at + cont.start(), at + cont.end(), spot.cited, int(cont.group("start")),
                              int(cont.group("end")) if cont.group("end") else None, spot.rev))
            at = at + cont.end()
    for match in SYMBOL_RE.finditer(text):
        found.append(Spot(match.start(), match.end(), match.group("file"), None, None,
                          match.group("rev"), match.group("symbol"),
                          int(match.group("occ")) if match.group("occ") else None))
    return sorted(found + extra)


def _cause_of(cited: str, basis: str | None, rev: str | None, start: int, stop: int,
              own: list[str], tokens: list[str]) -> str:
    """给「无从判断」那一档一个**成因**：各桶之和必须等于无从判断的总数。

    为什么要它：这一档不是缺陷，所以门永远绿；而我另写脚本分过两次桶，两次都用错了
    解析路径（没复用「按后缀折回 vendored 上游」那条），四桶加总只有 614 格，对不上 691 ——
    分类器错了比不分更坏。成因必须由尺子自己算：同一套 `_source_lines`、同一套符号归属。
    归属要一起用是有原因的：第四档「行内含名」只收**归属到本锚点**的名字，所以拿整行的名字
    去问「名字不是明明在这一行吗」会造出一批假的「规则自相矛盾」格（实测 29 格全是这么来的）。
    """
    if not tokens:
        return "本行没有可归属的标识符（裸 :NNN / 只写文件名 / 散文）"
    # 取树必须走判据那一条 `_tree_for`，不是 `_source_lines`：后者少了「裸写的上游文件名
    # 按 packages/…/src/… 折回去」那一层，于是 `agent-loop.ts:767` 这种判据读得到的引用
    # 会被成因说成「未 vendored / 路径写错」。第五十四次的 RED 用例钉的就是这一句。
    probe = _tree_for(cited, start, stop, tokens, basis, rev, "")
    if probe[0] is None:
        if probe[1] == "基准不可读":
            return "基准提交不在这棵 clone 里（浅克隆/未 fetch 历史：环境没法判，不是记录写错）"
        return "目标取不到内容（未 vendored 的上游路径或路径写错）"
    source = probe[0]
    if start <= len(source) and not _row_has_information(" ".join(source[start - 1:stop])):
        return "被引那一行没有信息（空行或只剩收尾符号）—— 行号要指到有内容的那一行"
    own_rx = [re.compile(rf"\b{re.escape(tk)}\b") for tk in own]
    if any(rx.search(line) for rx in own_rx for line in source[start - 1:stop]):
        return "主语就在被引区间内却判不可核（成因与判据读的不是同一件事，要查）"
    if own and any(rx.search(line) for rx in own_rx for line in source):
        return "名字在文件里、却不在被引那一行/区间内（要人判：真过期 or 引的是相关段落）"
    if not own:
        return "整行的标识符都被同一行的别一格认领了（这一格没有自己的主语）"
    return "名字整份文件都不出现（引错文件 / 已改名 / 句子在陈述「不存在」）"""


def scan(doc: Path, with_cause: bool = False) -> list[tuple]:
    """扫一份文档的每条 `path:line`。默认四元组（状态、说明、行号、上下文）；
    `with_cause=True` 多带一格成因，只在状态是「无从判断」时有值。"""
    rows: list[tuple] = []
    body = doc.read_text(encoding="utf-8", errors="replace")
    head = "\n".join(body.splitlines()[:BASIS_LOOK_AHEAD_LINES])
    declared = BASIS_RE.search(head)
    basis = declared.group(1) if declared else None
    for lineno, text in enumerate(body.splitlines(), start=1):
        spots = _locations(text)
        if not spots:
            continue
        own_per_anchor = _tokens_by_anchor(text, spots)
        symbol_subjects = {spot.symbol for spot in spots if spot.symbol}
        # 符号声明自带主语：`x.py#compare` 那个 `compare` 归它自己，既不给同一行的行号当证据，
        # 也不给同一行的行号定罪（下面那格 `convicting` 里显式扣掉）。
        all_tokens = sorted({token for bucket in own_per_anchor for token in bucket} | symbol_subjects)
        # 两遍：先问「这一行的哪个位置声明真的对上了这个名字」。对上了的名字不能再拿去做别一格的
        # 反面证据 —— `convertToLlm` 在 `types.ts:185` 对得上，凭什么说同一行另一头的 `:333` 引错了。
        # 少了这一遍，一行多锚点多符号的表格行会成片假红。
        satisfied: set[str] = set()
        for spot in spots:
            if spot.line is None:
                continue  # 符号声明本身就是「按定义解析」，不参与「谁验证了谁」
            source = _source_lines(spot.cited, basis, spot.rev)
            if source is None:
                continue
            span_start, span_stop = spot.line, spot.upto or spot.line
            for token in all_tokens:
                search = _definition_pattern(token).search
                if any(span_start - 12 <= i + 1 <= span_stop + 12
                       for i, row in enumerate(source) if search(row)):
                    satisfied.add(token)
        for index, spot in enumerate(spots):
            cause = ""
            if spot.symbol:
                status, note = check_symbol(spot.symbol, spot.cited, spot.occ, basis, spot.rev)
            else:
                # 归属到本锚点、且没被别一格认领的符号才配判漂移；整行符号只作正面证据。
                convicting = [token for token in sorted(own_per_anchor[index])
                              if token not in satisfied and token not in symbol_subjects]
                status, note = check_line(all_tokens, convicting, spot.cited, spot.line, spot.upto,
                                          basis, per_cite_basis=spot.rev)
                # 用与判据同一份 `convicting`：成因和判决读的必须是同一件事。
                # 用整格归属集合时会冒出一格「名字就在这区间里却判不可核」—— 那是主语被同一行
                # 别一格认领走了，不是规则矛盾（实测 1 格，改完为 0 格）。
                if with_cause and status == "无从判断":
                    cause = _cause_of(spot.cited, basis, spot.rev, spot.line, spot.upto or spot.line,
                                      convicting, all_tokens)
            row = (status, note, lineno, text.strip()[:90])
            rows.append(row + (cause,) if with_cause else row)
    return rows


def main(argv: list[str]) -> int:
    # 输出里全是中文与非 ASCII 破折号，而 Windows 中文语言区的 stdout 默认是 GBK：一条「−」
    # 就能让门在打印第一行缺陷时 UnicodeEncodeError 崩掉，缺陷反而看不见。编码写死 utf-8。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    positional = [arg for arg in argv if not arg.startswith("--show-unverifiable")]
    docs = [REPO / arg for arg in positional] or [REPO / doc for doc in DEFAULT_DOCS]
    for doc in docs:
        if not doc.is_file():
            print(f"用法错误：文档不存在 {doc}", file=sys.stderr)
            return 2
    counts: dict[str, int] = {}
    bad: list[tuple[str, str, int, str, str]] = []
    for doc in docs:
        for status, note, lineno, context in scan(doc):
            counts[status] = counts.get(status, 0) + 1
            if status not in {"OK", "无从判断", "上游未 vendored", "上游不可核对", "上游多处同名",
                             "基准不可读"}:
                bad.append((status, f"{_rel(doc)}:{lineno}", note, "", context))
    order = ["OK", "无从判断", "上游未 vendored", "上游不可核对", "上游多处同名", "基准不可读",
           "行号已漂移", "越界", "文件不存在", "符号不存在", "符号多处定义"]
    print("锚点总数 " + str(sum(counts.values())) + "：" + "、".join(
        f"{key} {counts[key]}" for key in order if key in counts))
    # OK 不是一个数就完事：四档证据各占多少要能自己印出来。此前这些分布只存在于我临时写的
    # 脚本里，于是同一件事在三份记录里成了三个数（§49 的 42 / 36 / 43）。
    tiers = {}
    for doc in docs:
        for status, note, _lineno, _ctx in scan(doc):
            if status != "OK":
                continue
            for tag in ("符号位", "符号注册位", "定义位", "注册位", "调用处", "行内含名"):
                if f"({tag})" in note:
                    tiers[tag] = tiers.get(tag, 0) + 1
                    break
    show = next((arg for arg in argv if arg.startswith("--show-unverifiable")), None)
    if show:
        limit = int(show.split("=")[1]) if "=" in show else 12
        causes: dict[str, list[str]] = {}
        for doc in docs:
            for status, _note, lineno, context, cause in scan(doc, with_cause=True):
                if status == "无从判断":
                    causes.setdefault(cause, []).append(f"{_rel(doc)}:{lineno}")
        total = sum(len(v) for v in causes.values())
        print("无从判断的成因（必须与上面那一档的总数对得上）：" + str(total) + " 格")
        for cause, where in sorted(causes.items(), key=lambda kv: -len(kv[1])):
            print(f"  {len(where):5d}  {cause}")
            print(f"          样本：{'；'.join(where[:limit])}")
    if tiers:
        print("OK 里的证据档位：" + "、".join(
            f"{k} {tiers[k]}" for k in ("符号位", "符号注册位", "定义位", "注册位", "调用处", "行内含名") if k in tiers)
              + "（合计 " + str(sum(tiers.values())) + "；没落进任何档的旧记录按定义位算）")
    for status, where, note, _empty, context in bad:
        print(f"  [{status}] {where} → {note}\n            引用处：{context}")
    if counts.get("基准不可读"):
        # 浅克隆里每一格基准引用都会落到这一档。这时候既不能说门过（那些引用其实没被核过），
        # 也不能说记录有缺陷（记录是对的，是这棵 clone 答不了）—— 用另一个退出码并说清修法。
        print(f"环境阻塞：{counts['基准不可读']} 格的基准提交不在这棵 clone 里 —— 本次**没有**核过这些引用。"
              f"CI 请把 checkout 历史取全（`fetch-depth: 0`），本地别用 `--depth 1` 的 clone 跑这道门。",
              file=sys.stderr)
        return 2
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
