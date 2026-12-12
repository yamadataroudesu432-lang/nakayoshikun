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
from pathlib import Path
from typing import Any

NAVY = (0x20, 0x38, 0x64)
RED = (0xFF, 0x00, 0x00)
BLUE = (0x00, 0x00, 0xFF)
GRID = (0x8C, 0x8C, 0x8C)
DIM = (0x6B, 0x6B, 0x6B)
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
MARK_COLOR = {"◎": "#C00000", "☆": "#C07000", "〇": "#00873C", "×": "#7F7F7F", "－": "#7F7F7F"}
FOOTNOTE = ["＊〇は予想が的中した場合を指します。◎は大引けの時点でストップ高、ストップ安になっていた銘柄に適用されます"
            "（場中に制限が解除されていても◎）。",
            "☆は場中に一時的にストップ高、ストップ安になり、制限が解除されたまま引けた銘柄です。"]
SPLITS = {"both": "上昇と下落を1枚に", "separate": "上昇と下落を別々の2枚に", "up": "上昇だけ", "down": "下落だけ"}
DIRECTIONS = (("up", "上昇", RED), ("down", "下落", BLUE))

# 日本語が出るフォント（上から順に、見つかったもの）
FONT_CANDIDATES = [
    "C:/Windows/Fonts/meiryo.ttc", "C:/Windows/Fonts/YuGothM.ttc", "C:/Windows/Fonts/msgothic.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf", "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
]
BOLD_CANDIDATES = ["C:/Windows/Fonts/meiryob.ttc", "C:/Windows/Fonts/YuGothB.ttc",
                   "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"]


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


def cell_values(r: dict[str, Any], judged: bool, keys: list[str]) -> list[tuple[str, str]]:
    """1行の (文字, 色)。keys は列の名前（control.IMAGE_COLUMNS。左端の date・direction を含む）。
    メイン画面の見本と画像の書き出しで同じものを使う。"""
    from stoppred.gui import state as S

    def signed(v: Any) -> str:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return "black"
        return "#C00000" if f > 0 else ("#0070C0" if f < 0 else "black")

    out: list[tuple[str, str]] = []
    for k in keys:
        if k in ("date", "direction"):
            out.append(("", "black"))
        elif k == "code":
            out.append((str(r.get("code", "")), "black"))
        elif k == "name":
            out.append((S.display_name(r), "#6B6B6B" if r.get("reference") else "black"))
        elif k == "base":
            prev = r.get("prev_close") if judged and r.get("prev_close") is not None else r.get("base")
            out.append((S.fmt_price(prev), "black"))
        elif k in ("stop", "pts", "close", "high", "low"):
            out.append((S.fmt_price(r.get(k)), "black"))
        elif k == "pts_value":
            out.append((S.fmt_man(r.get(k)), "black"))
        elif k == "r":
            out.append((S.fmt_num(r.get(k)), "black"))
        elif k == "hit_rate":
            out.append((S.fmt_pct(r.get(k), 0), "black"))
        elif k == "mark":
            mark = str(r.get("mark") or "")
            out.append((mark, MARK_COLOR.get(mark, "black")))
        elif k == "return":
            out.append((S.fmt_pct(r.get("return")), signed(r.get("return"))))
        elif k == "pnl_100":
            v = r.get("pnl_100")
            try:
                txt = f"{float(v):+,.0f}"
            except (TypeError, ValueError):
                txt = ""
            out.append((txt, signed(v)))
        elif k == "remark":
            out.append((S.remark(r), "black"))
        else:
            v = r.get(k)
            out.append(("" if v is None else str(v), "black"))
    return out


def _font(size: int, bold: bool = False, path: str = ""):
    from PIL import ImageFont
    for p in ([path] if path else []) + (BOLD_CANDIDATES if bold else []) + FONT_CANDIDATES:
        if p and os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def _fit(draw, font, text: str, width: float) -> str:
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text + "…"


def _rgb(c: Any):
    if isinstance(c, tuple):
        return c
    return {"black": BLACK, "white": WHITE}.get(c, c)


