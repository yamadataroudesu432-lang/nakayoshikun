"""入力データの集まり具合と、今のデータで予想したときの信用度（目安）。

config/source_info.toml（論理名ごとの取得元・代用のしかた・重み・掛け率）を読む。
  集まり具合（%） … 重み（weight）付きで、そろっている入力の割合
  信用度（%）     … そろっていない入力ごとの掛け率（keep）を掛けたもの。keep は「その入力が無いとき、
                     全部そろったときと同じ銘柄が残る割合」を過去の日で測った値（tools/measure_confidence.py）。
                     当たる確率ではなく、全部そろったときの予想にどれだけ近いかの目安
  レベル（0〜5）  … 5 全部そろった / 4 必須はそろった（推奨の一部が無い）/ 3 必須を代用・信用度 70% 以上 /
                     2 必須を代用・40〜70% / 1 必須を代用・40% 未満 / 0 予想できない

assess() は予想を流す前の見積もり（ファイルの有無と PTS のファイル名の日付だけを見る。数秒で終わる）。
data_quality() は予想を流したあとの実際（代用した入力が分かっている）。predict.json の data_quality に載る。
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

INFO_NAME = "source_info.toml"
LEVEL_TEXT = {
    5: "全部そろった",
    4: "必須はそろった（推奨の一部が無い）",
    3: "代用あり・信用度 70% 以上",
    2: "代用あり・信用度 40〜70%",
    1: "代用あり・信用度 40% 未満",
    0: "予想できない",
}
_CACHE: dict[str, tuple[float, dict]] = {}


def _config_dir(root_or_config: str | Path) -> Path:
    p = Path(root_or_config)
    return p if (p / INFO_NAME).exists() or p.name == "config" else p / "config"


def load_info(root_or_config: str | Path) -> dict[str, dict[str, Any]]:
    """config/source_info.toml（論理名 → 項目）。無い・読めなければ空。"""
    p = _config_dir(root_or_config) / INFO_NAME
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}
    hit = _CACHE.get(str(p))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        with open(p, "rb") as f:
            d = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    _CACHE[str(p)] = (mt, d)
    return d


def substitute_text(logical: str, root_or_config: str | Path) -> str:
    return str(load_info(root_or_config).get(logical, {}).get("substitute") or "無いものとして続ける")


def _keep(info: dict, logical: str, status: str) -> float:
    i = info.get(logical, {})
    if status == "fallback":
        return float(i.get("keep_fallback", 1.0))
    return float(i.get("keep", 1.0))


def level_of(required_ok: bool, all_ok: bool, confidence: float, can_predict: bool) -> int:
    if not can_predict:
        return 0
    if all_ok:
        return 5
    if required_ok:
        return 4
    if confidence >= 0.7:
        return 3
    if confidence >= 0.4:
        return 2
    return 1


def score(statuses: dict[str, str], required: dict[str, bool], info: dict, can_predict: bool,
          keeps: dict[str, float] | None = None) -> dict[str, Any]:
    """statuses: 論理名 → ok / fallback / substitute / missing / wrongday / broken。数えるのは weight > 0 の論理名だけ。
    substitute（別のデータで代わりを作った・作れる）は keeps の掛け率（無ければ keep）で数え、必須はそろっていない扱い。"""
    keeps = keeps or {}
    counted = [k for k in statuses if float(info.get(k, {}).get("weight", 0)) > 0]
    total = sum(float(info[k]["weight"]) for k in counted) or 1.0
    have = 0.0
    conf = 1.0
    for k in counted:
        st = statuses[k]
        w = float(info[k]["weight"])
        if st == "ok":
            have += w
        elif st == "fallback":
            have += w * _keep(info, k, st)
            conf *= _keep(info, k, st)
        elif st == "substitute":
            kp = float(keeps.get(k, _keep(info, k, st)))
            have += w * kp
            conf *= kp
        else:
            conf *= _keep(info, k, st)
    req_ok = all(statuses.get(k) in ("ok", "fallback") for k in counted if required.get(k))
    all_ok = all(statuses.get(k) == "ok" for k in counted)
    lv = level_of(req_ok, all_ok, conf, can_predict)
    return {"coverage": round(have / total, 4), "confidence": round(conf if can_predict else 0.0, 4),
            "level": lv, "level_max": 5, "level_text": LEVEL_TEXT[lv]}


# ---------------------------------------------------------------------------
# 予想を流す前の見積もり（メイン画面）
# ---------------------------------------------------------------------------
@dataclass
class InputRow:
    logical: str
    label: str
    required: bool
    status: str                 # ok / fallback / missing / wrongday
    files: list[str] = field(default_factory=list)
    note: str = ""
    info: dict[str, Any] = field(default_factory=dict)

    @property
    def mark(self) -> str:
        if self.status == "ok":
            return "✓"
        if self.status in ("fallback", "substitute"):
            return "⚠"
        return "✗" if self.required else "⚠"

    @property
    def status_text(self) -> str:
        return {"ok": "あり", "fallback": "代わりのファイルで読む", "missing": "無い",
                "substitute": "無い（別のデータで代わりを作る）",
                "wrongday": "別の日のファイルしか無い"}.get(self.status, self.status)


@dataclass
class Readiness:
    target_date: date
    trade_date: date | None
    raw_dir: Path
    exists: bool
    ready: bool
    rows: list[InputRow]
    coverage: float
    confidence: float
    level: int
    level_text: str
    can_predict: bool          # 必須がそろっていて、そのまま予想できる
    can_substitute: bool       # 代用すれば予想できる
    note: str = ""

    @property
    def missing(self) -> list[InputRow]:
        return [r for r in self.rows if r.status not in ("ok",)]

    def summary(self) -> str:
        if not self.exists:
            return "入力フォルダがまだ無い"
        pct = lambda v: f"{v * 100:.0f}%"   # noqa: E731
        return (f"レベル {self.level}/5（{self.level_text}）・集まり具合 {pct(self.coverage)}・"
                f"信用度 {pct(self.confidence)}")


def _date_in_name(name: str) -> date | None:
    from stoppred.loaders._pts import _date_in_name as f
    return f(name)


def assess(raw_dir: str | Path, target_date: date, root: str | Path, *, cal=None) -> Readiness:
    """data/raw/<対象日>/ を見て、どの入力がそろっているかと、今予想したときのレベル・信用度を出す。"""
    from stoppred.core.discover import discover, load_sources, ready_state
    root = Path(root)
    raw = Path(raw_dir)
    info = load_info(root)
    sources, _ = load_sources(root / "config" / "sources.toml")
    trade = None
    if cal is not None:
        try:
            trade = cal.prev_business_day(target_date)
        except Exception:  # noqa: BLE001
            trade = None
    shown = [k for k in sources if k in info and float(info[k].get("weight", 0)) > 0]
    if not raw.is_dir():
        rows = [InputRow(k, info[k].get("label", k), sources[k].required, "missing", info=info[k]) for k in shown]
        sc = score({r.logical: r.status for r in rows}, {k: sources[k].required for k in shown}, info, False)
        return Readiness(target_date, trade, raw, False, False, rows, sc["coverage"], 0.0, 0, LEVEL_TEXT[0],
                         False, False, note="入力フォルダがまだ無い（① 予想用のデータを取り込む）")
    try:
        inv = discover(raw, root / "config" / "sources.toml", require_ready=False)
    except Exception as e:  # noqa: BLE001
        rows = [InputRow(k, info[k].get("label", k), sources[k].required, "missing", info=info[k]) for k in shown]
        return Readiness(target_date, trade, raw, True, False, rows, 0.0, 0.0, 0, LEVEL_TEXT[0], False, False,
                         note=f"入力フォルダを読めない: {e}")
    rows: list[InputRow] = []
    for k in shown:
        s = sources[k]
        files = [f.name for f in inv.get(k)]
        status, note = "ok" if files else "missing", ""
        if files and k in ("pts_night", "pts_day") and trade is not None:
            cands = [f.name for f in (inv.candidates.get(k) or inv.get(k))]
            dated = [(n, _date_in_name(n)) for n in cands]
            if dated and all(d is not None and d != trade for _, d in dated):
                status = "wrongday"
                note = f"相場日 {trade:%m/%d} の分が無い（あるのは " + "・".join(sorted({f'{d:%m/%d}' for _, d in dated})) + "）"
        if not files and s.fallback and inv.get(s.fallback):
            status = "fallback"
            files = [f.name for f in inv.get(s.fallback)]
            note = f"{info.get(s.fallback, {}).get('label', s.fallback)} で読む"
        if len(files) > 3:
            files = files[:2] + [f"…ほか {len(files) - 2} 本"]
        rows.append(InputRow(k, info[k].get("label", k), s.required, status, files, note, info[k]))
    keeps: dict[str, float] = {}
    q = next((r for r in rows if r.logical == "quote_today"), None)
    if q is not None and q.status == "missing":
        # 当日の4本値が無くても、JPXクオート（終値と前日比）があれば代わりを作る（loaders/substitute.py。
        # [substitute] quote_today。ファイル名だけを見る。JPX株価の日足・途中までの JPX株価は読んでみないと分からない）
        from stoppred.loaders.substitute import JQUOTE_JSON, JQUOTE_XLSX, enabled
        jq = [f.name for f in list(inv.ignored) + list(inv.unmatched)
              if JQUOTE_JSON.match(f.name) or JQUOTE_XLSX.search(f.name)]
        if jq and enabled(root):
            q.status = "substitute"
            q.files = jq[:2] + ([f"…ほか {len(jq) - 2} 本"] if len(jq) > 3 else jq[2:3])
            q.note = "JPXクオートで終値・前日終値を作る（高値・安値は無いので一時ストップは見ない）"
            keeps["quote_today"] = float(info.get("quote_today", {}).get("keep_jquote", _keep(info, "quote_today", "")))
    gone = [r.logical for r in rows if r.status in ("missing", "wrongday")]
    by = {r.logical: r for r in rows}
    from stoppred.loaders import limit_calc
    if limit_calc.enabled(root):
        # JAX が無い日（[substitute] jax_missing）: 値幅表は当日の4本値から計算し、空売り規制は東証の分で見る
        for k, base, note in (("limit_master", "quote_today", "当日の終値と東証の値幅表で計算する"),
                              ("short_sale_jax_night", "short_sale_jpx", "東証の空売り規制だけで判定する")):
            if k in by and base in by and by[k].status == "missing" and by[base].status in ("ok", "fallback", "substitute"):
                by[k].status, by[k].note = "substitute", note
    if gone:
        # 名前で見つからない入力は、未使用のファイルの見出しから代わりになりそうなものを探す（core/autosub.py。
        # [substitute] auto_files。本当に使えるかは予想のときにレイアウト検証・日付の照合で確かめる）
        try:
            from stoppred.core.autosub import settings as _aset
            from stoppred.core.autosub import suggest
            hits = suggest(inv, root, gone, trade, target_date)
            auto_keep = _aset(root)["auto_keep"]
        except Exception:  # noqa: BLE001  探せなくても見積もりは今までどおり
            hits, auto_keep = {}, 1.0
        for r in rows:
            if r.logical in hits:
                name, sheet = hits[r.logical]
                r.status = "substitute"
                r.files = [name + (f"［{sheet}］" if sheet else "")]
                r.note = f"名前は違うが、中身（見出し）が合う {r.files[0]} で代用する（予想のときに検証する）"
                keeps[r.logical] = float(info.get(r.logical, {}).get("keep_auto", auto_keep))
    pn = by.get("pts_night")
    if pn is not None and trade is not None and pn.status != "ok":
        # 前の晩は 相場日の FSA四本値_夜 がまだ出ていない。相場情報_夜（取った時刻までの夜間取引）で代用する（loaders/day_ref.py）
        from stoppred.core.autosub import settings as _aset
        from stoppred.loaders.day_ref import find_board
        board = find_board([f.name for f in inv.unmatched], trade, target_date)
        if board and _aset(root)["auto_files"]:
            pn.status, pn.files = "substitute", [board]
            pn.note = f"{trade:%m/%d} の夜の途中までの値（{board}）で代用する（予想のときに検証する）"
            keeps["pts_night"] = float(info.get("pts_night", {}).get("keep_board", 1.0))
    st = {r.logical: r.status for r in rows}
    req = {k: sources[k].required for k in shown}
    can_predict = all(st[k] in ("ok", "fallback", "substitute") for k in shown if req[k])
    # 代用するなら、当日の終値の元（4本値・日報、無ければ JAX ナイトか夜間PTS）があればよい（loaders/substitute.py）
    night_ok = bool(inv.get("limit_master_night")) or st.get("pts_night") == "ok"
    can_sub = st.get("quote_today") in ("ok", "fallback", "substitute") or night_ok
    sc = score(st, req, info, can_sub, keeps)
    ready, why = ready_state(raw, root / "config" / "sources.toml")
    note = "" if ready else f"まだ読めない: {why}"
    return Readiness(target_date, trade, raw, True, ready, rows, sc["coverage"], sc["confidence"],
                     sc["level"], sc["level_text"], can_predict and ready, can_sub, note)


# ---------------------------------------------------------------------------
# 予想を流したあとの実際（predict.json の data_quality）
# ---------------------------------------------------------------------------
def data_quality(inv, substitutes: list[dict], dropped: list[str], root: str | Path, *,
                 ready: bool = True, dropped_why: dict[str, str] | None = None) -> dict[str, Any]:
    """items の status: substituted（必須を代用した）/ dropped（推奨のファイルはあるが、別の日・読めないので使わなかった）/
    fallback / missing。substituted と dropped は、予想の前の見積もり（assess。ファイルの有無だけを見る）では
    「あり」に見えるので、予想のあとに信用度が見積もりより下がる元になる。reason にそのわけが入る。"""
    info = load_info(root)
    why = dropped_why or {}
    subs = {s["logical"]: s for s in substitutes}
    st: dict[str, str] = {}
    req: dict[str, bool] = {}
    keeps = {k: float(v["keep"]) for k, v in subs.items() if v.get("keep") is not None}
    for k, s in inv.sources.items():
        if k not in info or float(info[k].get("weight", 0)) <= 0:
            continue
        req[k] = s.required
        if k in subs:
            st[k] = "substitute" if k in keeps else "missing"
        elif k in dropped:
            st[k] = "missing"
        elif inv.get(k):
            st[k] = "ok"
        elif s.fallback and inv.get(s.fallback):
            st[k] = "fallback"
        else:
            st[k] = "missing"
    sc = score(st, req, info, True, keeps)
    items = []
    for k, v in st.items():
        if v == "ok":
            continue
        i = info.get(k, {})
        if k in subs:
            status = "substituted"
        elif k in dropped and inv.get(k):
            status = "dropped"
        else:
            status = "fallback" if v == "fallback" else "missing"
        items.append({"logical": k, "label": i.get("label", k), "required": req[k], "status": status,
                      "reason": subs.get(k, {}).get("reason", "") or (why.get(k, "") if status == "dropped" else ""),
                      "how": subs.get(k, {}).get("how", "") or i.get("substitute", ""),
                      "site": i.get("site", ""), "url": i.get("url", ""), "file": i.get("file", ""),
                      **({"keep": keeps[k]} if k in keeps else {}),
                      # 中身を調べて自動で見つけたファイルで代用したとき（core/autosub.py）: 元ファイルと銘柄数
                      **{x: subs[k][x] for x in ("auto", "source_file", "rows") if k in subs and x in subs[k]}})
    return {**sc, "ready": bool(ready), "substituted": [s["logical"] for s in substitutes],
            "dropped": [x["logical"] for x in items if x["status"] == "dropped"], "items": items,
            "basis": "config/source_info.toml の keep（全部そろったときと同じ銘柄が残る割合の目安）"}


__all__ = ["LEVEL_TEXT", "InputRow", "Readiness", "assess", "data_quality", "level_of", "load_info",
           "score", "substitute_text"]
