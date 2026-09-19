#!/usr/bin/env python3
"""获取思源黑体并按 unicode-range 分包。

中文写作应用的正文包含不可预知的任意汉字，无法按 UI 文案子集化。
按 Unicode 区间切片后，浏览器只下载页面实际用到的区间。

存储约定（与 scripts/vendor_assets.py 一致）：
  源字体        frontend/vendor/source-han/   95MB，gitignored
  分包载荷      frontend/public/fonts/*.woff2 约 30MB，gitignored
  契约声明      frontend/src/design/fonts.css 提交进版本库
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent
VENDOR = FRONTEND / "vendor" / "source-han"
OUT_DIR = FRONTEND / "public" / "fonts"
CSS_PATH = FRONTEND / "src" / "design" / "fonts.css"

# Source Han Sans 2.005R，简体中文，含全部 7 个字重。
SOURCE_URL = "https://github.com/adobe-fonts/source-han-sans/releases/download/2.005R/09_SourceHanSansSC.zip"
# 首次运行前为空：脚本会下载、算出哈希、打印出来，然后要求你把它填回这里。
# 这是有意的两遍引导——先信任一次，之后每次都校验。
SOURCE_SHA256 = "ef7364f7ac2564be1ae9c1d74276de2653fe38b73449070398c4fc0b7e032ff1"

# 思源黑体简中的实际覆盖。
RANGES = [
    (0x0020, 0x007E),   # Basic Latin（中英混排的拉丁部分）
    (0x2000, 0x206F),   # General Punctuation（中文引号、省略号）
    (0x3000, 0x303F),   # CJK Symbols and Punctuation（、。「」）
    (0x3400, 0x4DBF),   # CJK Extension A
    (0x4E00, 0x9FFF),   # CJK Unified Ideographs（常用汉字主体）
    (0xF900, 0xFAFF),   # CJK Compatibility Ideographs
    (0xFF00, 0xFFEF),   # Halfwidth and Fullwidth Forms（全角标点）
]

SLICE_SIZE = 256
WEIGHTS = {
    "400": "SourceHanSansSC-Regular.otf",
    "500": "SourceHanSansSC-Medium.otf",
    "700": "SourceHanSansSC-Bold.otf",
}


def slices() -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for start, end in RANGES:
        cursor = start
        while cursor <= end:
            stop = min(cursor + SLICE_SIZE - 1, end)
            out.append((cursor, stop))
            cursor = stop + 1
    return out


def ensure_source() -> Path:
    """下载源字体并校验哈希；返回解压目录。"""
    VENDOR.mkdir(parents=True, exist_ok=True)
    archive = VENDOR / "09_SourceHanSansSC.zip"

    if not archive.exists():
        print(f"下载源字体（约 95MB）：{SOURCE_URL}")
        # 显式超时：连接或读取停滞时直接失败，而不是无声挂死。
        with urllib.request.urlopen(SOURCE_URL, timeout=120) as response:
            archive.write_bytes(response.read())

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if not SOURCE_SHA256:
        sys.exit(
            "SOURCE_SHA256 尚未固定。请把下面这行填入脚本后重跑：\n"
            f'SOURCE_SHA256 = "{digest}"'
        )
    if digest != SOURCE_SHA256:
        # 命名要删的文件：中断的下载会留下半个压缩包，而它的哈希每次都一样地不匹配，
        # 不给出恢复提示就会永远失败在同一个地方。
        sys.exit(
            f"源字体哈希不匹配。\n  期望 {SOURCE_SHA256}\n  实际 {digest}\n"
            f"压缩包可能已损坏或不完整，删除后重跑：\n  rm {archive}"
        )

    extracted = VENDOR / "extracted"
    if not extracted.exists():
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(extracted)
    return extracted


def find_otf(extracted: Path, name: str) -> Path:
    matches = list(extracted.rglob(name))
    if not matches:
        sys.exit(f"压缩包内找不到 {name}")
    return matches[0]


def build_face(weight: str, source: Path, low: int, high: int) -> str:
    target = OUT_DIR / f"cjk-{weight}-{low:04x}.woff2"
    subprocess.run(
        [
            sys.executable, "-m", "fontTools.subset", str(source),
            # fontTools 的 parse_unicodes 会先把 u/U/x/X 替换成空格再去切分，
            # 因此区间的右端不能再带 U+ 前缀（U+0020-U+007E 会切出空十六进制字段）。
            f"--unicodes=U+{low:04X}-{high:04X}",
            "--flavor=woff2",
            # 必须用 += 而不是 =：`=` 形式会**替换** fontTools 的默认 feature 集
            # （见 fontTools/subset/__init__.py 的 _layout_features_default），
            # 从而静默丢掉 locl。app.html 是 <html lang="zh-CN">，HarfBuzz 据此选中
            # hani/ZHS langsys，正是 locl 的用武之地：思源黑体的 locl 把 U+2014
            # 等标点换成居中的全角字形（advance 894 → 1000）。丢掉它，中文正文里的
            # —— 会短 106/1000 em 且偏低约 0.11 em，而 unicode-range 覆盖了
            # U+2000-206F，系统回退字体没有机会纠正。+= 保留默认集并追加。
            "--layout-features+=palt,vert,kern,liga",
            f"--output-file={target}",
        ],
        check=True,
    )
    # unicode-range 的区间右端同样不能带 U+ 前缀：CSS 语法里 <urange> 的第二种记法是
    # "U+<起点>-<终点>"，写 U+4E00-U+9FFF 会被整条 descriptor 判为非法而丢弃，
    # 于是每张 face 都退回默认的 U+0-10FFFF、覆盖全部码位，分包形同虚设：
    # 浏览器会把该字重的每一张 face 全部下载。必须写成 U+4E00-9FFF。
    return (
        f"@font-face {{\n"
        f'  font-family: "Source Han Sans SC";\n'
        f"  font-style: normal;\n"
        f"  font-weight: {weight};\n"
        f"  font-display: swap;\n"
        f'  src: url("/fonts/{target.name}") format("woff2");\n'
        f"  unicode-range: U+{low:04X}-{high:04X};\n"
        f"}}"
    )


def main() -> None:
    try:
        import fontTools  # noqa: F401
    except ImportError:
        sys.exit(
            "缺少 fonttools。请先运行：\n"
            "  .venv/bin/python -m pip install fonttools brotli\n"
            "（构建期工具，不是运行时依赖。）"
        )

    extracted = ensure_source()

    # 生成前清空 OUT_DIR：改动 SLICE_SIZE / RANGES 后，上一轮的切片会作为**孤儿分片**
    # 留在目录里。它们仍会被复制进 dist-app/，也会虚增下面的体积统计，把一次真实回归
    # 报成误报失败。载荷目录由本脚本独占（vendor_assets.py 只写 vendor/），整目录重建安全。
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for stale in OUT_DIR.glob("*.woff2"):
        stale.unlink()

    parts: list[str] = [
        "/* 由 scripts/fetch-cjk-font.py 生成，请勿手改。",
        "   源字体：思源黑体 Source Han Sans SC（SIL OFL 1.1）。",
        "",
        "   beautiful-ui 的 globals.css 把 --font-sans 指向 --font-inter，而该变量由",
        "   Next.js 的 next/font 注入。本项目没有该环节，变量未定义会导致整站静默",
        "   回落到系统字体，因此这里必须显式覆盖。思源黑体自带拉丁字形，",
        "   --font-sans 直接指向它即可覆盖中英混排。",
        "   --font-mono 使用系统等宽栈（系统字体不属于远程字体，符合约束）。",
        "",
        "   本文件是契约，进版本库；它所指向的 woff2 载荷不进版本库，",
        "   缺失时由 vite.app.config.mjs 的守卫直接报错，而不是静默无字体。 */",
        "",
        ":root {",
        '  --font-sans: "Source Han Sans SC", ui-sans-serif, system-ui, sans-serif;',
        '  --font-mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;',
        '  --font-cjk: "Source Han Sans SC", ui-sans-serif, system-ui, sans-serif;',
        "  /* globals.css 的 @theme inline 把 --font-sans/--font-mono 展开成对这两个变量的引用，",
        "     而它们原本由 Next.js 的 next/font 注入，本项目没有该环节。不定义它们，",
        "     .font-sans / .font-mono 这两个 utility 生成的声明会因引用未定义的 var() 而整体失效，",
        "     元素转而继承父级字体——.font-mono 会静默变成无衬线。 */",
        '  --font-inter: "Source Han Sans SC", ui-sans-serif, system-ui, sans-serif;',
        '  --font-mono-face: ui-monospace, "SF Mono", Menlo, Consolas, monospace;',
        "",
        "  /* 只覆盖 --font-sans 是不够的。globals.css 的 @theme inline 在构建期就把",
        "     --font-sans 展开成了 --default-font-family: var(--font-inter), ...，",
        "     而 preflight 给 html 定字体时读的正是 --default-font-family。",
        "     那个 --font-inter 由 next/font 注入、本项目没有，未定义的变量会让整条",
        "     font-family 在计算值阶段失效（等价于 inherit），浏览器于是回落到 UA 默认",
        "     字体栈。因此必须把这两个消费者变量一并接过来，覆盖才真正生效。",
        "     同一个原因也影响 code/kbd/samp/pre 的 --default-mono-font-family。 */",
        "  --default-font-family: var(--font-sans);",
        "  --default-mono-font-family: var(--font-mono);",
        "}",
        "",
    ]
    for weight, name in WEIGHTS.items():
        source = find_otf(extracted, name)
        for low, high in slices():
            parts.append(build_face(weight, source, low, high))

    # 体积与切片数全部**先**校验，最后才写 fonts.css：契约一旦写出，vite.app.config.mjs
    # 的守卫就会按它去核对载荷；失败退出前留下契约，等于留下一个自相矛盾的半成品状态。
    files = sorted(OUT_DIR.glob("*.woff2"))
    expected_slices = len(slices()) * len(WEIGHTS)
    if len(files) != expected_slices:
        sys.exit(
            f"分片数不符：期望 {len(slices())} × {len(WEIGHTS)} = {expected_slices}，"
            f"实际 {len(files)}。slices() 或 WEIGHTS 的覆盖已漂移。"
        )

    per_weight: dict[str, int] = {weight: 0 for weight in WEIGHTS}
    for path in files:
        # 文件名形如 cjk-<字重>-<区间起点>.woff2。
        per_weight[path.name.split("-")[1]] += path.stat().st_size
    total = sum(per_weight.values())

    print(f"生成 {len(files)} 个分片，合计 {total / 1024 / 1024:.2f} MB")
    print(f"单字重平均 {total / len(WEIGHTS) / 1024 / 1024:.2f} MB")

    # 这是仓库外载荷的总体积，不是运行时下载量——unicode-range 保证只取用到的分片。
    if total > 36 * 1024 * 1024:
        sys.exit("分包总量超出 36 MB，请削减字重档位或扩大 SLICE_SIZE。")

    # 同一阈值按字重再述一遍（3 × 12 MB = 36 MB，闸值不变）：总量检查漏得掉单字重回归，
    # 而余量已不足 10%，早一步报警更划算。
    for weight, size in per_weight.items():
        if size > 12 * 1024 * 1024:
            sys.exit(
                f"字重 {weight} 的分包体积 {size / 1024 / 1024:.2f} MB 超出单字重 12 MB 上限。"
            )

    CSS_PATH.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"体积校验通过，已写入契约 {CSS_PATH}")
    print("冷启动预算（外壳 + 典型章节）仍未自动化，见设计 §12.4。")


if __name__ == "__main__":
    main()
