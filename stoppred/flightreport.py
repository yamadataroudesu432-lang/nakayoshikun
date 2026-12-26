"""統合自動運転の知らせ・運転結果の報告・計画の表示・読むだけのダッシュボード。

  out/autopilot/notices.jsonl              知らせ（情報・警告・重大）。同じ運転・工程・様子は1回だけ
  T_N_E/連携/<対象日>/<run_id>/mismatch.json  整合性15項目の結果
  T_N_E/連携/<対象日>/<run_id>/report.md      運転結果の報告

外へは何も送らない。知らせの文には、鍵・個人の情報・PC の場所を書かない。
"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stoppred import flightcheck, link, spool
from stoppred.core.mask import mask_secrets

if TYPE_CHECKING:
    from stoppred.autopilot import Flight

LEVELS = ("info", "warn", "critical")
LEVEL_TEXT = {"info": "情報", "warn": "警告", "critical": "重大"}
STATUS_TEXT = {"PENDING": "まだ", "QUEUED": "順番待ち", "WAITING_DATA": "データ待ち", "RUNNING": "実行中", "VALIDATING": "確認中",
               "WAITING_APPROVAL": "承認待ち", "RETRYING": "やり直し待ち", "PAUSED": "一時停止", "SUCCESS": "完了",
               "PARTIAL_SUCCESS": "一部だけ完了", "FAILED": "失敗", "BLOCKED": "止めた", "UNKNOWN": "要確認（結果が不明）", "CANCELLED": "しない設定"}
DELIVERY_TEXT = {"PLANNED": "計画まで", "REGISTERING": "登録の途中", "REGISTERED": "登録済み（送信はまだ確かめていない）",
                 "SENT_CONFIRMED": "送信を確認", "RESULT_UNKNOWN": "結果が分からない", "ABORTED": "配信していない"}
_HIDE = ((re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "（メールは伏せた）"), (re.compile(r"\b0\d{1,4}-?\d{1,4}-?\d{3,4}\b"), "（番号は伏せた）"),
         (re.compile(r"(?:[A-Za-z]:\\|\\\\|/(?:home|Users|mnt)/)[^\s、。・）)]*[\\/]"), ""))


def clean(text: str) -> str:
    """知らせに載せてよい文にする（鍵・メール・電話番号・フォルダの場所を落とす）。"""
    text = mask_secrets(text)
    for rx, to in _HIDE:
        text = rx.sub(to, text)
    return text[:300]


def notices_path(root: Path) -> Path:
    return root / "out" / "autopilot" / "notices.jsonl"


def notices(root: Path, last: int = 0) -> list[dict[str, Any]]:
    try:
        lines = notices_path(root).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for x in lines[-last:] if last else lines:
        try:
            out.append(json.loads(x))
        except ValueError:                           # 書いている途中で切れた行
            continue
    return out


def notify(f: Flight, level: str, key: str, text: str) -> bool:
    """1回だけ知らせる。key が同じものは、もう書かない。書けなくても運転は止めない。"""
    if LEVELS.index(level) < LEVELS.index(f.cfg["notify"]["level"]):
        return False
    said = f.st.setdefault("said", [])
    key = f"{link.run_id(f)}/{key}"
    if key in said:
        return False
    row = {"at": link.iso(f.clock()), "level": level, "run_id": link.run_id(f), "key": key, "text": clean(text)}
    try:
        p = notices_path(f.root)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"⚠ 知らせを書けなかった: {e}", flush=True)
        return False
    said.append(key)
    f.save()
    print(f"【{LEVEL_TEXT[level]}】{row['text']}", flush=True)
    return True


# ---------------------------------------------------------------------------
# 報告（STEP 19・20）
# ---------------------------------------------------------------------------
def finish(f: Flight, result: str) -> None:
    """整合性の点検と報告を書く。前に書いたときから様子が変わっていなければ書かない。失敗しても運転の結果は変えない。"""
    from stoppred.autopilot import _json, _write_json
    if not link.enabled(f):
        return
    try:
        folder = link.run_dir(f)
        now = {n: [s["state"], s["attempts"], s.get("why")] for n, s in f.st["steps"].items()}
        now["_"] = [result, f.st.get("delivery_status"), f.st.get("stored"), len(f.st["spool"])]
        if f.st.get("reported") == json.loads(json.dumps(now)) and (folder / "report.md").is_file():
            return
        items = flightcheck.crosscheck(f)
        bad = [x for x in items if x["result"] == flightcheck.NG]
        old = _json(folder / "mismatch.json") or {}
        if old.get("items") != items:
            _write_json(folder / "mismatch.json", {
                "schema_version": link.SCHEMA, "data_type": "mismatch", "run_id": link.run_id(f), "prediction_date": f.day.isoformat(),
                "generated_at": link.iso(f.clock()), "conclusion": "条件付き" if bad else "相違なし", "items": items})
        tmp = folder / "report.md.tmp"
        tmp.write_text(report(f, items), encoding="utf-8")
        tmp.replace(folder / "report.md")
        f.st["reported"] = now
        f.save()
        if bad:
            notify(f, "warn", "mismatch:" + ",".join(str(x["no"]) for x in bad),
                   f"{link.run_id(f)} の点検で食い違いが {len(bad)} 件（{'・'.join(x['check'] for x in bad)}）")
    except Exception as e:  # noqa: BLE001  報告の失敗は運転の失敗にしない
        print(f"⚠ 運転の報告を書けなかった: {type(e).__name__}: {e}", flush=True)


def report(f: Flight, items: list[dict[str, Any]]) -> str:
    from stoppred.autopilot import MODES, SLOTS, STEPS
    whole = link.overall(f)
    bad = [x for x in items if x["result"] == flightcheck.NG]
    dark = [x for x in items if x["result"] == flightcheck.UNKNOWN]

    def cell(v: Any) -> str:
        return clean(str(v)).replace("|", "／").replace("\n", " ")
    head = STATUS_TEXT[whole] + ("（条件付き: 食い違いあり）" if bad else "")
    out = [f"# 運転結果 {link.run_id(f)}", "", f"- 結果: **{head}**", f"- 対象日・時間帯: {f.day}・{SLOTS[f.slot]}",
           f"- 運転モード: {MODES[f.mode][0]}・配信モード: {f.deliver_mode()}", f"- 書いた時刻: {f.clock():%Y-%m-%d %H:%M}",
           f"- 配信: {DELIVERY_TEXT.get(f.st.get('delivery_status') or '', 'していない')}",
           f"- 肥しに入れ直す予定: {len(f.st['spool'])} 件", "", "## 工程", "", "| 工程 | 様子 | 回数 | 終わった時刻 | 理由・注記 |", "|---|---|---|---|---|"]
    for n, label in STEPS.items():
        s = f.st["steps"].get(n)
        out.append(f"| {label} | {STATUS_TEXT[link.status_of(f, n)] if s else 'まだ'} | {s['attempts'] if s else 0} | "
                   f"{(s or {}).get('at', '')[11:16] or '—'} | {cell((s or {}).get('why') or '')} |")
    out += ["", "## 整合性の点検（15項目）", "", f"食い違い {len(bad)} 件・確かめられない {len(dark)} 件。食い違っても、元のデータは直していない。", "",
            "| 番号 | 点検 | 結果 | 説明 |", "|---|---|---|---|"]
    out += [f"| {x['no']} | {x['check']} | {x['result']} | {cell(x['detail'])} |" for x in items]
    if f.st.get("evidences"):
        out += ["", "## 配信の前に確かめた7つの証拠", "", "| 証拠 | 結果 | 理由 |", "|---|---|---|"]
        out += [f"| {x['name']} | {'そろった' if x['ok'] else '足りない'} | {cell(x['why'])} |" for x in f.st["evidences"]]
    out += ["", "## 使ったツールの版", ""] + [f"- {k}: {cell(v)}" for k, v in f.st.get("versions", {}).items()]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# 計画の表示（何も書かない）
# ---------------------------------------------------------------------------
def plan(f: Flight) -> list[str]:
    """今 run したら何をするか。コマンドは流さず、どのフォルダにも書かない。"""
    from stoppred.autopilot import MODES, PASSED, SLOTS, STEPS
    out = [f"計画 {f.day} {SLOTS[f.slot]}（{MODES[f.mode][0]}・配信 {f.deliver_mode()}）※ 見るだけ。何も書かず、何も流さない"]
    if not f.cal.is_business_day(f.day):
        return [*out, "  休場日なので何もしない"]
    out.append(f"  取得 {f.win['extract_from']}〜{f.win['extract_until']}・配信の目標 {f.win['deliver_target']}・最終締切 {f.win['deliver_until']}")
    good = f.usable_runs()
    for n, label in STEPS.items():
        s = f.st["steps"].get(n) or {"state": "pending"}
        if not f.wants(n):
            what = "流さない（このモードの対象外）"
        elif n == "deliver" and f.deliver_mode() == "forbid":
            what = "しない（配信禁止）"
        elif s["state"] in PASSED and s["state"] != "off":
            what = "終わっているので飛ばす"
        elif s["state"] in ("failed", "held", "confirm"):
            what = f"止まっている（{s.get('why', '')}）"
        elif n == "extract" and good:
            what = f"もうある取得記録を使う（{good[-1]['_file']}）"
        elif n.startswith("store_"):
            what = "肥しに入れる" if f.koyashi else "肥しが見つからないので一時保存に残す"
        elif n == "deliver" and f.registered():
            what = "もう配信登録しているので送らない"
        else:
            what = "流す"
        out.append(f"  - {label}: {what}")
    return out


# ---------------------------------------------------------------------------
# ダッシュボード（読むだけ）
# ---------------------------------------------------------------------------
def snapshot(root: Path, day: date) -> dict[str, Any]:
    """画面に出すもの。記録に無い値は None（画面では「不明」）。"""
    from stoppred.autopilot import SLOTS, _json, halted, load_config, state_path
    cfg = load_config(root)
    out: dict[str, Any] = {"date": day.isoformat(), "halted": halted(root), "slots": {}, "notices": notices(root, 20)[::-1]}
    for slot, title in SLOTS.items():
        st = _json(state_path(root, day, slot))
        run = _json(link.folder(root)[0] / day.isoformat() / link.run_id_of(day, slot, (st or {}).get("run_seq", 1)) / "run.json")
        items = (_json(link.folder(root)[0] / day.isoformat() / link.run_id_of(day, slot, (st or {}).get("run_seq", 1)) / "mismatch.json")
                 or {}).get("items")
        out["slots"][slot] = {
            "title": title, "deadline": cfg["slots"][slot]["deliver_until"], "target": cfg["slots"][slot]["deliver_target"],
            "status": (run or {}).get("processing_status"), "mode": (run or {}).get("mode"), "delivery_mode": (run or {}).get("delivery_mode"),
            "started_at": (run or {}).get("started_at"), "updated_at": (run or {}).get("updated_at"), "steps": (run or {}).get("steps") or {},
            "versions": (st or {}).get("versions") or {}, "market_date": (st or {}).get("market_date"),
            "delivery": (st or {}).get("delivery_status"), "waiting_store": len(st["spool"]) if st else None,
            "mismatch": None if items is None else [x for x in items if x["result"] == flightcheck.NG], "unknown": None if items is None else
            sum(x["result"] == flightcheck.UNKNOWN for x in items)}
        pred = _json(root / "out" / day.isoformat() / cfg["run"]["main_strategy"] / "predict.json")
        judged = _json(root / "out" / day.isoformat() / cfg["run"]["main_strategy"] / "judge.json")
        out["slots"][slot]["picks"] = len(link.picks(pred)) if pred else None
        out["slots"][slot]["judged"] = bool(judged) if slot == "close" else None
    out["free_gb"] = round(spool.free_gb(root), 1)
    return out


def page(d: dict[str, Any], now: datetime) -> str:
    from stoppred.autopilot import STEPS

    def e(v: Any) -> str:
        return html.escape(clean(str(v))) if v not in (None, "") else '<span class="q">不明</span>'

    def left(s: dict[str, Any]) -> str:
        h, m = map(int, s["deadline"].split(":"))
        t = datetime.fromisoformat(d["date"]) + timedelta(hours=h, minutes=m) - now
        return "過ぎた" if t < timedelta(0) else f"あと {int(t.total_seconds() // 3600)}時間{int(t.total_seconds() // 60 % 60)}分"
    parts = []
    for s in d["slots"].values():
        if not s["steps"]:
            parts.append(f"<section><h2>{e(s['title'])}</h2><p>まだ流していない。最終締切 {e(s['deadline'])}（{left(s)}）</p></section>")
            continue
        rows = "".join(f"<tr class='{(x or {}).get('status', '')}'><td>{e(label)}</td><td>{e(STATUS_TEXT.get((x or {}).get('status', ''), 'まだ'))}</td>"
                       f"<td>{e((x or {}).get('at', '')[11:16]) if (x or {}).get('at') else '—'}</td><td>{e(x['reason']) if x and x.get('reason') else ''}</td></tr>"
                       for n, label in STEPS.items() for x in [s["steps"].get(n)])
        ng = s["mismatch"]
        facts = {"全体": STATUS_TEXT.get(s["status"] or ""), "モード": s["mode"], "配信モード": s["delivery_mode"], "始めた": (s["started_at"] or "")[11:16],
                 "配信の目標・最終締切": f"{s['target']}・{s['deadline']}（{left(s)}）", "相場日": s["market_date"], "予想の件数": s["picks"],
                 "配信": DELIVERY_TEXT.get(s["delivery"] or "", "していない"), "肥しに入れ直す予定": s["waiting_store"],
                 "食い違い": None if ng is None else f"{len(ng)} 件（確かめられない {s['unknown']} 件）",
                 "版": "・".join(f"{k} {v}" for k, v in s["versions"].items())}
        parts.append(f"<section><h2>{e(s['title'])}</h2><dl>" + "".join(f"<dt>{k}</dt><dd>{e(v)}</dd>" for k, v in facts.items()) +
                     f"</dl><table><tr><th>工程</th><th>様子</th><th>時刻</th><th>理由</th></tr>{rows}</table></section>")
    said = "".join(f"<li class='{x.get('level')}'>{e(str(x.get('at', ''))[5:16].replace('T', ' '))}　{e(LEVEL_TEXT.get(x.get('level', ''), ''))}　{e(x.get('text'))}</li>"
                   for x in d["notices"]) or "<li>まだ無い</li>"
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta http-equiv="refresh" content="15"><meta name="viewport" content="width=device-width">
<title>統合自動運転</title><style>
body{{font:15px/1.7 system-ui,"Yu Gothic UI",Meiryo,sans-serif;margin:0 auto;max-width:1000px;padding:16px;background:#f6f7f9;color:#1d2330}}
section{{background:#fff;border:1px solid #d9dee7;border-radius:8px;padding:12px 16px;margin:12px 0}}h1{{font-size:20px}}h2{{font-size:17px;margin:0 0 8px}}
dl{{display:grid;grid-template-columns:max-content 1fr;gap:2px 16px;margin:0 0 12px}}dt{{color:#5a6475}}dd{{margin:0}}
table{{border-collapse:collapse;width:100%}}th,td{{border-top:1px solid #e6e9ef;padding:4px 8px;text-align:left;vertical-align:top}}
.FAILED td,.BLOCKED td,.UNKNOWN td,.critical{{background:#fdeceb}}.RETRYING td,.PARTIAL_SUCCESS td,.warn{{background:#fff6e0}}.q{{color:#8a5a00}}ul{{padding-left:18px}}
</style><h1>統合自動運転 {e(d['date'])}{'　' + e(d['halted']) if d['halted'] else ''}</h1>
<p>見るだけの画面です。15秒ごとに読み直します（{now:%H:%M:%S}）。空き容量 {e(d['free_gb'])}GB</p>{''.join(parts)}<section><h2>知らせ</h2><ul>{said}</ul></section></html>"""


def serve(root: Path, port: int, *, now=None, ready=None) -> int:
    """127.0.0.1 だけで開く。GET しか受けない。"""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from stoppred.autopilot import _now
    clock = now or _now

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"):
                return self.send_error(403)
            if self.path not in ("/", "/data.json"):
                return self.send_error(404)
            try:
                d = snapshot(root, clock().date())
                body, kind = (page(d, clock()), "text/html") if self.path == "/" else (json.dumps(d, ensure_ascii=False), "application/json")
            except Exception as e:  # noqa: BLE001
                return self.send_error(500, type(e).__name__)
            self.send_response(200)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_: Any) -> None:
            pass
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as srv:
        print(f"ダッシュボード: http://127.0.0.1:{srv.server_port}/ （見るだけ。止めるときは Ctrl+C）", flush=True)
        if ready:
            ready(srv)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
