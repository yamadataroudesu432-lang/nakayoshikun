"""時刻を数分先にした試験運転（配信なし・見本データ）。

  python trial.py <試験用のフォルダ> [--min 3] [--slot morning|close|both]

試験用のフォルダには nk（なかよし君）・ex（抽出ロイド君）・er（erume）の写しを置いておく。
今の時刻から --min 分後を「2026-12-29 05:40（寄り前）」「17:40（大引け後）」とみなして、
なかよし君の見張りと同じ処理（autopilot.tick）を10秒ごとに流す。PC の時計・予約・いつものフォルダは変えない。
データは tests/synth.py の作りもの。取得・肥やし・エルメには触れない（ex の cli.py は、呼ばれたら失敗する見張り役に替える）。
"""
import argparse, contextlib, hashlib, json, os, re, shutil, subprocess, sys, time
from datetime import date, datetime, timedelta
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("base"); ap.add_argument("--min", type=float, default=3); ap.add_argument("--slot", default="both")
ap.add_argument("--limit", type=float, default=25)
a = ap.parse_args()
B = Path(a.base).resolve()
if not (B / "trial_ok.txt").is_file():
    sys.exit("試験用のフォルダに trial_ok.txt が無い（いつものフォルダで動かさないための目印）")
NK, EX, ER, TNE = B / "nk", B / "ex", B / "er", B / "T_N_E"
sys.stdout.reconfigure(encoding="utf-8")
T, D = date(2026, 12, 29), date(2026, 12, 28)
sys.path[:0] = [str(NK), str(NK / "tests")]
os.environ.update(NAKAYOSHI_STORE="0", PYTHONUTF8="1")
os.environ.setdefault("PYTHON", sys.executable)
os.environ.pop("STOPPRED_EXTRACTOR_OUT", None)
LOG = B / "log.txt"
OUT = EX / "output"
CALLED = B / "取得が呼ばれた.txt"


def say(*x):
    s = f"[{datetime.now():%H:%M:%S}] " + " ".join(str(i) for i in x)
    print(s, flush=True)
    with open(B / "結果.txt", "a", encoding="utf-8") as f:
        f.write(s + "\n")


def put(p, b):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(b if isinstance(b, str) else json.dumps(b, ensure_ascii=False), encoding="utf-8")


sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
stamp = lambda p, when: os.utime(p, (when.timestamp(),) * 2)


def seed(day, mode, begin, end, hour, **kw):
    """見本の取得結果と取得記録を、抽出ロイド君の output と同じ形で置く。"""
    from synth import make_raw
    raw = make_raw(B / "raw" / mode, target=T, trade=D, **kw)
    dst, rec, ymd = OUT / "raw" / day.isoformat(), [], day.strftime("%Y%m%d")
    dst.mkdir(parents=True, exist_ok=True)
    for p in sorted(raw.iterdir()):
        if p.name.startswith("_") or (mode == "batch_stop" and f"_{D:%Y%m%d}_" in p.name):
            continue
        quote = "_jpxquote_" in p.name
        n = re.sub(r"_(\d{8})_(\d{6})(?=\.xlsx$)", lambda m: f"_{ymd}_{hour}{m[2][2:]}", p.name) if quote else p.name
        q = (OUT if quote else dst) / n
        shutil.copy2(p, q)
        stamp(q, end - timedelta(minutes=5))
        rec.append({"path": q.relative_to(OUT).as_posix(), "kind": "raw", "source": "JPX株価" if quote else "JPX", "sheet": "",
                    "rows": None, "saved_at": (end - timedelta(minutes=5)).isoformat(), "size": q.stat().st_size, "sha256": sha(q),
                    "url": "", "reused": False, "mode": mode, "market_date": day.isoformat()})
    put(OUT / "manifest" / f"{begin:%Y%m%d_%H%M%S}_{mode}.json",
        {"schema": "extractor-manifest/1", "app": "extractor-droid-no1", "mode": mode, "label": "見本", "job_id": "trial",
         "state": "done", "note": "", "started_at": begin.isoformat(), "finished_at": end.isoformat(), "out_dir": str(OUT),
         "warnings": [], "files": rec, "coverage": {"JPX株価": {"target": 3212, "got": 3212, "none": 0, "failed": 0, "left": 0}}})
    return len(rec)


