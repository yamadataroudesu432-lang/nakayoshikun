"""統合自動運転の確かめ: 始める前の点検・配信へ進むための7つの証拠・終わりの整合性15項目・肥しからの再供給の比較。

どれも読むだけで、4ツールのデータは直さない。確かめられないものは OK にせず「不明」と書く。
"""
from __future__ import annotations

import json
import shutil
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stoppred import link, spool

if TYPE_CHECKING:
    from stoppred.autopilot import Flight

OK, NG, UNKNOWN, NONE = "OK", "NG", "不明", "対象外"
COMPARE_DAYS = 5
TOOLS = {"extractor": "抽出ロイド君", "nakayoshi": "仲良し君", "erume": "erume", "koyashi": "肥し"}


def tz_hours() -> float:
    """この PC の時差。4ツールの記録は PC の時刻で書かれるので、日本時間でないと日付がずれる。"""
    return datetime.now().astimezone().utcoffset().total_seconds() / 3600


# ---------------------------------------------------------------------------
# 始める前の点検
# ---------------------------------------------------------------------------
def preflight(f: Flight) -> list[tuple[str, str]]:
    """始めてはいけない理由の (番号, 説明)。空なら始めてよい。"""
    out = []
    low = f.cfg["preflight"]["min_free_gb"]
    for name, p in {"なかよし君": f.root, "抽出ロイド君": f.ex_out, "一時保存": spool.base(f)}.items():
        free = spool.free_gb(p)
        if free < low:
            out.append(("E701", f"{name}のドライブの空きが {free:.1f}GB しかない（下限 {low}GB）"))
    if f.cfg["preflight"]["require_jst"] and tz_hours() != 9:
        out.append(("E702", f"PC の時計が日本時間ではない（時差 {tz_hours():+g} 時間）"))
    last = f.last_seen()
    if last and last - f.clock() > timedelta(minutes=5):
        out.append(("E702", f"PC の時計が戻っている（前の記録 {last:%m/%d %H:%M}、今 {f.clock():%m/%d %H:%M}）"))
    for key, want in f.cfg["preflight"]["versions"].items():
        have = f.st["versions"].get(TOOLS.get(key, ""), "")
        if want and want not in have:
            out.append(("E101", f"{TOOLS.get(key, key)} の版が想定と違う（想定 {want}、今 {have}）"))
    return out


def erume_open(f: Flight) -> str:
    """erume の営業日の判定がなかよし君と食い違えば、その説明。確かめられなければ空。"""
    node = shutil.which("node")
    if not node or not (f.erume / "scripts" / "business_day.py").is_file():
        return ""
    code, out = f.ask([node, "scripts/py.mjs", "scripts/business_day.py", f.day.isoformat()], f.erume, 2)
    return f"erume は {f.day} を休みとみなしている（{out.strip().splitlines()[-1][:60] if out.strip() else ''}）" if code == 3 else ""


# ---------------------------------------------------------------------------
# 配信へ進むための7つの証拠
# ---------------------------------------------------------------------------
def erume_json(f: Flight, script: str, *args: str) -> tuple[int, dict[str, Any] | None]:
    """erume の状態を JSON で聞く。script が無い古い erume なら (-1, None)。"""
    if not (f.erume / "scripts" / script).is_file():
        return -1, None
    code, out = f.ask([shutil.which("node") or "node", f"scripts/{script}", *args], f.erume, 5)
    for line in reversed(out.splitlines()):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            return code, d
    return code, None


