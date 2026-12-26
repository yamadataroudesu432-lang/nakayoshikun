"""材料の特徴量（条件③・v3.2）: 適時開示と JPX の出来事をキーワード辞書で分類（設計書 4章）。"""
from __future__ import annotations

from datetime import date

import pandas as pd

from stoppred.core.calendar import Calendar
from stoppred.core.io_utils import nfkc
from stoppred.features.news import summarize


def _hm(s: str) -> pd.Timedelta:
    h, m = s.split(":")
    return pd.Timedelta(hours=int(h), minutes=int(m))


def build_material(codes: pd.Series, disclosure: pd.DataFrame, events: pd.DataFrame,
                   kw: dict, cfg: dict, *, trade_date: date, target_date: date,
                   calendar: Calendar) -> tuple[pd.DataFrame, dict]:
    mc = cfg["material"]
    start = pd.Timestamp(trade_date) + _hm(mc["window_start"])
    end = pd.Timestamp(target_date) + _hm(mc["window_end"])
    good_kw = [nfkc(k) for k in kw.get("good", [])]
    bad_kw = [nfkc(k) for k in kw.get("bad", [])]
    tob_any = [nfkc(k) for k in kw.get("tob_any", [])]
    tob_target = [nfkc(k) for k in kw.get("tob_target", [])]
    tob_halt = [nfkc(k) for k in kw.get("tob_halt", [])]

    good: dict[str, list[str]] = {}
    bad: dict[str, list[str]] = {}
    tob: set[str] = set()
    titles: dict[str, tuple[list[str], list[str], list[str]]] = {}      # 銘柄 → (好材料, 悪材料, その他) の表題

    if disclosure is not None and len(disclosure):
        d = disclosure.copy()
        d["title_n"] = d["title"].map(nfkc)
        upto = d.loc[d["disclosed_at"].isna() | (d["disclosed_at"] < end)]
        for code, title in zip(upto["code"], upto["title_n"]):
            if any(k in title for k in tob_any) and any(k in title for k in tob_target):
                tob.add(code)
        win = d.loc[(d["disclosed_at"] >= start) & (d["disclosed_at"] < end)]
        for code, title in zip(win["code"], win["title_n"]):
            for k in good_kw:
                if k in title:
                    good.setdefault(code, []).append(k)
            for k in bad_kw:
                if k in title:
                    bad.setdefault(code, []).append(k)
        for code, title in win.sort_values("disclosed_at", ascending=False, kind="stable")[["code", "title_n"]] \
                .itertuples(index=False):
            g, b, o = titles.setdefault(code, ([], [], []))
            is_good, is_bad = any(k in title for k in good_kw), any(k in title for k in bad_kw)
            (g if is_good else b if is_bad else o).append(title)      # 両方に当たる表題は好材料の側に1回だけ

    halted: set[str] = set()
    if events is not None and len(events):
        lookback = calendar.add_business_days(trade_date, -int(mc["event_lookback_days"]) + 1)
        since = pd.Timestamp(lookback)
        ev_dir = kw.get("events", {})
        for row in events.itertuples(index=False):
            text = nfkc(row.text)
            if row.event == "halt":
                if any(k in text for k in tob_halt):
                    tob.add(row.code)
                started = pd.isna(row.date) or row.date < end
                ongoing = pd.isna(row.end_date) or row.end_date > end
                recent = pd.isna(row.date) or row.date >= since
                if started and ongoing and (recent or not pd.isna(row.end_date)):
                    halted.add(row.code)
            direction = ev_dir.get(row.event, "")
            if direction and (pd.isna(row.date) or since <= row.date < end + pd.Timedelta(days=1)):
                label = {"buyback": "自己株式立会外買付", "distribution": "立会外分売",
                         "alert": "注意喚起", "halt": "売買停止"}.get(row.event, row.event)
                (good if direction == "good" else bad).setdefault(row.code, []).append(label)

    def uniq(xs: list[str]) -> list[str]:
        return list(dict.fromkeys(xs))

    out = pd.DataFrame({"code": codes.values})
    out["material_good"] = out["code"].isin(good.keys())
    out["material_bad"] = out["code"].isin(bad.keys())

    def text(c: str) -> str:
        parts = []
        if c in good:
            parts.append("好材料: " + "・".join(uniq(good[c])))
        if c in bad:
            parts.append("悪材料: " + "・".join(uniq(bad[c])))
        return " / ".join(parts)
    out["material_text"] = out["code"].map(text)
    out["tob"] = out["code"].isin(tob)
    out["halted"] = out["code"].isin(halted)

    n_cov = disclosure["code"].nunique() if disclosure is not None and len(disclosure) else 0
    coverage = n_cov / max(len(codes), 1)
    meta = {"material_coverage": float(coverage),
            "material_incomplete": bool(coverage < float(mc["coverage_min"])),
            # 銘柄 → ニュースの要約（表題まで入れた文）。api.run_predict が予想の material に入れる。判定には使わない
            "news": {c: s for c in sorted(set(good) | set(bad) | set(titles))
                     if (s := summarize(uniq(good.get(c, [])), uniq(bad.get(c, [])), *titles.get(c, ([], [], []))))}}
    return out, meta
