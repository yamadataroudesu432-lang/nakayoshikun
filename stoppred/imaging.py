"""提供スペースの画像を PNG に書き出す（上昇・下落をまとめて1枚／別々の2枚／上昇だけ／下落だけ）。

  python -m stoppred image --date D [--strategy S] [--kind predict|judge] [--split both|separate|up|down]

列は config/control.toml の [image]（「設定」→「画像の列」）。出し方は [image] split:
  both      上昇と下落を1枚に（今までの提供スペースと同じ並び）
  separate  上昇だけの1枚と下落だけの1枚の2枚
  up / down 上昇だけ／下落だけ
書き出し先は out/<日付>/<パターン>/ の
  予想:       image_predict.png（both）・image_predict_up.png・image_predict_down.png
  答え合わせ: image_judge.png・image_judge_up.png・image_judge_down.png
[image] auto = true なら予想・答え合わせのたびに書く（writers/image.py。既定は切。押したときだけ書けば軽い）。

絵を描くのは Pillow（入っていなければ書かずに理由を返す）。読み込むのは描くときだけで、ふだんは読まない。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# 見た目の決まり（「提供スペース画像の作り方」仕様 2026/12/09。数字は画像の画素）
# ---------------------------------------------------------------------------
NAVY = (0x1F, 0x38, 0x64)
RED = (0xFF, 0x00, 0x00)
BLUE = (0x00, 0x00, 0xFF)
OUTER = (0x40, 0x40, 0x40)            # 外枠 4px
GRID = (0x80, 0x80, 0x80)             # 内側 2px
DIM = (0x6B, 0x6B, 0x6B)
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
MARK_COLOR = {"◎": "#C00000", "〇": "#006100", "☆": "#7030A0", "×": "#A6A6A6", "－": "#A6A6A6"}
PLUS, MINUS = "#C00000", "#0070C0"
FOOTNOTE = ["＊〇は予想が的中した場合を指します。◎は大引けの時点でストップ高、ストップ安になっていた銘柄に適用されます"
            "（場中に制限が解除されていても◎）。",
            "☆は場中に一時的にストップ高、ストップ安になり、制限が解除されたまま引けた銘柄です。"
            "制限が解除された場合には備考欄に解除された時間が記載されます。"]
SPLITS = {"both": "上昇と下落を1枚に", "separate": "上昇と下落を別々の2枚に", "up": "上昇だけ", "down": "下落だけ"}
DIRECTIONS = (("up", "上昇", RED), ("down", "下落", BLUE))

HEAD_H, ROW_H = 120, 62               # 見出し行・銘柄の行の高さ
OUTER_W, GRID_W = 4, 2
PAD = 16                              # 左寄せ・右寄せの余白
REMARK_SMALL = 24                     # 備考が1行に入らないとき、2行に分ける字の大きさ
NOTE_LH, NOTE_SIZE, NOTE_PAD = 56, 36, (18, 28, 20)   # 注釈: 行の高さ・文字・余白（上・左・下）
NOTE_H = OUTER_W + NOTE_PAD[0] + NOTE_LH * len(FOOTNOTE) + NOTE_PAD[2] + 2           # = 156
HEAD_SIZE, BLOCK_SIZE = 78, 62        # 見出し（Noto Black）・上昇／下落（Noto Black）
# 列 → (幅, 文字の種類 latin/jp/mix, 大きさ, 寄せ c/w/e)。ここに無い列は IMAGE_COLUMNS の幅の比から決める
COLUMN_STYLE = {
    "date": (302, "latin", 34, "c"),
    "direction": (196, "jp", BLOCK_SIZE, "c"),
    "code": (290, "latin", 40, "c"),
    "name": (744, "mix", 38, "w"),
    "base": (398, "latin", 40, "e"),
    "close": (402, "latin", 40, "e"),     # erume の9列（約 3,756px）と同じ幅になるように
    "mark": (200, "jp", 40, "c"),
    "return": (280, "latin", 36, "e"),
    "remark": (940, "mix", 32, "w"),
}
# erume が結果配信に使う9列の的中記録（日付／予想／コード／銘柄名／前日終値／当日終値／的中／騰落率／備考）。
# erume（scripts/import_images.py）は結果画像をこの大きさ（約 3,756×1,700、±6%）だけ受け付けるので、
# T_N_E の結果画像 <予想日>.png はいつもこの列で書く（画面の「画像の列」の設定とは別。out/ の画像は設定どおり）。
ERUME_JUDGE_COLUMNS = ["code", "name", "base", "close", "mark", "return", "remark"]
ERUME_JUDGE_FILE = "image_judge_erume.png"
ERUME_ROWS = 10          # erume の9列は上昇・下落とも10行。銘柄数が少ないときは空の行で埋めて大きさをそろえる
PX_PER_UNIT = 193                     # 銘柄名 3.85 → 744 と同じ比


# ---------------------------------------------------------------------------
# 見た目を変える（「設定」→「画像の文字と色」。config/control.toml の [image_style]）
# 何も書かなければ上の仕様どおり。書くのは変えた項目だけ（例 head_size = 70 / body_bg = "#FFF2CC"）。
# ---------------------------------------------------------------------------
STYLE_CELLS = {"head": "項目（見出し行）", "date": "日時", "direction": "上昇・下落", "body": "そのほかのセル"}
STYLE_DEFAULTS: dict[str, Any] = {
    "head_font": "", "head_size": HEAD_SIZE, "head_bg": "#1F3864", "head_fg": "#FFFFFF",
    "date_font": "", "date_size": 34, "date_bg": "#FFFFFF", "date_fg": "#000000",
    "direction_font": "", "direction_size": BLOCK_SIZE, "direction_bg_up": "#FF0000", "direction_bg_down": "#0000FF",
    "direction_fg": "#FFFFFF",
    "body_font": "", "body_size": 0, "body_bg": "#FFFFFF", "body_fg": "#000000",
}
# 文字の大きさの範囲（行の高さに収まる大きさまで）。body_size 0 = 列ごとの仕様の大きさ（32〜40）
STYLE_SIZE = {"head": (12, 110), "date": (12, 120), "direction": (12, 150), "body": (0, 56)}
# 仕様どおりのときに使うフォントの役目（空のとき）
STYLE_SPEC_FONT = {"head": "Noto Sans JP Black", "date": "Libre Baskerville Bold", "direction": "Noto Sans JP Black",
                   "body": "英数字 Libre・日本語 Noto Bold"}
_HEX = re.compile(r"^#?([0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})$")
FONT_EXT = (".ttf", ".otf", ".ttc")
# Windows に入っていることが多い日本語・英字のフォント（あるものだけ選べる。探すのはファイルがあるかだけで軽い）
WIN_FONTS = [("游ゴシック Bold", "YuGothB.ttc"), ("游ゴシック Medium", "YuGothM.ttc"), ("游明朝 Demibold", "yumindb.ttf"),
             ("メイリオ Bold", "meiryob.ttc"), ("メイリオ", "meiryo.ttc"), ("BIZ UDPゴシック Bold", "BIZ-UDGothicB.ttc"),
             ("BIZ UDPゴシック", "BIZ-UDGothicR.ttc"), ("BIZ UD明朝", "BIZ-UDMinchoM.ttc"), ("MS ゴシック", "msgothic.ttc"),
             ("UD デジタル 教科書体 B", "UDDigiKyokashoN-B.ttc"), ("Georgia Bold", "georgiab.ttf"),
             ("Arial Bold", "arialbd.ttf"), ("Segoe UI Bold", "segoeuib.ttf")]


def norm_color(v: Any, default: str) -> str:
    """"#abc"・"ABCDEF"・"#AbCdEf" → "#AABBCC" の形に。読めなければ default。"""
    m = _HEX.match(str(v or "").strip())
    if not m:
        return default
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h.upper()


def norm_style(raw: dict[str, Any] | None) -> dict[str, Any]:
    """[image_style]（変えた項目だけ）→ 全項目そろった見た目。読めない値は仕様どおりに戻す。"""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(STYLE_DEFAULTS)
    for k, d in STYLE_DEFAULTS.items():
        if k not in raw:
            continue
        v = raw[k]
        if k.endswith("_font"):
            out[k] = str(v or "").strip()
        elif k.endswith("_size"):
            lo, hi = STYLE_SIZE[k[:-5]]
            try:
                n = int(round(float(v)))
            except (TypeError, ValueError):
                continue
            out[k] = d if (n == 0 and lo > 0) else max(lo, min(hi, n))
        else:
            out[k] = norm_color(v, d)
    return out


def style_changes(style: dict[str, Any]) -> dict[str, Any]:
    """仕様と違う項目だけ（control.local.toml に書くもの）。"""
    full = norm_style(style)
    return {k: v for k, v in full.items() if v != STYLE_DEFAULTS[k]}


def font_choices(root: str | Path | None) -> list[tuple[str, str]]:
    """選べるフォント [(画面に出す名前, ファイル)]。assets/fonts/ にあるもの（足したものも）と、
    Windows に入っている決まったフォント。ファイルは assets/fonts の中なら root からの相対で返す。"""
    out: list[tuple[str, str]] = []
    from stoppred.fonts import FONT_DIR
    d = Path(root or ".") / FONT_DIR
    try:
        files = sorted(p for p in d.iterdir() if p.suffix.lower() in FONT_EXT and p.is_file())
    except OSError:
        files = []
    for p in files:
        out.append((f"{p.stem}（assets/fonts）", (FONT_DIR / p.name).as_posix()))
    wins = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for label, name in WIN_FONTS:
        if (wins / name).exists():
            out.append((label, str(wins / name)))
    return out


def font_file(root: str | Path | None, v: str) -> str:
    """設定のフォント（root からの相対でも）→ 実際のファイル。無ければ ""（仕様どおりで描く）。"""
    if not v:
        return ""
    p = Path(v)
    if not p.is_absolute():
        p = Path(root or ".") / p
    return str(p) if p.is_file() else ""


def column_style(key: str, ratio: float = 2.0, anchor: str = "w") -> tuple[int, str, int, str]:
    if key in COLUMN_STYLE:
        return COLUMN_STYLE[key]
    return int(round(ratio * PX_PER_UNIT)), "mix", 38, anchor


def blocks(split: str) -> list[list[str]]:
    """出し方 → 1枚ごとの方向の並び。"""
    return {"both": [["up", "down"]], "separate": [["up"], ["down"]], "up": [["up"]], "down": [["down"]]}.get(
        split, [["up", "down"]])


def file_name(kind: str, dirs: list[str]) -> str:
    return f"image_{kind}" + ("" if len(dirs) > 1 else f"_{dirs[0]}") + ".png"


def rows_of(body: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for key, direction in (("stop_high", "up"), ("stop_low", "down")):
        for r in body.get(key) or []:
            out.append({"direction": direction, **r})
    return out


# ---------------------------------------------------------------------------
# 表記のルール
# ---------------------------------------------------------------------------
def spec_name(r: dict[str, Any]) -> str:
    """全角の英数字と記号は半角に。参考銘柄は後ろに半角かっこで (参考)。"""
    import unicodedata
    name = unicodedata.normalize("NFKC", str(r.get("name") or "")).strip()
    if r.get("reference") and "(参考)" not in name:
        name += "(参考)"
    return name


def spec_price(v: Any) -> str:
    """3桁ごとにカンマ。端数があるときだけ小数1桁（6,920 ／ 1,234.5）。"""
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if f != f:
        return ""
    return f"{int(round(f)):,}" if abs(f - round(f)) < 1e-9 else f"{f:,.1f}"


def spec_return(v: Any) -> tuple[str, str]:
    """(+16.16% ／ -3.13% ／ 0.00%, 色)。色はプラス赤・マイナス青・0.00% は黒。"""
    try:
        f = round(float(v) * 100, 2)
    except (TypeError, ValueError):
        return ("", "black")
    if f != f:
        return ("", "black")
    if f == 0:
        return ("0.00%", "black")
    return (f"{f:+.2f}%", PLUS if f > 0 else MINUS)


def spec_remark(r: dict[str, Any]) -> str:
    """備考: ストップが解除された時刻（データにあればそれ）とニュースの内容（material）。
    ☆ で時刻が分からないときは「解除の時刻は未確認」と書く（推測で埋めない）。"""
    from stoppred.release_times import has_release
    own, news = (str(v).strip() if isinstance(v, str) else "" for v in (r.get("remark"), r.get("material")))
    if has_release(news):               # 解除時刻は答え合わせが material の前に入れてある（release_times.py）
        return "・".join(x for x in (own, news) if x)
    return "・".join(x for x in (own or ("解除の時刻は未確認" if r.get("mark") == "☆" else ""), news) if x)


def cell_values(r: dict[str, Any], judged: bool, keys: list[str]) -> list[tuple[str, str]]:
    """1行の (文字, 色)。keys は列の名前（control.IMAGE_COLUMNS。左端の date・direction を含む）。
    メイン画面の見本と画像の書き出しで同じものを使う。"""
    from stoppred.gui import state as S

    def signed(v: Any) -> str:
        try:
            f = round(float(v), 6)
        except (TypeError, ValueError):
            return "black"
        return PLUS if f > 0 else (MINUS if f < 0 else "black")

    out: list[tuple[str, str]] = []
    for k in keys:
        if k in ("date", "direction"):
            out.append(("", "black"))
        elif k == "code":
            out.append((str(r.get("code", "")), "black"))
        elif k == "name":
            out.append((spec_name(r), "black"))
        elif k == "base":
            prev = r.get("prev_close") if judged and r.get("prev_close") is not None else r.get("base")
            out.append((spec_price(prev), "black"))
        elif k in ("stop", "pts", "close", "high", "low"):
            out.append((spec_price(r.get(k)), "black"))
        elif k == "pts_value":
            out.append((S.fmt_man(r.get(k)), "black"))
        elif k == "r":
            out.append((S.fmt_num(r.get(k)), "black"))
        elif k == "hit_rate":
            out.append((S.fmt_pct(r.get(k), 0), "black"))
        elif k == "confidence_pct":                      # 予想信頼度（%）。古い predict.json は hit_rate から作る
            v = r.get("confidence_pct")
            if v is None and r.get("hit_rate") is not None:
                v = float(r["hit_rate"]) * 100
            out.append(("" if v is None else f"{float(v):.0f}%", "black"))
        elif k == "mark":
            mark = str(r.get("mark") or "")
            out.append((mark, MARK_COLOR.get(mark, "black")))
        elif k == "return":
            out.append(spec_return(r.get("return")))
        elif k == "pnl_100":
            v = r.get("pnl_100")
            try:
                txt = f"{float(v):+,.0f}"
            except (TypeError, ValueError):
                txt = ""
            out.append((txt, signed(v)))
        elif k == "remark":
            out.append((spec_remark(r), "black"))
        elif k.startswith("free"):
            out.append(("", "black"))
        else:
            v = r.get(k)
            out.append(("" if v is None else str(v), "black"))
    return out


# ---------------------------------------------------------------------------
# 描く
# ---------------------------------------------------------------------------
class Fonts:
    """役目（latin・jp・jp_black）と大きさごとのフォント。見つからなければ Pillow の既定。"""

    def __init__(self, root: str | Path | None, cfg_image: dict[str, Any] | None = None):
        from stoppred.fonts import find
        self.paths = {role: find(root or ".", role, cfg_image) for role in ("latin", "jp", "jp_black")}
        self._cache: dict[tuple[str, int], Any] = {}

    @property
    def exact(self) -> bool:
        return all(ok for _, ok in self.paths.values())

    def get(self, role: str, size: int):
        key = (role, size)
        if key not in self._cache:
            from PIL import ImageFont
            # "file:<パス>" は「画像の文字と色」で選んだフォント（無ければ日本語の仕様のフォント）
            path = role[5:] if role.startswith("file:") else (self.paths[role][0] or self.paths["jp"][0])
            try:
                self._cache[key] = ImageFont.truetype(path, size) if path else ImageFont.load_default(size)
            except OSError:
                self._cache[key] = ImageFont.load_default(size)
        return self._cache[key]


def _runs(text: str, kind: str) -> list[tuple[str, str]]:
    """文字列 → (役目, 部分) の並び。mix は英数字（ASCII）を Libre Baskerville、ほかを Noto Sans JP で。"""
    if kind != "mix":
        return [(kind, text)] if text else []
    out: list[tuple[str, str]] = []
    for ch in text:
        role = "latin" if " " <= ch <= "~" else "jp"
        if out and out[-1][0] == role:
            out[-1] = (role, out[-1][1] + ch)
        else:
            out.append((role, ch))
    return out


def _draw_text(dr, fonts: Fonts, text: str, kind: str, size: int, box: tuple[float, float, float, float],
               anchor: str, fill, own: str = "") -> None:
    """セルの中に1行で書く（折り返さず、はみ出す分は切る）。own は選んだフォントのファイル（全部の文字をそれで書く）。"""
    x0, y0, x1, y1 = box
    runs = [("file:" + own, text)] if own and text else _runs(text, kind)
    if not runs:
        return
    avail = x1 - x0 - (0 if anchor == "c" else PAD) - 4
    # はみ出す分を後ろから切る
    def width(rs):
        return sum(dr.textlength(t, font=fonts.get(role, size)) for role, t in rs)
    while runs and width(runs) > avail:
        role, t = runs[-1]
        runs[-1] = (role, t[:-1])
        if not runs[-1][1]:
            runs.pop()
    w = width(runs)
    jp = fonts.get("file:" + own if own else "jp", size)
    asc, desc = jp.getmetrics()
    base = (y0 + y1) / 2 + (asc - desc) / 2          # 日本語の字面で上下の真ん中にそろえる
    if anchor == "c":
        x = (x0 + x1) / 2 - w / 2
    elif anchor == "e":
        x = x1 - PAD - w
    else:
        x = x0 + PAD
    for role, t in runs:
        f = fonts.get(role, size)
        dr.text((x, base), t, font=f, fill=fill, anchor="ls")
        x += dr.textlength(t, font=f)


def _draw_remark(dr, fonts: Fonts, text: str, kind: str, size: int, box: tuple[float, float, float, float],
                 anchor: str, fill, own: str = "") -> None:
    """備考: 1行に入れば仕様どおり。入らないときだけ小さい字にし、それでも入らなければ2行に分ける。"""
    x0, y0, x1, y1 = box

    def fits(t: str, sz: int) -> bool:
        runs = [("file:" + own, t)] if own else _runs(t, kind)
        return sum(dr.textlength(s, font=fonts.get(role, sz)) for role, s in runs) <= x1 - x0 - PAD - 4

    if not text or fits(text, size):
        return _draw_text(dr, fonts, text, kind, size, box, anchor, fill, own)
    small = min(size, REMARK_SMALL)
    if fits(text, small):
        return _draw_text(dr, fonts, text, kind, small, box, anchor, fill, own)
    n = len(text)
    while n > 1 and not fits(text[:n], small):
        n -= 1
    mid = (y0 + y1) / 2
    _draw_text(dr, fonts, text[:n], kind, small, (x0, y0 + 2, x1, mid + 1), anchor, fill, own)
    _draw_text(dr, fonts, text[n:], kind, small, (x0, mid - 1, x1, y1 - 2), anchor, fill, own)


def _hex_rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def _rgb(c: Any):
    if isinstance(c, tuple):
        return c
    return {"black": BLACK, "white": WHITE}.get(c, c)


def layout(spec: list[tuple[str, str, float, str]]) -> list[tuple[str, str, int, str, int, str]]:
    """spec（control.image_spec）→ (列, 見出し, 幅px, 文字の種類, 大きさ, 寄せ)。"""
    out = []
    for key, label, ratio, anchor in spec:
        w, kind, size, anc = column_style(key, ratio, anchor)
        out.append((key, label, w, kind, size, anc))
    return out


def image_size(ncols_px: int, rows_per_block: list[int], footnote: bool) -> tuple[int, int]:
    """仕様の大きさ: 5列 1,934×1,482／7列 2,414×1,482／8列 3,354×1,638（各ブロック10行）。
    銘柄数を変えたときは、ブロックの行数ぶんだけ高さが変わる（幅・行の高さ・見出しの高さは同じ）。"""
    return ncols_px + OUTER_W, sum(HEAD_H + ROW_H * n for n in rows_per_block) + 2 + (NOTE_H if footnote else 0)


def render(body: dict[str, Any], *, judged: bool, spec: list[tuple[str, str, float, str]], dirs: list[str],
           day_text: str, width: int = 0, font_path: str = "", edits: dict[str, Any] | None = None,
           rows: dict[str, list[str]] | None = None, footnote: bool | None = None,
           root: str | Path | None = None, cfg_image: dict[str, Any] | None = None, fonts: Fonts | None = None,
           style: dict[str, Any] | None = None, counts: dict[str, int] | None = None, pad_rows: int = 0):
    """提供スペースの絵（Pillow の Image）。spec は control.image_spec（の一部でもよい）。
    style は見た目（[image_style]。変えた項目だけでよい。None なら仕様どおり）。
    edits は見本での手直し（sheet.py）。rows を渡すと方向ごとにその行だけ（ドラッグで選んだ範囲）。
    counts は予想する銘柄数（{"up": 3, "down": 5}。control.pick_counts）。行数がこの数になり、絵の高さも縮む
    （行の高さ・余白・文字の大きさは仕様のまま）。0 の方向は描かない。None なら予想にある行を全部。
    width は昔の設定の名残で、使わない（大きさは仕様で決まる）。
    pad_rows を渡すと、上昇・下落の両方をその行数まで空の行で埋める（銘柄数が少なくても絵の大きさが変わらない。erume 用）。"""
    from PIL import Image, ImageDraw

    from stoppred.sheet import build
    if fonts is None:
        ci = dict(cfg_image or {})
        if font_path and not ci.get("font"):
            ci["font"] = font_path
        fonts = Fonts(root, ci)
    st = norm_style(style)
    ff = {c: font_file(root, st[f"{c}_font"]) for c in STYLE_CELLS}
    body_fg = _hex_rgb(st["body_fg"])
    keys = [k for k, *_ in spec]
    groups = build(body, judged=judged, keys=keys, edits=edits, dirs=dirs, counts=counts)
    if rows is not None:
        for g in groups:
            g.rows = [r for r in g.rows if r.rid in set(rows.get(g.direction, []))]
        groups = [g for g in groups if g.rows]
    if pad_rows and rows is None:
        from stoppred.sheet import Group, Row
        have = {g.direction: g for g in groups}
        groups = []
        for d, title, color in DIRECTIONS:
            g = have.get(d) or Group(d, title, color, [])
            while len(g.rows) < pad_rows:
                g.rows.append(Row(f"_pad{len(g.rows)}", [("", "black") for _ in keys]))
            groups.append(g)
    cols = layout(spec)
    xs = [OUTER_W // 2]
    for c in cols:
        xs.append(xs[-1] + c[2])
    if footnote is None:
        footnote = judged and rows is None and "remark" in keys      # 注釈は 8列（備考あり）の的中記録だけ
    W, H = image_size(xs[-1] - xs[0], [len(g.rows) for g in groups], footnote)
    img = Image.new("RGB", (W, max(H, 80)), WHITE)
    dr = ImageDraw.Draw(img)
    if not groups:
        dr.text((PAD, PAD), "行がありません", font=fonts.get("jp", 32), fill=DIM)
        return img
    y = OUTER_W // 2
    h_lines: list[float] = []
    for g in groups:
        color = _hex_rgb(st["direction_bg_up" if g.direction == "up" else "direction_bg_down"])
        dr.rectangle([xs[0], y, xs[-1], y + HEAD_H], fill=_hex_rgb(st["head_bg"]))
        for i, c in enumerate(cols):
            _draw_text(dr, fonts, c[1], "jp_black", st["head_size"], (xs[i], y, xs[i + 1], y + HEAD_H), "c",
                       _hex_rgb(st["head_fg"]), ff["head"])
        h_lines.append(y)
        y += HEAD_H
        top = y
        if st["body_bg"] != "#FFFFFF":
            dr.rectangle([xs[0], top, xs[-1], top + ROW_H * len(g.rows)], fill=_hex_rgb(st["body_bg"]))
        for r in g.rows:
            h_lines.append(y)
            for i, c in enumerate(cols):
                if c[0] in ("date", "direction"):
                    continue
                text, fg = r.values[i]
                # ふつうの黒い文字だけ「そのほかのセル」の文字の色に（的中記号・騰落率のプラス赤／マイナス青は意味があるので残す）
                fill = body_fg if fg in ("black", BLACK) else _rgb(fg)
                draw = _draw_remark if c[0] == "remark" else _draw_text
                draw(dr, fonts, text, c[3], st["body_size"] or c[4], (xs[i], y, xs[i + 1], y + ROW_H), c[5],
                     fill, ff["body"])
            y += ROW_H
        for i, c in enumerate(cols):            # 日付・予想（上昇／下落）は10行を縦に1つのセルに
            if c[0] == "date":
                dr.rectangle([xs[i], top, xs[i + 1], y], fill=_hex_rgb(st["date_bg"]))
                _draw_text(dr, fonts, day_text, "latin", st["date_size"], (xs[i], top, xs[i + 1], y), "c",
                           _hex_rgb(st["date_fg"]), ff["date"])
            elif c[0] == "direction":
                dr.rectangle([xs[i], top, xs[i + 1], y], fill=color)
                _draw_text(dr, fonts, g.title, "jp_black", st["direction_size"], (xs[i], top, xs[i + 1], y), "c",
                           _hex_rgb(st["direction_fg"]), ff["direction"])
        # 罫線（内側 2px #808080）。日付・予想のまとめたセルの中には横線を引かない
        merged = [i for i, c in enumerate(cols) if c[0] in ("date", "direction")]
        for yy in h_lines[-len(g.rows):][1:]:
            for i in range(len(cols)):
                if i not in merged:
                    dr.line([(xs[i], yy), (xs[i + 1], yy)], fill=GRID, width=GRID_W)
        dr.line([(xs[0], top), (xs[-1], top)], fill=GRID, width=GRID_W)
        for x in xs[1:-1]:
            dr.line([(x, top - HEAD_H), (x, y)], fill=GRID, width=GRID_W)
        if g is not groups[-1]:
            dr.line([(xs[0], y), (xs[-1], y)], fill=GRID, width=GRID_W)
    table_bottom = y
    if footnote:
        dr.line([(xs[0], y), (xs[-1], y)], fill=OUTER, width=OUTER_W)
        ty = y + OUTER_W // 2 + NOTE_PAD[0]
        for s in FOOTNOTE:
            _draw_text(dr, fonts, s, "jp", NOTE_SIZE, (xs[0] + NOTE_PAD[1] - PAD, ty, xs[-1], ty + NOTE_LH), "w", BLACK)
            ty += NOTE_LH
        table_bottom = H - OUTER_W // 2
    # 外枠 4px #404040
    dr.rectangle([0, 0, W - 1, table_bottom + OUTER_W // 2 - 1], outline=OUTER, width=OUTER_W)
    return img


PREVIEW_BODY = {
    "target_date": "2026-12-14",
    "stop_high": [{"rank": 1, "code": "7203", "name": "見本の銘柄A", "base": 2834.5, "prev_close": 2834.5,
                   "mark": "◎", "return": 0.1616, "remark": ""},
                  {"rank": 2, "code": "6758", "name": "見本の銘柄B", "base": 3120, "prev_close": 3120,
                   "mark": "〇", "return": 0.0525, "remark": ""}],
    "stop_low": [{"rank": 1, "code": "9984", "name": "見本の銘柄C", "base": 8920, "prev_close": 8920,
                  "mark": "☆", "return": -0.0313, "remark": "10:42 解除"},
                 {"rank": 2, "code": "4755", "name": "見本の銘柄D", "base": 612, "prev_close": 612,
                  "mark": "×", "return": 0.0, "remark": ""}],
}


def preview(root: str | Path | None, spec: list[tuple[str, str, float, str]], style: dict[str, Any] | None, *,
            judged: bool = True, cfg_image: dict[str, Any] | None = None, fonts: Fonts | None = None,
            max_w: int = 0):
    """設定画面の見本（上昇・下落 2行ずつ）。max_w を渡すとその幅まで縮める（縮めるだけ・保存しない）。"""
    img = render(PREVIEW_BODY, judged=judged, spec=spec, dirs=["up", "down"], day_text="2026/12/14",
                 footnote=False, root=root, cfg_image=cfg_image, fonts=fonts, style=style)
    if max_w and img.width > max_w:
        from PIL import Image
        img = img.resize((max_w, max(1, round(img.height * max_w / img.width))), Image.LANCZOS)
    return img


def check_image(img, *, ncols: int, rows_per_block: list[int], counts: list[int] | None = None) -> list[str]:
    """仕様のチェックリストのうち、絵だけで分かるもの（大きさ・ブロックの行数）。食い違いの説明を返す。
    counts はブロックごとに期待する行数（設定の銘柄数。None なら仕様の10行）。"""
    want = {5: (1934, 1482), 7: (2414, 1482), 8: (3354, 1638), 9: (3756, 1638)}.get(ncols)
    expect = list(counts) if counts is not None else [10] * len(rows_per_block)
    out = []
    if list(rows_per_block) != expect:
        out.append("ブロックの銘柄数が設定と合わない: " + "・".join(str(n) for n in rows_per_block)
                   + "（設定は " + "・".join(str(n) for n in expect) + "）")
    elif want and len(rows_per_block) == 2 and expect == [10, 10] and tuple(img.size) != want:
        out.append(f"大きさが {img.size[0]}×{img.size[1]}（仕様は {want[0]}×{want[1]}）")
    return out


def write_images(root: str | Path, out_dir: str | Path, *, kind: str, body: dict[str, Any] | None = None,
                 split: str | None = None, cfg: dict[str, Any] | None = None,
                 to_tne: bool = True) -> tuple[list[Path], str]:
    """(書いた PNG, 書けなかった理由)。body が無ければ out_dir の predict.json / judge.json を読む。
    to_tne=False なら T_N_E には写さない（出力先を変えた試しの予想）。"""
    from stoppred.control import image_spec, load_control, pick_counts
    from stoppred.core.io_utils import replace_retry
    out_dir = Path(out_dir)
    cfg = cfg or load_control(root)
    split = split or str(cfg["image"].get("split", "both"))
    counts = pick_counts(cfg)
    if body is None:
        p = out_dir / ("judge.json" if kind == "judge" else "predict.json")
        try:
            body = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return [], f"{p.name} がありません"
    try:
        import PIL  # noqa: F401
    except ImportError:
        return [], "Pillow が入っていないので画像を書けない（setup.bat をもう一度流すか pip install Pillow）"
    judged = kind == "judge"
    spec = image_spec(cfg, judged)
    td = str(body.get("target_date") or "")
    day_text = td.replace("-", "/") if td else ""
    out_dir.mkdir(parents=True, exist_ok=True)
    from stoppred.sheet import load_edits
    edits = load_edits(out_dir, kind)
    written = []
    fonts = Fonts(root, cfg["image"])
    for dirs in blocks(split):
        p = out_dir / file_name(kind, dirs)
        dirs = [d for d in dirs if counts[d] > 0]       # 銘柄数 0 の方向は描かない
        if not dirs:
            try:                                        # 前に書いたその方向だけの画像は古いので消す
                p.unlink()
            except OSError:
                pass
            continue
        img = render(body, judged=judged, spec=spec, dirs=dirs, day_text=day_text, edits=edits, fonts=fonts,
                     root=root, style=cfg.get("image_style"), counts=counts)
        tmp = p.with_name(p.stem + ".tmp.png")
        img.save(tmp, "PNG", optimize=True)
        replace_retry(tmp, p)
        written.append(p)
    if not written:
        return [], "上昇・下落の銘柄数がどちらも 0（設定 → 銘柄数）なので画像は書かない"
    if not to_tne:
        return written, ""
    tne_paths = written
    if judged:
        tne_paths = _erume_judge(root, out_dir, body=body, cfg=cfg, split=split, written=written, edits=edits,
                                 fonts=fonts, counts=counts, day_text=day_text)
    _to_tne(root, out_dir, kind, body, tne_paths)
    return written, ""


def _erume_judge(root, out_dir: Path, *, body: dict[str, Any], cfg: dict[str, Any], split: str,
                 written: list[Path], edits: Any, fonts: Fonts, counts: dict[str, int], day_text: str) -> list[Path]:
    """T_N_E に置く結果画像を erume の9列に合わせる（T_N_E が無い・オフなら今までどおり written をそのまま返す）。
    設定の列がもう9列で上昇と下落を1枚にしているなら、書いた画像をそのまま使う（描き直さない＝軽い）。
    銘柄数が10より少ない（0 の方向も）ときは空の行で10行に埋める（erume は大きさで受け付けるため）。
    それ以外のときだけ9列の1枚を out/<日付>/<パターン>/image_judge_erume.png に描き、
    T_N_E の <予想日>.png にはそれを置く（上昇・下落を分けた画像は今までどおり _上昇・_下落 の名前で置く）。"""
    try:
        from stoppred import tne
        tc = tne.config(root)
        if not tc.get("save_images") or tne.active(root, tc) is None:
            return written
    except Exception:  # noqa: BLE001
        return written
    split_parts = [p for p in written if Path(p).stem.endswith(("_up", "_down"))]
    if cfg["image"].get("judge_columns") == ERUME_JUDGE_COLUMNS and split == "both" \
            and counts.get("up") == ERUME_ROWS and counts.get("down") == ERUME_ROWS:
        return written
    from stoppred.control import image_spec
    from stoppred.core.io_utils import replace_retry
    c9 = dict(cfg, image=dict(cfg["image"], judge_columns=list(ERUME_JUDGE_COLUMNS)))
    try:
        img = render(body, judged=True, spec=image_spec(c9, True), dirs=["up", "down"], day_text=day_text,
                     edits=edits, fonts=fonts, root=root, style=cfg.get("image_style"), counts=counts,
                     pad_rows=ERUME_ROWS)
        p = out_dir / ERUME_JUDGE_FILE
        tmp = p.with_name(p.stem + ".tmp.png")
        img.save(tmp, "PNG", optimize=True)
        replace_retry(tmp, p)
    except Exception as e:  # noqa: BLE001  描けなくても out の画像はできている
        import sys
        print(f"⚠ erume 用の9列の結果画像を書けなかった: {type(e).__name__}: {e}", file=sys.stderr)
        return split_parts
    return [p, *split_parts]


def _to_tne(root, out_dir: Path, kind: str, body: dict[str, Any], written: list[Path]) -> None:
    """T_N_E/仲良し君out/提供画像/予想画像・結果画像 にも写す（stoppred/tne.py。T_N_E が無い・オフなら何もしない）。
    名前は <予想日>.png（erume が読む）と <予想日>_<予想を作った時刻>.png。結果画像も予想の時刻にして、予想画像と並ぶようにする。"""
    try:
        from stoppred.tne import save_images
        gen = body.get("generated_at")
        if kind == "judge":
            try:
                gen = json.loads((out_dir / "predict.json").read_text(encoding="utf-8")).get("generated_at") or gen
            except (OSError, ValueError):
                pass
        save_images(root, written, kind=kind, target_date=str(body.get("target_date") or ""),
                    strategy=out_dir.name, generated_at=gen)
    except Exception as e:  # noqa: BLE001  写せなくても out の画像はできている
        import sys
        print(f"⚠ T_N_E に画像を写せなかった: {type(e).__name__}: {e}", file=sys.stderr)


def write_selection(root: str | Path, out_dir: str | Path, *, kind: str, cols: list[str],
                    rows: dict[str, list[str]], cfg: dict[str, Any] | None = None,
                    body: dict[str, Any] | None = None) -> tuple[Path | None, str]:
    """見本でドラッグして選んだ範囲（列 cols・方向ごとの行 rows）だけの画像。
    out/<日付>/<パターン>/image_<kind>_select_<時刻>.png。(書いた PNG, 書けなかった理由)。"""
    from datetime import datetime

    from stoppred.control import image_spec, load_control, pick_counts
    from stoppred.sheet import load_edits
    out_dir = Path(out_dir)
    cfg = cfg or load_control(root)
    if body is None:
        try:
            body = json.loads((out_dir / ("judge.json" if kind == "judge" else "predict.json")).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, "予想のファイルがありません"
    try:
        import PIL  # noqa: F401
    except ImportError:
        return None, "Pillow が入っていないので画像を書けない（setup.bat をもう一度流すか pip install Pillow）"
    judged = kind == "judge"
    spec = [c for c in image_spec(cfg, judged) if c[0] in cols]
    if not spec or not any(rows.values()):
        return None, "範囲が選ばれていません"
    td = str(body.get("target_date") or "")
    img = render(body, judged=judged, spec=spec, dirs=[d for d in ("up", "down") if rows.get(d)],
                 day_text=td.replace("-", "/"), edits=load_edits(out_dir, kind), rows=rows, footnote=False,
                 fonts=Fonts(root, cfg["image"]), root=root, style=cfg.get("image_style"), counts=pick_counts(cfg))
    p = out_dir / f"image_{kind}_select_{datetime.now():%H%M%S}.png"
    out_dir.mkdir(parents=True, exist_ok=True)
    img.save(p, "PNG", optimize=True)
    return p, ""


__all__ = ["STYLE_CELLS", "STYLE_DEFAULTS", "font_choices", "norm_style", "style_changes", "preview",
           "write_selection", "SPLITS", "Fonts", "blocks", "cell_values", "check_image", "file_name", "image_size", "layout",
           "render", "rows_of", "spec_name", "spec_price", "spec_remark", "spec_return", "write_images"]