def evidences(f: Flight, mode: str) -> list[dict[str, Any]]:
    """[{name, ok, why}] を7件。1つでも ok でなければ配信しない。"""
    from stoppred.autopilot import KIND, VARIANT, Hold, _at, _json
    from stoppred.erume_deliver import erume_screen_up
    day, body = f.day.isoformat(), _json(f.artifact()) or {}
    got: list[dict[str, Any]] = []

    def put(name: str, why: str) -> None:
        got.append({"name": name, "ok": not why, "why": why})

    image = next((m for m in _json(f.erume_file(), list) or [] if m.get("variant") == VARIANT[f.slot] and m.get("date") == day), None)
    put("対象日", "" if body.get("target_date") == day and image else
        f"予想の対象日 {body.get('target_date')}・画像の日付 {image.get('date') if image else '無し'}・配信の対象日 {day}")

    want = (f.day if f.slot == "close" else f.cal.prev_business_day(f.day)).isoformat()
    why = ""
    if f.slot == "morning":
        made = link.iso(body.get("generated_at")) if body.get("generated_at") else None
        limit = link.iso(_at(f.day, f.win["extract_until"]))
        if body.get("trade_date") != want:
            why = f"予想の相場日が {body.get('trade_date')}（要るのは {want}）"
        elif not made or datetime.fromisoformat(made) > datetime.fromisoformat(limit):
            why = f"予想が {f.win['extract_until']} までに確定していない（{body.get('generated_at')}）"
    if not why and f.st.get("market_date") and f.st["market_date"] < want:
        why = f"取得した相場日が {f.st['market_date']}（要るのは {want}）"
    put("鮮度", why)

    try:
        f.check_seal()
        img = Path(f.st["seal"].get("image_path", ""))
        why = "" if img.is_file() and spool.digest(img) == f.st["seal"].get("image") else "確認のあとで erume の画像が変わった"
    except Hold as h:
        why = h.why
    put("ハッシュ", why)

    if mode == "auto":
        code, d = erume_json(f, "pre_approval.mjs")
        why = "" if d and d.get("released") is True and d.get("items") else "条件付き完全自動が erume で許されていないか、有効な事前承認が無い"
    else:
        why = "" if mode in ("draft", "dryrun") or erume_screen_up(f.root) else "erume の操作画面が開いていないので承認できない（起動してから retry）"
    put("承認", why)

    code, d = erume_json(f, "register_status.mjs", "--kind", KIND[f.slot], "--date", day, "--json")
    if code == -1:
        why = "erume が古く、配信登録の途中の記録を確かめられない（erume を新しくする）"
    elif code != 0 or not d:
        why = "結果の分からない配信登録がある" if d and d.get("unresolved") else "erume の配信登録の記録を確かめられない"
    else:
        why = "もう配信登録している" if d.get("registered") else ""
    put("重複", why)

    now = f.clock()
    put("時刻", "" if now.date() == f.day and now <= _at(f.day, f.win["deliver_until"]) else
        f"{f.day:%m/%d} の最終締切 {f.win['deliver_until']} を過ぎたので配信しない")

    link.sync(f)
    put("記録", "・".join(link.verify(f, [n for n in ("extract", "collect", "predict", "prepare") if f.step(n)["state"] == "done"])[:3]))
    return got


# ---------------------------------------------------------------------------
# 終わりの整合性15項目（相違は書くだけ。元のデータは直さない）
# ---------------------------------------------------------------------------
def _history(f: Flight) -> list[dict[str, str]]:
    """答え合わせの積み上げ（data/history/…/records.csv）の、この日の行。"""
    import csv
    p = f.root / "data" / "history" / f.cfg["run"]["main_strategy"] / "records.csv"
    try:
        with open(p, encoding="utf-8-sig", newline="") as fh:
            return [r for r in csv.DictReader(fh) if r.get("date") == f.day.isoformat()]
    except OSError:
        return []