def render(body: dict[str, Any], *, judged: bool, spec: list[tuple[str, str, float, str]], dirs: list[str],
           day_text: str, width: int = 1400, font_path: str = "", edits: dict[str, Any] | None = None,
           rows: dict[str, list[str]] | None = None, footnote: bool | None = None):
    """提供スペースの絵（Pillow の Image）。spec は control.image_spec（の一部でもよい）。
    edits は見本での手直し（sheet.py）。rows を渡すと方向ごとにその行だけ（ドラッグで選んだ範囲）。"""
    from PIL import Image, ImageDraw

    from stoppred.sheet import build
    keys = [k for k, *_ in spec]
    groups = build(body, judged=judged, keys=keys, edits=edits, dirs=dirs)
    if rows is not None:
        for g in groups:
            g.rows = [r for r in g.rows if r.rid in set(rows.get(g.direction, []))]
        groups = [g for g in groups if g.rows]
    total = sum(w for _, _, w, _ in spec)
    pad = 16
    W = width - 2 * pad
    xs = [pad]
    for _, _, w, _ in spec:
        xs.append(xs[-1] + W * w / total)
    fs = max(14, min(26, int(W / max(40.0, total * 6.0))))   # 選んだ範囲は幅も列に合わせて縮めるので、文字は同じ大きさ
    f_cell, f_head = _font(fs, path=font_path), _font(int(fs * 1.2), True, font_path)
    f_block, f_note = _font(int(fs * 1.5), True, font_path), _font(max(12, int(fs * 0.72)), path=font_path)
    row_h, head_h = int(fs * 1.85), int(fs * 1.85 * 1.3)
    if footnote is None:
        footnote = judged and rows is None
    height = pad * 2 + sum(head_h + row_h * len(g.rows) for g in groups) + (int(fs * 2.6) if footnote else 0)
    img = Image.new("RGB", (int(width), max(height, 80)), WHITE)
    dr = ImageDraw.Draw(img)
    if not groups:
        dr.text((pad, pad), "行がありません", font=f_cell, fill=DIM)
        return img
    y = pad
    for g in groups:
        color = RED if g.direction == "up" else BLUE
        for i, (_, label, _, _) in enumerate(spec):
            dr.rectangle([xs[i], y, xs[i + 1], y + head_h], fill=NAVY, outline=GRID)
            dr.text(((xs[i] + xs[i + 1]) / 2, y + head_h / 2), _fit(dr, f_head, label, xs[i + 1] - xs[i] - 6),
                    font=f_head, fill=WHITE, anchor="mm")
        y += head_h
        top = y
        for r in g.rows:
            for i, (k, _, _, anchor) in enumerate(spec):
                if k in ("date", "direction"):
                    continue
                x0, x1 = xs[i], xs[i + 1]
                dr.rectangle([x0, y, x1, y + row_h], fill=WHITE, outline=GRID)
                text, fg = r.values[i]
                text = _fit(dr, f_cell, text, x1 - x0 - 12)
                fg = _rgb(fg)
                if anchor == "c":
                    dr.text(((x0 + x1) / 2, y + row_h / 2), text, font=f_cell, fill=fg, anchor="mm")
                elif anchor == "e":
                    dr.text((x1 - 6, y + row_h / 2), text, font=f_cell, fill=fg, anchor="rm")
                else:
                    dr.text((x0 + 6, y + row_h / 2), text, font=f_cell, fill=fg, anchor="lm")
            y += row_h
        for i, (k, _, _, _) in enumerate(spec):            # 日付・予想（上昇／下落）はまとめて1つの枠
            if k == "date":
                dr.rectangle([xs[i], top, xs[i + 1], y], fill=WHITE, outline=GRID)
                dr.text(((xs[i] + xs[i + 1]) / 2, (top + y) / 2), day_text, font=f_cell, fill=BLACK, anchor="mm")
            elif k == "direction":
                dr.rectangle([xs[i], top, xs[i + 1], y], fill=color, outline=GRID)
                dr.text(((xs[i] + xs[i + 1]) / 2, (top + y) / 2), g.title, font=f_block, fill=WHITE, anchor="mm")
    if footnote:
        lh = int(f_note.size * 1.3)
        dr.rectangle([xs[0], y, xs[-1], y + lh * 2 + 10], fill=WHITE, outline=GRID)
        for i, s in enumerate(FOOTNOTE):
            dr.text((xs[0] + 8, y + 5 + lh * i), _fit(dr, f_note, s, W - 16), font=f_note, fill=BLACK)
    return img


def write_images(root: str | Path, out_dir: str | Path, *, kind: str, body: dict[str, Any] | None = None,
                 split: str | None = None, cfg: dict[str, Any] | None = None) -> tuple[list[Path], str]:
    """(書いた PNG, 書けなかった理由)。body が無ければ out_dir の predict.json / judge.json を読む。"""
    from stoppred.control import image_spec, load_control
    out_dir = Path(out_dir)
    cfg = cfg or load_control(root)
    split = split or str(cfg["image"].get("split", "both"))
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
    for dirs in blocks(split):
        img = render(body, judged=judged, spec=spec, dirs=dirs, day_text=day_text, edits=edits,
                     width=int(cfg["image"].get("width", 1400) or 1400), font_path=str(cfg["image"].get("font", "") or ""))
        p = out_dir / file_name(kind, dirs)
        tmp = p.with_name(p.stem + ".tmp.png")
        img.save(tmp, "PNG", optimize=True)
        os.replace(tmp, p)
        written.append(p)
    return written, ""


def write_selection(root: str | Path, out_dir: str | Path, *, kind: str, cols: list[str],
                    rows: dict[str, list[str]], cfg: dict[str, Any] | None = None,
                    body: dict[str, Any] | None = None) -> tuple[Path | None, str]:
    """見本でドラッグして選んだ範囲（列 cols・方向ごとの行 rows）だけの画像。
    out/<日付>/<パターン>/image_<kind>_select_<時刻>.png。(書いた PNG, 書けなかった理由)。"""
    from datetime import datetime

    from stoppred.control import image_spec, load_control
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
    full = image_spec(cfg, judged)
    spec = [c for c in full if c[0] in cols]
    if not spec or not any(rows.values()):
        return None, "範囲が選ばれていません"
    base_w = int(cfg["image"].get("width", 1400) or 1400)
    width = max(320, int(base_w * sum(c[2] for c in spec) / sum(c[2] for c in full)))
    td = str(body.get("target_date") or "")
    img = render(body, judged=judged, spec=spec, dirs=[d for d in ("up", "down") if rows.get(d)],
                 day_text=td.replace("-", "/"), width=width, font_path=str(cfg["image"].get("font", "") or ""),
                 edits=load_edits(out_dir, kind), rows=rows, footnote=False)
    p = out_dir / f"image_{kind}_select_{datetime.now():%H%M%S}.png"
    out_dir.mkdir(parents=True, exist_ok=True)
    img.save(p, "PNG", optimize=True)
    return p, ""


__all__ = ["write_selection", "SPLITS", "blocks", "cell_values", "file_name", "render", "rows_of", "write_images"]
