"""結果配信のファクトチェック。erume が配信する前に、答え合わせ（judge.json）の数字が正しいかを確かめる。

  python -m stoppred factcheck --date 2026-12-08 [--strategy stop_next_day] [--no-cross]

確かめること（食い違いは problems に1件ずつ。行番号の代わりにコード・方向を書く）:
  1. 予想（predict.json）と答え合わせの銘柄・方向・ストップ値段が同じ（足りない・増えた銘柄が無い）
  2. ◎☆〇× を数字から決め直して同じか（翌日パターンは ストップ値段と終値・高値・安値、保有パターンは騰落率としきい値）
  3. 騰落率・100株損益を計算し直して同じか
  4. 集計（summary の件数・到達率・方向的中率）が行と合うか
  5. （cross_check）入力の4本値（data/raw の jpxquote か日報）と、judge.json の前日終値・高値・安値・終値が同じか
     ※ 5 だけは pandas で入力を読むので、ボタン・コマンドのときだけ。答え合わせのたびの自動チェックは 1〜4（軽い）

結果は out/<日付>/<パターン>/factcheck.json（ok・problems・checked）。config/control.toml の [factcheck] gate = true なら、
答え合わせのときに食い違いがあると _JUDGED を置かず、配信しない（writers/factcheck.py → writers/status.py）。
"""
from __future__ import annotations

import json
import math
import tomllib
from datetime import date
from pathlib import Path
from typing import Any

from stoppred.core.ticks import closed_at_stop

MARKS = ("◎", "☆", "〇", "×")


