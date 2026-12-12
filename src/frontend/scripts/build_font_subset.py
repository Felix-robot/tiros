"""Rebuild the "Tiros Sans" web font (Noto Sans SC, variable weight, SIL OFL 1.1).

usage: python build_font_subset.py NotoSansSC[wght].ttf
needs: fonttools, brotli. Source font: github.com/google/fonts, ofl/notosanssc/.

Writes src/tiros/styles/fonts/tiros-sans-NN.woff2 and src/tiros/styles/fonts.css (run from frontend/).
Slices: first every character the UI uses (all text in src/tiros, plus ASCII), so a page of
app chrome loads only those files; then the rest of the 3,755 common characters (GB2312 level 1),
so most user-written text renders in the same font instead of mixing with the system font.
"""

import re
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
OUT_FONTS = ROOT / "src" / "tiros" / "styles" / "fonts"
OUT_CSS = ROOT / "src" / "tiros" / "styles" / "fonts.css"
SLICE = 300


def ui_chars() -> set[int]:
    chars: set[int] = set(range(0x20, 0x7F))
    for path in (ROOT / "src" / "tiros").rglob("*"):
        if path.suffix in {".ts", ".tsx", ".css"} and "vendor" not in path.parts:
            chars.update(ord(c) for c in path.read_text(encoding="utf-8") if ord(c) > 0x7F)
    chars.update(ord(c) for c in (ROOT / "index.html").read_text(encoding="utf-8") if ord(c) > 0x7F)
    return chars


def common_chars() -> set[int]:
    out: set[int] = set()
    for hi in range(0xB0, 0xD8):
        for lo in range(0xA1, 0xFF):
            try:
                out.add(ord(bytes([hi, lo]).decode("gb2312")))
            except UnicodeDecodeError:
                pass
    return out


def ranges(cps: list[int]) -> str:
    cps = sorted(cps)
    parts, start, prev = [], cps[0], cps[0]
    for cp in cps[1:] + [None]:
        if cp is not None and cp == prev + 1:
            prev = cp
            continue
        parts.append(f"U+{start:x}" if start == prev else f"U+{start:x}-{prev:x}")
        if cp is not None:
            start = prev = cp
    return ", ".join(parts)


def main() -> None:
    src = sys.argv[1]
    cmap = TTFont(src).getBestCmap()
    ui = sorted(cp for cp in ui_chars() if cp in cmap)
    rest = sorted(cp for cp in common_chars() - set(ui) if cp in cmap)
    slices = [ui[i : i + SLICE] for i in range(0, len(ui), SLICE)]
    slices += [rest[i : i + SLICE] for i in range(0, len(rest), SLICE)]
    for old in OUT_FONTS.glob("tiros-sans-*.woff2"):
        old.unlink()
    css = [
        "/* Noto Sans SC (SIL OFL 1.1), variable weight, built by frontend/scripts/build_font_subset.py:",
        "   the UI's own characters first, then the 3,755 common characters. Fallback for devices without",
        "   PingFang SC; the font stack lists PingFang SC first. */",
    ]
    total = 0
    for n, cps in enumerate(slices):
        name = f"tiros-sans-{n:02d}.woff2"
        opts = subset.Options()
        opts.flavor = "woff2"
        opts.layout_features = ["*"]
        opts.name_IDs = ["*"]
        opts.notdef_outline = True
        font = TTFont(src)
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=cps)
        sub.subset(font)
        font.flavor = "woff2"
        font.save(OUT_FONTS / name)
        total += (OUT_FONTS / name).stat().st_size
        css += [
            "@font-face {",
            '  font-family: "Tiros Sans";',
            "  font-style: normal;",
            "  font-weight: 100 900;",
            "  font-display: swap;",
            f'  src: url(./fonts/{name}) format("woff2");',
            f"  unicode-range: {ranges(cps)};",
            "}",
        ]
    OUT_CSS.write_text("\n".join(css) + "\n", encoding="utf-8")
    print(f"{len(ui)} UI chars, {len(rest)} more common chars, {len(slices)} files, {total // 1024} KiB")


if __name__ == "__main__":
    if not re.search(r"\.(ttf|otf)$", sys.argv[-1]):
        sys.exit(__doc__)
    main()
