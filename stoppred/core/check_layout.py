"""check-layout（設計書 14.3）: 抽出roid君1号の新しい出力を本番の前に検査する。

B の __main__.py から `python -m stoppred check-layout --raw <フォルダ>` として呼ぶ。
各論理名について、見つかったファイル・見出し行・対応した列・外れ・前回との差分を一覧にする。
履歴（data/history）は書き換えない。
"""
from __future__ import annotations

from pathlib import Path

from stoppred.contracts import StopPredError, SummaryBookError
from stoppred.core.calendar import Calendar
from stoppred.core.discover import discover
from stoppred.core.layout import LayoutHistory, apply_layout, load_layout
from stoppred.loaders import LOAD_ORDER, SUB_SOURCES, LoadContext, load_toml

ROOT = Path(__file__).resolve().parents[2]


def check_layout(raw_dir: str | Path, target_date: str, *, root: str | Path = ROOT) -> tuple[bool, list[str]]:
    root = Path(root)
    cal = Calendar.load(root / "config" / "holidays.csv")
    inv = discover(raw_dir, root / "config" / "sources.toml", require_ready=False)
    hist = LayoutHistory(root / "data" / "history" / "layouts.json")
    from stoppred.core.calendar import to_date
    t = to_date(target_date)
    ctx = LoadContext(target_date=t, trade_date=cal.prev_business_day(t), inventory=inv,
                      calendar=cal, cfg=load_toml("features.toml", root / "config"),
                      layout_dir=root / "config" / "layouts")
    ok = True
    lines: list[str] = []
    for logical in LOAD_ORDER + SUB_SOURCES:
        src = inv.sources.get(logical)
        if src is None:
            continue
        files = inv.get(logical)
        if not files:
            mark = "✗" if src.required else "⚠"
            ok &= not src.required
            lines.append(f"{mark} {logical}: ファイルなし")
            continue
        spec = load_layout(src.layout, root / "config" / "layouts")
        if src.multi:          # 分割ファイルは1本ずつでは行数の下限を見ない
            from dataclasses import replace
            spec = replace(spec, min_rows=0)
        for fi in files:
            try:
                res = apply_layout(ctx.read_raw(fi, logical), spec, logical=logical, file=fi.name,
                                   target_date=ctx.trade_date)
                lines.append(f"✓ {logical}: {fi.name} 見出し{res.header_row + 1}行目 {len(res.df)}行 "
                             f"列={res.mapping}")
                prev = hist.prev(logical, before=t.isoformat())
                if prev and prev["fingerprint"] != res.fingerprint:
                    added = [h for h in res.header if h not in prev["header"]]
                    removed = [h for h in prev["header"] if h not in res.header]
                    lines.append(f"  ⚠ 前回（{prev['date']}）から見出しが変わった +{added} -{removed}")
                lines.extend(f"  ⚠ {w}" for w in res.warnings)
            except SummaryBookError as e:
                lines.append(f"・{logical}: {e}")
            except StopPredError as e:
                ok &= not src.required
                lines.append(f"{'✗' if src.required else '⚠'} {logical}: {e}")
            except Exception as e:  # 読めないファイル
                ok &= not src.required
                lines.append(f"{'✗' if src.required else '⚠'} {logical}: {fi.name} 読み込み失敗 {e!r}")
    for f in inv.unmatched:
        lines.append(f"・どの論理名にも当たらない: {f.name}（必要なら config/sources.toml に追加）")
    return ok, lines
