"""提供スペース画像のフォント（仕様: 英数字 Libre Baskerville Bold・日本語 Noto Sans JP Bold／Black）。

置き場所は assets/fonts/（git には入れない。setup.bat が1回だけ Google Fonts から取ってくる。
`python -m stoppred fonts` でも取れる）。無いときは PC に入っているフォントで代わりに描く:
  1. config/control.toml [image] font_latin・font_jp・font_jp_black（自分で指定したファイル）
  2. assets/fonts/ の3つ
  3. PC に入れた Libre Baskerville・Noto Sans JP（Windows のフォントフォルダ・ユーザーのフォントフォルダ）
  4. 代わり: 英数字は Georgia Bold、日本語は游ゴシック Bold・メイリオ Bold など（見た目は少し変わる）
"""
from __future__ import annotations

import os
import re
import urllib.request
from pathlib import Path
from typing import Any

FONT_DIR = Path("assets") / "fonts"
FILES = {"latin": "LibreBaskerville-Bold.ttf", "jp": "NotoSansJP-Bold.ttf", "jp_black": "NotoSansJP-Black.ttf"}
# Google Fonts の配布ファイル（版が変わって取れなければ CSS から探し直す）
URLS = {
    "latin": "https://fonts.gstatic.com/s/librebaskerville/v24/kmKUZrc3Hgbbcjq75U4uslyuy4kn0olVQ-LglH6T17ujFgkSCQ.ttf",
    "jp": "https://fonts.gstatic.com/s/notosansjp/v57/-F6jfjtqLzI2JPCgQBnw7HFyzSD-AsregP8VFPYk75s.ttf",
    "jp_black": "https://fonts.gstatic.com/s/notosansjp/v57/-F6jfjtqLzI2JPCgQBnw7HFyzSD-AsregP8VFLgk75s.ttf",
}
CSS = {"latin": ("Libre+Baskerville", 700), "jp": ("Noto+Sans+JP", 700), "jp_black": ("Noto+Sans+JP", 900)}

_WIN = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
        Path(os.environ.get("LOCALAPPDATA", "~")).expanduser() / "Microsoft" / "Windows" / "Fonts"]
_INSTALLED = {
    "latin": ["LibreBaskerville-Bold.ttf", "LibreBaskerville-Bold.otf"],
    "jp": ["NotoSansJP-Bold.ttf", "NotoSansJP-Bold.otf", "NotoSansCJKjp-Bold.otf", "NotoSansCJK-Bold.ttc"],
    "jp_black": ["NotoSansJP-Black.ttf", "NotoSansJP-Black.otf", "NotoSansCJKjp-Black.otf", "NotoSansCJK-Black.ttc"],
}
_FALLBACK = {
    "latin": ["C:/Windows/Fonts/georgiab.ttf", "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
    "jp": ["C:/Windows/Fonts/YuGothB.ttc", "C:/Windows/Fonts/meiryob.ttc", "C:/Windows/Fonts/msgothic.ttc",
           "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
           "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"],
}
_FALLBACK["jp_black"] = ["C:/Windows/Fonts/YuGothB.ttc", "C:/Windows/Fonts/meiryob.ttc",
                         "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc"] + _FALLBACK["jp"]


def find(root: str | Path, role: str, cfg_image: dict[str, Any] | None = None) -> tuple[str, bool]:
    """(フォントのファイル, 仕様どおりのフォントか)。何も無ければ ("", False)。"""
    img = cfg_image or {}
    own = str(img.get(f"font_{role}") or (img.get("font") if role != "latin" else "") or "")
    if own and os.path.exists(own):
        return own, True
    p = Path(root) / FONT_DIR / FILES[role]
    if p.exists():
        return str(p), True
    for d in _WIN:
        for name in _INSTALLED[role]:
            if (d / name).exists():
                return str(d / name), True
    for name in _FALLBACK[role]:
        if os.path.exists(name):
            return name, False
    return "", False


def status(root: str | Path, cfg_image: dict[str, Any] | None = None) -> dict[str, tuple[str, bool]]:
    return {role: find(root, role, cfg_image) for role in FILES}


def _get(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (決まった https の URL だけ)
        return r.read()


def download(root: str | Path, *, timeout: float = 60.0, fetch=None) -> dict[str, str]:
    """assets/fonts/ に3つを取ってくる（あるものは取らない）。役目 → 結果（"ok"・"あり"・失敗の理由）。"""
    fetch = fetch or _get
    d = Path(root) / FONT_DIR
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for role, name in FILES.items():
        p = d / name
        if p.exists() and p.stat().st_size > 10000:
            out[role] = "あり"
            continue
        data, why = b"", ""
        for url in [URLS[role]] + [None]:
            try:
                if url is None:                         # 版が変わったときは CSS から今の URL を探す
                    fam, w = CSS[role]
                    css = fetch(f"https://fonts.googleapis.com/css2?family={fam}:wght@{w}", timeout).decode("utf-8")
                    m = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+\.ttf)\)", css)
                    if not m:
                        raise OSError("フォントの URL が見つからない")
                    url = m.group(1)
                data = fetch(url, timeout)
                if len(data) > 10000 and data[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                    break
                data, why = b"", "フォントのファイルではなかった"
            except Exception as e:  # noqa: BLE001
                why = f"{type(e).__name__}: {e}"
        if data:
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, p)
            out[role] = "ok"
        else:
            out[role] = why or "取れなかった"
    return out


__all__ = ["FILES", "FONT_DIR", "download", "find", "status"]