def _f(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def _close(a: float | None, b: float | None, tol: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol


def judge_params(root: Path, strategy: str) -> dict[str, Any]:
    """strategies/<パターン>.toml の [judge]。何日も持つパターン（horizon_days > 1）は _hold = True。"""
    body = _strategy_toml(Path(root), strategy)
    out = dict(body.get("judge") or {})
    out["_hold"] = int(body.get("horizon_days") or 1) > 1
    return out


def _rows(body: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not body:
        return []
    out = []
    for key, direction in (("stop_high", "up"), ("stop_low", "down")):
        for r in body.get(key) or []:
            out.append({**r, "direction": r.get("direction") or direction})
    return out


def expected_mark(r: dict[str, Any], params: dict[str, Any]) -> tuple[str | None, float | None, float | None]:
    """数字から決め直した (記号, 騰落率, 100株損益)。数字が足りなければ (None, None, None)＝「－」のはず。"""
    lot = float(params.get("lot", 100))
    if params.get("_hold"):                               # 保有パターン（hold_1week・long_term）
        # judge.json に建値・決済値が載らないので、騰落率と記号の食い違いだけを見る（損益は見ない）
        ret = _f(r.get("return"))
        if ret is None:
            return None, None, None
        big, reach = float(params.get("big_return", 0.1)), float(params.get("reach_return", 0.05))
        mark = "◎" if ret >= big else "☆" if ret >= reach else "〇" if ret > 0 else "×"
        return mark, ret, None
    tol = float(params.get("stop_tolerance", 0.001))
    stop, close, prev = _f(r.get("stop")), _f(r.get("close")), _f(r.get("prev_close"))
    high, low = _f(r.get("high")), _f(r.get("low"))
    if close is None or prev is None or prev == 0:
        return None, None, None
    up = r.get("direction") == "up"
    ret = close / prev - 1
    if closed_at_stop(close, stop, up, tol):
        mark = "◎"
    elif stop is not None and ((up and high is not None and high >= stop - tol)
                               or (not up and low is not None and low <= stop + tol)):
        mark = "☆"
    elif (up and ret > 0) or (not up and ret < 0):
        mark = "〇"
    else:
        mark = "×"
    return mark, ret, (close - prev) * lot * (1 if up else -1)


def check(judge: dict[str, Any], predict: dict[str, Any] | None, params: dict[str, Any],
          prices: dict[str, dict[str, float | None]] | None = None) -> dict[str, Any]:
    """judge.json・predict.json の中身（dict）を確かめる。prices は コード → {prev_close, high, low, close}（入力の4本値）。"""
    problems: list[dict[str, Any]] = []

    def bad(code: str, direction: str, field: str, expected: Any, actual: Any, msg: str) -> None:
        problems.append({"code": code, "direction": direction, "field": field, "expected": expected,
                         "actual": actual, "message": msg})

    jrows = _rows(judge)
    key = lambda r: (str(r.get("direction")), str(r.get("code")))   # noqa: E731
    if predict is not None:
        prows = {key(r): r for r in _rows(predict)}
        jkeys = {key(r) for r in jrows}
        for k in prows.keys() - jkeys:
            bad(k[1], k[0], "row", "あり", "なし", "予想にある銘柄が答え合わせに無い")
        for k in jkeys - prows.keys():
            bad(k[1], k[0], "row", "なし", "あり", "予想に無い銘柄が答え合わせにある")
        for r in jrows:
            p = prows.get(key(r))
            if p is not None and not _close(_f(p.get("stop")), _f(r.get("stop")), 1e-6) and "stop" in p:
                bad(str(r.get("code")), str(r.get("direction")), "stop", p.get("stop"), r.get("stop"),
                    "ストップ値段が予想と違う")
        if predict.get("target_date") and judge.get("target_date") and predict["target_date"] != judge["target_date"]:
            bad("", "", "target_date", predict["target_date"], judge["target_date"], "予想と答え合わせの日付が違う")

    for r in jrows:
        code, d = str(r.get("code")), str(r.get("direction"))
        mark, ret, pnl = expected_mark(r, params)
        got = str(r.get("mark") or "")
        if mark is None:
            if got in MARKS:
                bad(code, d, "mark", "－", got, "4本値が無いのに記号が付いている")
            continue
        if got != mark:
            bad(code, d, "mark", mark, got, f"記号が違う（数字からは {mark}）")
        if not _close(_f(r.get("return")), ret, 1e-6):
            bad(code, d, "return", round(ret, 6), r.get("return"), "騰落率が計算と合わない")
        if pnl is not None and r.get("pnl_100") is not None and not _close(_f(r.get("pnl_100")), pnl, 0.5):
            bad(code, d, "pnl_100", round(pnl, 2), r.get("pnl_100"), "100株損益が計算と合わない")
        if prices is not None and not params.get("_hold"):
            px = prices.get(code)
            if px is None:
                bad(code, d, "prices", "あり", "なし", "入力の4本値にこの銘柄が無い")
            else:
                for fld, label in (("prev_close", "前日終値"), ("high", "高値"), ("low", "安値"), ("close", "終値")):
                    if fld in r and not _close(_f(r.get(fld)), _f(px.get(fld)), 1e-6):
                        bad(code, d, fld, px.get(fld), r.get(fld), f"{label}が入力の4本値と違う")

    # 集計
    for skey, direction in (("stop_high", "up"), ("stop_low", "down")):
        s = ((judge.get("summary") or {}).get(skey)) or None
        if s is None:
            continue
        g = [r for r in jrows if r.get("direction") == direction and r.get("mark") in MARKS]
        n = len(g)
        if int(s.get("n", -1)) != n:
            bad("", direction, "summary.n", n, s.get("n"), "集計の件数が行と合わない")
        for m in MARKS:
            c = sum(1 for r in g if r.get("mark") == m)
            if int((s.get("marks") or {}).get(m, 0)) != c:
                bad("", direction, f"summary.{m}", c, (s.get("marks") or {}).get(m), f"集計の {m} の数が行と合わない")
        if n:
            reach = sum(1 for r in g if r["mark"] in ("◎", "☆")) / n
            hit = sum(1 for r in g if r["mark"] in ("◎", "☆", "〇")) / n
            if not _close(_f(s.get("reach_rate")), reach, 1e-4):
                bad("", direction, "summary.reach_rate", round(reach, 6), s.get("reach_rate"), "到達率が行と合わない")
            if not _close(_f(s.get("direction_rate")), hit, 1e-4):
                bad("", direction, "summary.direction_rate", round(hit, 6), s.get("direction_rate"),
                    "方向的中率が行と合わない")
    return {"ok": not problems, "checked": len(jrows), "problems": problems,
            "cross_checked": prices is not None}


def load_prices(root: Path, t: date, raw: str | Path | None = None) -> dict[str, dict[str, float | None]]:
    """入力の4本値（答え合わせが使うのと同じ読み方）。重いのでボタン・コマンドのときだけ。"""
    from stoppred.features import load_labels
    lab = load_labels(t, raw, root=root)
    out: dict[str, dict[str, float | None]] = {}
    for r in lab.drop_duplicates("code", keep="first").to_dict("records"):
        out[str(r["code"])] = {k: _f(r.get(k)) for k in ("prev_close", "high", "low", "close")}
    return out


def run_factcheck(root: str | Path, target: str, strategy: str = "stop_next_day", *, cross: bool = True,
                  raw: str | Path | None = None, write: bool = True) -> tuple[int, dict[str, Any], list[str]]:
    """終了コード 0 食い違いなし / 6 食い違いあり / 1 答え合わせが無い。(コード, 結果, 画面に出す行)。"""
    root = Path(root)
    out_dir = root / "out" / target / strategy
    try:
        judge = json.loads((out_dir / "judge.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 1, {"ok": False, "problems": [], "checked": 0}, [f"✗ 答え合わせ（{out_dir / 'judge.json'}）がありません"]
    try:
        from stoppred.core.versions import judged_predict
        predict = json.loads(judged_predict(out_dir, judge).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        predict = None
    params = judge_params(root, strategy)
    prices = None
    lines: list[str] = []
    if cross:
        try:
            from stoppred.core.calendar import Calendar, to_date
            t = to_date(target)
            h = int((_strategy_toml(root, strategy).get("horizon_days") or 1))
            if h > 1:
                t = Calendar.load(root / "config" / "holidays.csv").add_business_days(t, h - 1)
                lines.append("（保有パターンは入力の4本値と照らさない。騰落率と記号だけ確かめる）")
            else:
                prices = load_prices(root, t, raw)
        except Exception as e:  # noqa: BLE001  入力が読めなくても、ほかの確かめは続ける
            lines.append(f"⚠ 入力の4本値が読めないので照らさない: {e}")
    res = check(judge, predict, params, prices)
    res.update({"target_date": target, "strategy": strategy, "judge_generated_at": judge.get("generated_at")})
    if write:
        p = out_dir / "factcheck.json"
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
        lines.append(f"書き出し: {p}")
    head = (f"✓ ファクトチェック: {res['checked']} 銘柄、食い違いなし" if res["ok"] else
            f"✗ ファクトチェック: {res['checked']} 銘柄のうち食い違い {len(res['problems'])} 件（配信の前に直す）")
    body = [f"  - {x['code'] or '集計'} {x['direction']}: {x['message']}（正: {x['expected']} / judge.json: {x['actual']}）"
            for x in res["problems"][:50]]
    return (0 if res["ok"] else 6), res, [head, *body, *lines]


def _strategy_toml(root: Path, strategy: str) -> dict[str, Any]:
    try:
        with open(Path(root) / "strategies" / f"{strategy}.toml", "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


__all__ = ["check", "expected_mark", "judge_params", "load_prices", "run_factcheck"]
