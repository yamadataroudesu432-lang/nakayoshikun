"""☆（場中に一度ストップ高・安になり、解除されて引けた銘柄）が解除された時刻。答え合わせの備考に入れる。

抽出ロイド君に ☆ の銘柄だけ、その日の1分足を取らせて（`cli.py minute`。Yahoo、1銘柄1リクエスト）、数える:

  9:22にS高解除            1回だけ解除された
  9:57〜12:30に7回S高解除   何回か張り付いて外れた（1分の中で何度も外れた分は1回と数える）

- predict.json・judge.json の項目は増やさない。judge.json の material の前に足す（erume は material を備考に使う）。
- 1分足が無い・日報の高値安値と合わない・引けの直前まで張り付いていた（15:30 の引けで外れた分は1分足から
  分からない）ときは書かない。推測で埋めない。理由は judge.json の warnings に残す。
- 取りに行くのは ☆ があるときだけ。取れた分は data/raw/<日付>/.minute.json に残し、次の答え合わせでは取り直さない。
- 失敗しても答え合わせは止めない。設定は config/collect.toml の [release_times]。
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from stoppred.features.news import WIDTH, cut, width

JST = timezone(timedelta(hours=9))
CACHE = ".minute.json"            # data/raw/<日付>/ に残す1分足（頭が「.」なので入力としては読まない）
STRATEGY = "stop_next_day"        # ☆ が「一時ストップ」の意味なのはこのパターンだけ（保有パターンの ☆ は騰落率）
READY_HOUR = 16                   # Yahoo の値は約20分遅れ。引け（15:30）の分までそろうのを待つ
KEEP_DAYS = 28                    # Yahoo が1分足を返すのは直近30日ほど
TOL = 0.05                        # 値段の丸めの誤差（呼値の最小 0.1 円の半分）
_RELEASE = re.compile(r"^\d{1,2}:\d{2}(?:〜\d{1,2}:\d{2})?に(?:\d+回)?S[高安]解除")

Bar = tuple[str, float, float, float]          # (時刻 HH:MM, 高値, 安値, 終値)


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    r = cfg.get("release_times") or {}
    return {"enabled": bool(r.get("enabled", True)), "timeout_sec": float(r.get("timeout_sec", 180))}


def has_release(text: Any) -> bool:
    """備考の文が解除時刻から始まっているか。"""
    return isinstance(text, str) and bool(_RELEASE.match(text))


# ---------------------------------------------------------------------------
# 1分足 → 解除の時刻
# ---------------------------------------------------------------------------
def releases(bars: list[Bar], stop: float, direction: str) -> list[str] | None:
    """ストップが外れた時刻（HH:MM）の並び。1分足から分からないときは None。

    張り付き = その分の終値がストップ値段。外れた = 張り付いた次にストップでない値で約定した分か、
    ストップ値段に触れて同じ分のうちに離れた分。"""
    s = 1.0 if direction == "up" else -1.0
    limit = s * float(stop) - TOL
    out: list[str] = []
    locked = False
    for t, high, low, close in bars:
        best, worst = (high, low) if s > 0 else (-low, -high)
        at_close = s * close >= limit
        if (locked and worst < limit) or (not at_close and best >= limit):
            out.append(t)
        locked = at_close
    return None if locked or not out else out


def phrase(times: list[str], direction: str) -> str:
    word = "S高解除" if direction == "up" else "S安解除"
    hm = [f"{int(t[:2])}:{t[3:5]}" for t in times]
    return f"{hm[0]}に{word}" if len(hm) == 1 else f"{hm[0]}〜{hm[-1]}に{len(hm)}回{word}"


def with_release(text: str, material: Any) -> str:
    """解除の文を material の前に足す。全体は erume の備考に収まる長さ（features/news.py の WIDTH）まで。"""
    news = material.strip() if isinstance(material, str) else ""
    room = WIDTH - width(text) - 1
    return f"{text}・{cut(news, room)}" if news and room >= 6 else text


def parse_yahoo(raw: bytes, day: date) -> list[Bar]:
    """抽出ロイド君が残した Yahoo の原本（JSON）から、その日（日本時間）の1分足を読む。"""
    d = json.loads(raw.decode("utf-8", "replace"))
    res = ((d.get("chart") or {}).get("result") or [None])[0] or {}
    if (res.get("meta") or {}).get("dataGranularity") not in (None, "1m"):
        return []
    q = ((res.get("indicators") or {}).get("quote") or [None])[0] or {}
    out = {}
    for ts, h, lo, c in zip(res.get("timestamp") or [], q.get("high") or [], q.get("low") or [], q.get("close") or []):
        at = datetime.fromtimestamp(int(ts), JST)
        if at.date() == day and None not in (h, lo, c):
            out[at.strftime("%H:%M")] = (float(h), float(lo), float(c))
    return [(t, *out[t]) for t in sorted(out)]


# ---------------------------------------------------------------------------
# 1分足を手に入れる
# ---------------------------------------------------------------------------
def _load_cache(folder: Path, day: date) -> dict[str, list[Bar]]:
    try:
        d = json.loads((folder / CACHE).read_text(encoding="utf-8"))
        if d.get("date") != day.isoformat():
            return {}
        return {str(k): [(str(t), float(h), float(lo), float(c)) for t, h, lo, c in v] for k, v in d["bars"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _save_cache(folder: Path, day: date, bars: dict[str, list[Bar]]) -> None:
    if not folder.is_dir():
        return
    try:
        tmp = folder / (CACHE + ".tmp")
        tmp.write_text(json.dumps({"date": day.isoformat(), "source": "Yahoo 1分足（抽出ロイド君 minute）", "bars": bars},
                                  ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(folder / CACHE)
    except OSError:
        pass


def fetch(codes: list[str], day: date, *, cfg: dict[str, Any], root: Path,
          runner: Callable[..., Any] | None = None) -> tuple[dict[str, list[Bar]], str]:
    """抽出ロイド君に1分足を取らせて読む。(銘柄 → 1分足, 取れなかった理由)。"""
    import subprocess

    from stoppred import extractor as X
    from stoppred.collect import extractor_out_dir

    out_dir = extractor_out_dir(cfg, root, tne=False)
    app = X.extractor_app_dir(out_dir, cfg, root)
    if not (app / "cli.py").is_file():
        return {}, "抽出ロイド君の本体が見つからない"
    cmd = [X.extractor_python(app), "cli.py", "minute", "--tickers", ",".join(codes), "--date", day.isoformat(),
           "--result-json"]
    try:
        cp = (runner or subprocess.run)(cmd, cwd=str(app), timeout=settings(cfg)["timeout_sec"], capture_output=True,
                                        text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return {}, "抽出ロイド君の取得が時間内に終わらなかった"
    except OSError as e:
        return {}, f"抽出ロイド君を動かせなかった（{e}）"
    if cp.returncode == 2:
        return {}, "抽出ロイド君の版が古く、1分足を取れない（新しい版に入れ替える）"
    try:
        res = json.loads((cp.stdout or "").strip().splitlines()[-1])
        manifest = res.get("manifest")
        if not manifest:
            return {}, str(res.get("note") or "抽出ロイド君の取得記録が無い")
        files = json.loads((out_dir / manifest).read_text(encoding="utf-8")).get("files") or []
    except (IndexError, ValueError, AttributeError, OSError):
        return {}, f"抽出ロイド君の結果を読めない（終了コード {cp.returncode}）"
    got: dict[str, list[Bar]] = {}
    for f in files:
        m = re.fullmatch(rf"Yahoo1分足_{day.isoformat()}_(\w+)", str(f.get("sheet") or ""))
        if not m:
            continue
        try:
            bars = parse_yahoo((out_dir / f["path"]).read_bytes(), day)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if bars:
            got[m.group(1)] = bars
    return got, "" if got else str(res.get("note") or "1分足が返ってこなかった")


# ---------------------------------------------------------------------------
# 答え合わせから呼ぶ
# ---------------------------------------------------------------------------
def add_release_times(pred: pd.DataFrame, labels: pd.DataFrame, day: date, raw_dir: Path, *, root: Path,
                      warnings: list[str], can_fetch: bool, now: datetime | None = None,
                      runner: Callable[..., Any] | None = None) -> pd.DataFrame:
    """☆ の銘柄の material に解除時刻を足した pred を返す。☆ が無い・設定が切なら pred をそのまま返す。"""
    from stoppred.collect import load_collect_config

    if labels is None or labels.empty or "mark" not in labels:
        return pred
    stars = {(r.direction, str(r.code)) for r in labels.itertuples() if r.mark == "☆"}
    if not stars:
        return pred
    try:
        cfg = load_collect_config(root)
    except (OSError, ValueError):
        return pred
    if not settings(cfg)["enabled"]:
        return pred
    codes = sorted({c for _, c in stars})
    bars = _load_cache(raw_dir, day)
    need = [c for c in codes if c not in bars]
    why = ""
    if need and can_fetch:
        t = now or datetime.now(JST)
        t = t.astimezone(JST).replace(tzinfo=None) if t.tzinfo else t
        start = datetime(day.year, day.month, day.day, READY_HOUR)
        if not cfg.get("use_extractor", True):
            why = "抽出ロイド君のデータを使わない設定"
        elif t < start:
            why = f"1分足がそろう {READY_HOUR}:00 より前"
        elif t > start + timedelta(days=KEEP_DAYS):
            why = "1分足が残っている期間（約1か月）を過ぎた"
        else:
            try:
                got, why = fetch(need, day, cfg=cfg, root=root, runner=runner)
            except Exception as e:  # noqa: BLE001  備考のために答え合わせを止めない
                got, why = {}, f"{type(e).__name__}: {e}"
            if got:
                bars = {**bars, **got}
                _save_cache(raw_dir, day, bars)

    pred = pred.copy()
    unknown = []
    for i, r in pred.iterrows():
        key = (r["direction"], str(r["code"]))
        if key not in stars:
            continue
        times = releases(bars.get(key[1], []), r["stop"], key[0])
        if times:
            pred.at[i, "material"] = with_release(phrase(times, key[0]), r.get("material"))
        else:
            unknown.append(key[1])
    if unknown:
        lost = [c for c in unknown if c not in bars]
        note = why or "1分足が無い" if lost else "1分足からは決められない"
        warnings.append(f"☆の解除時刻が分からない銘柄: {'・'.join(unknown)}（{note}）")
    return pred


__all__ = ["add_release_times", "fetch", "has_release", "parse_yahoo", "phrase", "releases", "settings", "with_release"]