def crosscheck(f: Flight) -> list[dict[str, Any]]:
    from stoppred.autopilot import KIND, STEPS, _json
    day, out = f.day.isoformat(), []
    pred = _json(f.out_dir(f.cfg["run"]["main_strategy"]) / "predict.json") or {}
    judge = _json(f.out_dir(f.cfg["run"]["main_strategy"]) / "judge.json") or {} if f.slot == "close" else {}
    main = pred if f.slot == "morning" else judge
    done = {n: f.step(n)["state"] == "done" for n in STEPS}
    kept = f.st.get("stored", {})

    def put(no: int, check: str, result: str, detail: str) -> None:
        out.append({"no": no, "check": check, "result": result, "detail": detail})

    def same(no: int, check: str, values: dict[str, Any], *, least: int = 2) -> None:
        """分かっている値どうしを比べる。分かる値が least 個に足りなければ不明。"""
        have = {k: v for k, v in values.items() if v not in (None, "")}
        text = "・".join(f"{k} {'不明' if v in (None, '') else v}" for k, v in values.items())
        put(no, check, NG if len(set(map(str, have.values()))) > 1 else OK if len(have) >= least else UNKNOWN, text)

    def stored(no: int, check: str, step: str, what: str) -> None:
        """肥しに同じ中身が残ったか（肥しが返した SHA-256 で確かめる）。"""
        k = kept.get(step)
        if not done[step] or not k or k.get("matched") is None:
            put(no, check, UNKNOWN, f"肥しの{what}との一致は、まだ確かめられていない")
        else:
            # 予想の回で要は成果物。通知先を伏せて残すログなどは、そろわなくても食い違いとは言わない
            lost = k.get("missed_files") or []
            bad = k["missed"] and (step != "store_predict" or f.artifact().name in {Path(x).name for x in lost})
            put(no, check, NG if bad else UNKNOWN if k["missed"] else OK, f"肥しと一致 {k['matched']} 件・確かめられない {k['missed']} 件"
                + (f"（{'・'.join(Path(x).name for x in lost[:3])}）" if lost else ""))

    images = _json(f.erume_file(), list) if f.erume else None
    image = next((m for m in images or [] if m.get("date") == day and m.get("sha256") == f.st["seal"].get("image")), None)
    plans = [x for x in (_json(f.erume_file("plan.json"), list) if f.erume else None) or []
             if x.get("kind") == KIND[f.slot] and x.get("date") == day]
    regs = [x for x in (_json(f.erume_file("registered.json"), list) if f.erume else None) or []
            if x.get("kind") == KIND[f.slot] and x.get("date") == day]
    tries = [x for x in ((_json(f.erume_file("register_attempts.json")) if f.erume else None) or {}).get("items", [])
             if x.get("kind") == KIND[f.slot] and x.get("date") == day and not x.get("test")]
    delivered = f.st.get("delivery_status") in ("REGISTERING", "REGISTERED", "SENT_CONFIRMED", "RESULT_UNKNOWN")

    same(1, "対象日", {"運転": day, "なかよし君": main.get("target_date"), "erume の画像": image and image.get("date"),
                     "erume の計画": plans[0]["date"] if plans else None})
    want = (f.day if f.slot == "close" else f.cal.prev_business_day(f.day)).isoformat()
    same(2, "相場日", {"要る相場日": want, "取得記録": f.st.get("market_date"), **({"予想": pred.get("trade_date")} if f.slot == "morning" else {})})
    stored(3, "取得件数", "store_raw", "取込")
    cover = next((r.get("coverage") for r in reversed(f.usable_runs()) if r.get("coverage")), None)
    lost = [f"{k} {n} 銘柄" for k, v in (cover or {}).items() if isinstance(v, dict) and (n := (v.get("failed") or 0) + (v.get("left") or 0))]
    put(4, "銘柄数", UNKNOWN if not cover else NG if lost else OK,
        "取得記録に銘柄数が無い" if not cover else f"取れなかった: {'・'.join(lost)}" if lost else "対象の銘柄が全部そろった")
    rows, hist = link.picks(pred), _history(f)
    ups, downs = ([str(x.get("code")) for x in pred.get(k, [])] for k in ("stop_high", "stop_low"))
    if hist:
        h = [str(r.get("code")) for r in hist]
        same(5, "予想件数", {"predict.json": len(rows), "答え合わせの積み上げ": len(h)})
        put(6, "銘柄コード", OK if sorted(h) == sorted(ups + downs) and len(set(h)) == len(h) else NG, f"{len(set(h))} 銘柄を照合")
        up = {"up", "上昇", "high", "stop_high"}
        put(7, "予想の方向", OK if sorted(str(r["code"]) for r in hist if r.get("direction") in up) == sorted(ups) else NG,
            f"上昇 {len(ups)}・下落 {len(downs)}")
    else:
        twice = sorted({c for c in ups + downs if (ups + downs).count(c) > 1})
        stored(5, "予想件数", "store_predict", "予想")
        put(6, "銘柄コード", NG if twice else OK if rows else UNKNOWN,
            f"同じ銘柄が2回: {'・'.join(twice)}" if twice else f"{len(rows)} 銘柄に重なり無し" if rows else "予想が無い")
        stored(7, "予想の方向", "store_predict", "予想")
    seal = f.st["seal"].get("artifact")
    put(8, "予想の版", UNKNOWN if not seal else OK if f.artifact().is_file() and f.sha(f.artifact()) == seal else NG,
        f"{f.artifact().name} が、確かめたときと{'同じ' if seal and f.artifact().is_file() and f.sha(f.artifact()) == seal else '違うか、無い'}")
    made = link.iso(pred.get("generated_at")) if pred.get("generated_at") else None
    put(9, "予想した時刻", UNKNOWN if not made else OK if made < link.iso(datetime(f.day.year, f.day.month, f.day.day, 9)) else NG,
        f"予想の確定 {made or '不明'}（寄り付きは 9:00）")
    if f.slot == "morning":
        put(10, "答え合わせ", NONE, "大引け後の運転で見る")
    else:
        stored(10, "答え合わせ", "store_predict", "答え合わせ")
    same(11, "画像", {"確かめた画像": f.st["seal"].get("image"), "erume の画像の記録": image and image.get("sha256"),
                    "配信計画": plans[0].get("imageSha256") if plans else None})
    if not delivered:
        for no, name in ((12, "配信日と種類"), (13, "宛先と人数"), (14, "配信記録")):
            put(no, name, NONE, "この運転では配信していない")
    else:
        put(12, "配信日と種類", OK if plans and regs else NG, f"計画 {len(plans)} 件・登録 {len(regs)} 件")
        put(13, "宛先と人数", UNKNOWN, "人数は erume の確認番号に結び付けて erume が確かめている。ここでは見られない")
        stored(14, "配信記録", "store_delivery", "配信記録")
    lack = [n for n in link.ROUTE if done[n] and link.verify(f, [n])]
    double = ["配信登録"] if len(regs) > 1 else []
    again = [x for x in tries if x.get("state") in ("REGISTERED", "SENT_CONFIRMED")]
    double += ["配信登録の試み"] if len(again) > 1 else []
    put(15, "重複と欠番", NG if lack or double else OK,
        "・".join([*(f"{n} の記録が無い" for n in lack), *(f"{n} が2回" for n in double)]) or "重なりも抜けも無い")
    return out