def setup():
    put(EX / "cli.py", "import sys, pathlib\npathlib.Path(r'%s').write_text(' '.join(sys.argv), encoding='utf-8')\nsys.exit('試験なので取得しない')\n" % CALLED)
    for n in ("抽出ロイド君out", "仲良し君in", "仲良し君out", "erumein", "erumeout"):
        (TNE / n).mkdir(parents=True, exist_ok=True)
    put(NK / "config/collect.local.toml", f"extractor_out = '{OUT}'\n")
    put(NK / "config/control.local.toml", f"[links]\nerume_dir = '{ER}'\n[tne]\nenabled = true\nroot = '{TNE}'\n"
        "[trio]\nerume_port = 5188\nextractor_port = 5189\n")
    put(NK / "config/autopilot.local.toml", f"[deliver]\nmode = 'forbid'\n[koyashi]\ndir = '{B / '肥やしは使わない'}'\nstart = false\n"
        "[ticket]\nenabled = false\n[apps]\nstart = false\n[preflight]\nmin_free_gb = 5\n")
    c = json.loads((ER / "config/config.example.json").read_text(encoding="utf-8"))
    c["tne"]["root"] = str(TNE)
    for k in ("addUrl", "listUrl"):                    # 万一呼ばれても、エルメにはつながらない
        c["broadcastSelectors"][k] = "http://127.0.0.1:9/trial"
    if "notify" in c:
        c["notify"]["enabled"] = False
    put(ER / "config/config.json", c)


def fly(slot):
    from stoppred import autopilot as A
    w = A.load_config(NK)["slots"][slot]
    h, m = map(int, w["extract_from"].split(":"))
    begin = time.time() + a.min * 60
    off = datetime(T.year, T.month, T.day, h, m) - datetime.fromtimestamp(begin)
    clock = lambda: datetime.now() + off
    say(f"■ {A.SLOTS[slot]}: 本当の時計の {datetime.fromtimestamp(begin):%H:%M:%S} を、{T} {w['extract_from']} とみなして始める。配信は禁止")

    def run(cmd, *rest):
        r = A.run_child(cmd, *rest)
        for b in (NK / "out", TNE / "仲良し君out", TNE / "erumeout", ER / "output"):    # 出来たものの時刻も試験の時計に合わせる
            for q in b.rglob("*") if slot == "close" else ():
                if q.is_file() and time.time() - q.stat().st_mtime < 7200 and q.stat().st_mtime < time.time() + 60:
                    stamp(q, datetime.fromtimestamp(q.stat().st_mtime) + off)
        return r

    t0, last, early = time.time(), "", False
    while time.time() - t0 < (a.min + a.limit) * 60:
        with open(LOG, "a", encoding="utf-8") as f, contextlib.redirect_stdout(f):
            res = A.tick(NK, clock=clock, runner=run)
        if f"{T} {slot}" in res and time.time() < begin:
            early = True
        st = A._json(A.state_path(NK, T, slot)) or {}
        now = " / ".join(f"{k}:{v['state']}" for k, v in st.get("steps", {}).items())
        if now != last:
            say("   ", now); last = now
        if res.get(f"{T} {slot}") in ("done", "failed", "held", "error"):
            break
        steps = st.get("steps", {})
        if steps and all(s["state"] in ("done", "off", "spooled", "held", "failed") for s in steps.values()):
            break
        time.sleep(10)
    say(f"    決めた時刻より前に始まった: {'はい ✗' if early else 'いいえ'}・かかった時間 {time.time() - begin:.0f}秒")
    for k, v in st.get("steps", {}).items():
        say(f"    {k}: {v['state']} {str(v.get('why', ''))[:220]}")
    for p in sorted((TNE / "連携" / T.isoformat()).glob("*/mismatch.json")):
        if ("morning" in p.parent.name) == (slot == "morning"):
            for x in json.loads(p.read_text(encoding="utf-8"))["items"]:
                say(f"      点検 {x['no']} {x['check']}: {x['result']} {x['detail'][:120]}")
    return st


setup()
import stoppred
say("なかよし君の版:", stoppred.__version__, "・Python", sys.version.split()[0], "・", sys.platform)
if a.slot in ("both", "morning"):
    shutil.rmtree(OUT, ignore_errors=True)
    say("見本データ（寄り前）", seed(D, "batch_stop_pre", datetime(2026, 12, 28, 20, 0), datetime(2026, 12, 28, 20, 40), 16), "ファイル")
    fly("morning")
pj = NK / "out" / T.isoformat() / "stop_next_day" / "predict.json"
h0 = sha(pj) if pj.is_file() else ""
if a.slot in ("both", "close") and h0:
    say("見本データ（大引け後）", seed(T, "batch_stop", datetime(2026, 12, 29, 17, 5), datetime(2026, 12, 29, 17, 35), 17, with_result_quote=True), "ファイル")
    fly("close")
    say("    答え合わせのあとも predict.json は同じ:", sha(pj) == h0)
say("抽出ロイド君の取得が呼ばれた:", "はい ✗" if CALLED.exists() else "いいえ")
reg = ER / "output" / "registered.json"
say("erume の配信登録:", "あり ✗" if reg.is_file() and json.loads(reg.read_text(encoding="utf-8")) else "なし")