# ---------------------------------------------------------------------------
# 肥しからの再供給の比較（5営業日続けて同じと確かめるまで、肥し方式は使わない）
# ---------------------------------------------------------------------------
def compare_path(root: Path) -> Path:
    return root / "out" / "autopilot" / "resupply.json"


def compare(root: Path, day: date, purpose: str, *, collect=None) -> dict[str, Any]:
    """同じ日のデータをファイル方式と肥し方式でそれぞれ集め、名前・件数・相場日・SHA-256 を比べて残す。data/raw は変えない。"""
    from stoppred.autopilot import _json, _now, _write_json
    from stoppred.koyashi import KoyashiError
    if collect is None:
        from stoppred.collect import _collect_once as collect
    got: dict[str, dict[str, str]] = {}
    dates: dict[str, Any] = {}
    why = ""
    with tempfile.TemporaryDirectory() as tmp:
        for name, ko in (("ファイル", False), ("肥し", True)):
            raw = Path(tmp) / name
            try:
                res = collect(day, purpose=purpose, root=root, raw_dir=raw, koyashi=ko, force=True)
            except (KoyashiError, OSError) as e:
                why = f"{name}から集められない: {e}"
                break
            rec = _json(raw / ("collect.json" if purpose == "predict" else "collect_judge.json")) or {}
            got[name] = {p.name: spool.digest(p) for p in sorted(raw.rglob("*")) if p.is_file() and not p.name.startswith("collect")}
            dates[name] = (rec.get("trade_date"), sorted(str(m.get("file", "")).removesuffix(".json") for m in rec.get("manifests", [])))
            if res.missing or not got[name]:
                why = f"{name}では必須がそろわない（{'・'.join(res.missing) or 'ファイルが無い'}）"
                break
    if not why:
        a, b = got["ファイル"], got["肥し"]
        diff = sorted(set(a) ^ set(b)) + sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
        why = f"違うファイル {len(diff)} 件（{'・'.join(diff[:3])}）" if diff else "" if dates["ファイル"] == dates["肥し"] else "取得記録か相場日が違う"
    row = {"ok": not why, "why": why, "files": len(got.get("ファイル", {})), "at": _now().isoformat(timespec="seconds")}
    p = compare_path(root)
    body = _json(p) or {"schema": "nakayoshi-resupply/1", "days": {}}
    body["days"].setdefault(purpose, {})[day.isoformat()] = row
    _write_json(p, body)
    return row


def resupply_ready(root: Path, purpose: str, before: date, cal: Any) -> tuple[bool, str]:
    """before より前の営業日が5日続けて一致しているか。1日でも違う・抜けていれば数え直し。"""
    from stoppred.autopilot import _json
    days = ((_json(compare_path(root)) or {}).get("days") or {}).get(purpose, {})
    if not days:
        return False, "まだ1日も比べていない"
    d, n = before, 0
    if before.isoformat() not in days:
        d = cal.prev_business_day(before)
    while n < COMPARE_DAYS and days.get(d.isoformat(), {}).get("ok"):
        n, d = n + 1, cal.prev_business_day(d)
    return n >= COMPARE_DAYS, f"{COMPARE_DAYS} 営業日続けて一致した" if n >= COMPARE_DAYS else f"続けて一致したのは {n} 日（{COMPARE_DAYS} 日要る）"
