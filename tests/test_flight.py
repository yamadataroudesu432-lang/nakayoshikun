"""統合自動運転の守り: 始める前の点検・一時保存・7つの証拠・配信モード・締切・整合性15項目・報告・知らせ・計画・画面・再供給の比較。"""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from stoppred import autopilot as A
from stoppred import flightcheck, flightreport, link, spool
from stoppred.core.calendar import Calendar
from tests.test_autopilot import D, T, World, _args, predict_file, put, w  # noqa: F401  w は fixture
from tests.test_link import RUN, folder, real_file

SPACE = "[preflight]\nmin_free_gb = {}\n"


def config(w, text: str) -> None:
    put(w.root / "config" / "autopilot.local.toml", text)


def tree(base) -> dict:
    return {str(p.relative_to(base)): (p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(base.rglob("*"))}


# ---- 始める前の点検 ----
@pytest.mark.parametrize("bad, code, word", [
    ("space", "E701", "空き"), ("tz", "E702", "日本時間"), ("clock", "E702", "戻っている"), ("version", "E101", "想定と違う"), ("holiday", "E302", "休み")])
def test_does_not_start_when_something_is_off(w, monkeypatch, bad, code, word):
    if bad == "space":
        config(w, SPACE.format(10 ** 9))
    elif bad == "tz":
        monkeypatch.setattr(flightcheck, "tz_hours", lambda: 0)
    elif bad == "clock":
        put(w.root / "out" / "autopilot" / "2026-12-08" / "close.json", {"updated_at": "2026-12-08T12:00:00"})
    elif bad == "version":
        config(w, SPACE.format(0) + "[preflight.versions]\nkoyashi = \"0.9.33\"\n")
    else:
        put(w.er / "scripts" / "business_day.py", "")
        run = w.run
        w.run = lambda cmd, *a: (3, "創立記念日") if "scripts/business_day.py" in cmd else run(cmd, *a)
    assert w.go() == "blocked" and "extract" not in w.calls
    s = w.st()["steps"]["check"]
    assert s["code"] == code and word in s["why"]


# ---- 配信へ進むための7つの証拠 ----
def lose(w, name: str, monkeypatch) -> None:
    """証拠を1つだけ欠けさせる。"""
    from stoppred import erume_deliver
    pred = predict_file(w)
    if name == "対象日":
        man = w.er / "output" / "manifest.json"
        put(man, [{**json.loads(man.read_text(encoding="utf-8"))[0], "date": "2026-12-07"}])
    elif name == "鮮度":
        body = {**json.loads(pred.read_text(encoding="utf-8")), "trade_date": "2026-12-04"}
        put(pred, body)
        st = w.st()
        st["seal"]["artifact"] = hashlib.sha256(pred.read_bytes()).hexdigest()
        put(A.state_path(w.root, T, "morning"), st)
    elif name == "ハッシュ":
        put(w.er / "output" / "images" / "a.png", "ほかの画像")
    elif name == "承認":
        monkeypatch.setattr(erume_deliver, "erume_screen_up", lambda root: False)
    elif name == "重複":
        w.unresolved = [{"state": "REGISTERING"}]
    elif name == "時刻":
        w.now = datetime(2026, 12, 8, 8, 56)
    else:
        monkeypatch.setattr(link, "sync", lambda *a, **k: None)
        (folder(w) / "10_predict.json").unlink()


@pytest.mark.parametrize("name", list(A.Flight.LACK))
def test_any_missing_evidence_stops_delivery(w, monkeypatch, name):
    w.mode("approve")
    w.go(dry_run=True)
    run = link.run_id_of(T, "morning", 2)              # 配信ありに変えると新しい運転になる
    if name == "記録":
        shutil.copytree(folder(w), folder(w, run))
        for p in folder(w, run).glob("*.json"):
            p.write_text(p.read_text(encoding="utf-8").replace(RUN, run), encoding="utf-8")
        (folder(w) / "10_predict.json").rename(folder(w) / "x")
        monkeypatch.setattr(link, "sync", lambda *a, **k: None)
        (folder(w, run) / "10_predict.json").unlink()
    else:
        lose(w, name, monkeypatch)
    assert w.go() == "blocked" and "erume" not in w.calls
    st = w.st()
    lack = [x["name"] for x in st["evidences"] if not x["ok"]]
    assert lack == [name] and st["steps"]["deliver"]["code"] == A.Flight.LACK[name]
    assert w.step("deliver") == "held" and w.step("predict") == "done"                  # 予想の成果物は残す


def test_all_evidence_lets_delivery_go(w):
    w.mode("approve")
    assert w.go() == "done" and w.calls.count("erume") == 1
    assert [x["ok"] for x in w.st()["evidences"]] == [True] * 7
    a = w.erume_args
    assert a[a.index("--caller") + 1] == "controller" and a[a.index("--deadline") + 1] == "08:55"
    assert a[a.index("--delivery-mode") + 1] == "approve" and a[a.index("--image-sha256") + 1] == hashlib.sha256(b"img").hexdigest()


def test_old_erume_cannot_deliver(w):
    w.mode("approve")
    (w.er / "scripts" / "register_status.mjs").unlink()
    assert w.go() == "blocked" and "erume" not in w.calls and "erume が古く" in w.st()["steps"]["deliver"]["why"]


# ---- 配信モード ----
def test_delivery_modes(w):
    assert A.load_config(w.root)["deliver"]["mode"] == "forbid"
    for m in ("nothing", "FORBID"):
        w.mode(m)
        with pytest.raises(ValueError, match="mode"):
            A.load_config(w.root)
    w.mode("auto")
    with pytest.raises(ValueError, match="承認の記録"):
        A.load_config(w.root)
    w.mode("auto", "[deliver.auto_approval]\nby = \"開発者\"\nat = \"2027-01-10\"\nnote = \"\"\n")
    with pytest.raises(ValueError, match="承認の記録"):
        A.load_config(w.root)


def test_auto_needs_erume_to_allow_it_too(w):
    w.mode("auto", "[deliver.auto_approval]\nby = \"開発者\"\nat = \"2027-01-10\"\nnote = \"7段階のテストの後\"\n")
    ask = w.ask
    said = {"released": False, "items": [{"id": "x"}]}
    w.ask = lambda cmd: (0, json.dumps(said)) if "pre_approval" in cmd[1] else ask(cmd)
    assert w.go() == "blocked" and "erume" not in w.calls and "許されていない" in w.st()["steps"]["deliver"]["why"]
    said["released"] = True
    A.edit(w.root, "morning", T, lambda st: A.reset(st, None))
    assert w.go() == "done" and w.erume_args[w.erume_args.index("--delivery-mode") + 1] == "auto"


@pytest.mark.parametrize("mode, cli", [("dryrun", "check"), ("draft", "draft")])
def test_partial_modes_do_not_register(w, mode, cli):
    w.mode(mode)
    w.deliver = "nothing"
    assert w.go() == "done" and w.st()["delivery_status"] == "PLANNED" and w.erume_args[w.erume_args.index("--mode") + 1] == cli


def test_busy_erume_is_waited_for(w):
    w.mode("approve")
    w.deliver, w.pressed = "code=8", False
    assert w.go() == "waiting" and w.st()["steps"]["deliver"]["attempts"] == 0
    w.deliver = "register"
    assert w.go() == "done"


# ---- 目標の時刻と最終締切 ----
def test_target_only_warns_and_deadline_stops(w):
    w.mode("approve")
    w.manifest(at=datetime(2026, 12, 8, 5, 30))
    w.now = datetime(2026, 12, 8, 7, 30)
    assert w.go() == "done" and w.calls.count("erume") == 1
    late = [x for x in flightreport.notices(w.root) if x["key"].endswith("/late")]
    assert len(late) == 1 and late[0]["level"] == "warn" and "07:00" in late[0]["text"]


# ---- 登録と送信を分ける ----
def test_registered_is_not_finished_until_sent(w):
    w.mode("approve")
    w.send_at = "2026-12-07T22:00:00.000Z"             # 日本時間 12/8 07:00
    assert w.go() == "done" and w.st()["delivery_status"] == "REGISTERED" and "check_sent" not in w.asked
    assert json.loads((folder(w) / "16_deliver.json").read_text(encoding="utf-8"))["processing_status"] == "VALIDATING"
    w.now = datetime(2026, 12, 8, 7, 5)
    assert w.go() == "done" and "check_sent" in w.asked and w.st()["delivery_status"] == "REGISTERED"
    w.sent = (0, {"confirmed": True, "results": [{"seen": "sent"}]})
    w.now = datetime(2026, 12, 8, 7, 20)
    n = len(w.calls)
    assert w.go() == "done" and w.st()["delivery_status"] == "SENT_CONFIRMED" and w.calls[n:] == ["store:erume"]
    assert json.loads((folder(w) / "16_deliver.json").read_text(encoding="utf-8"))["processing_status"] == "SUCCESS"


@pytest.mark.parametrize("answer", ["sent", "unsent"])
def test_unconfirmed_sending_needs_a_person(w, answer):
    w.mode("approve")
    w.send_at = "2026-12-07T22:00:00.000Z"
    w.go()
    w.now = datetime(2026, 12, 8, 8, 1)
    assert w.go() == "blocked" and w.st()["delivery_status"] == "RESULT_UNKNOWN" and w.step("deliver") == "confirm"
    A.edit(w.root, "morning", T, A._resolve(answer))
    assert w.go() == ("done" if answer == "sent" else "blocked") and w.calls.count("erume") == 1       # どちらでも自動では送り直さない


def test_sending_is_followed_the_next_day(w):
    w.mode("approve")
    w.send_at = "2026-12-07T22:00:00.000Z"
    w.go()
    assert ("morning", T) in A.due(w.root, datetime(2026, 12, 9, 5, 0))


# ---- 一時保存 ----
def told(w, keep=lambda sha: True):
    """肥しが結果を JSON で返す版。入れられたファイルの中身を持つ。"""
    put(w.ko / "app" / "io" / "import_result.py", "")
    run, got = w.run, {}

    def ko(cmd, *a):
        code, out = run(cmd, *a)
        if "import-source" not in cmd or code:
            return code, out
        base = w.ex if cmd[4] == "extractor_files" and cmd[5] == str(w.ex) else None
        rows = []
        for root in ([base] if base else [p for p in map(Path, cmd[5:cmd.index("--since")])]):
            for p in sorted(x for d in ("output", "out") for x in (root / d).rglob("*") if x.is_file() and "autopilot" not in x.relative_to(root).parts):
                sha = hashlib.sha256(p.read_bytes()).hexdigest()
                got.setdefault(p.name, []).append(p.read_bytes())
                rows.append({"path": p.name, "sha256": sha, "match": keep(sha)})
        return 0, "いつもの表示\n" + json.dumps({"schema": spool.RESULT, "state": "SUCCESS", "dry_run": False,
                                             "counts": {"new": len(rows), "updated": 0, "unchanged": 0, "failed": 0}, "originals": rows}) + "\n"
    w.run = ko
    return got


def items(w, slot="morning"):
    return json.loads((w.root / "out" / "autopilot" / "spool" / T.isoformat() / f"{slot}.json").read_text(encoding="utf-8"))["items"]


def test_copies_are_real_and_tidied_only_after_a_match(w):
    real_file(w)
    told(w)
    assert w.go() == "done" and {x["state"] for x in items(w)} == {spool.TIDIED}
    assert not [p for p in (w.root / "out" / "autopilot" / "spool").rglob("*.csv")]
    assert w.st()["stored"]["store_raw"]["missed"] == 0


def test_unmatched_copy_is_kept(w):
    real_file(w)
    told(w, keep=lambda sha: False)
    assert w.go() == "done" and {x["state"] for x in items(w)} == {spool.TAKEN}
    for x in items(w):
        p = w.root / "out" / "autopilot" / "spool" / x["copy"]
        assert hashlib.sha256(p.read_bytes()).hexdigest() == x["sha256"] and p.stat().st_nlink == 1
    assert w.st()["stored"]["store_raw"]["matched"] == 0


def test_reason_from_koyashi_is_readable(w):
    """肥しが JSON で返した失敗は、番号と文だけを理由にする。"""
    told(w)
    run = w.run

    def down(cmd, *a):
        if "import-source" in cmd:
            return 1, json.dumps({"schema": spool.RESULT, "state": "FAILED", "error_code": "UNAVAILABLE", "error_message": "接続できません"})
        return run(cmd, *a)
    w.run = down
    assert w.go() == "done" and w.st()["steps"]["store_raw"]["why"] == "extractor_files: UNAVAILABLE 接続できません"


def test_unmatched_log_is_not_a_mismatch(w):
    """伏せ字にして残すログが一致しないだけなら「不明」。予想そのものが一致しなければ NG。"""
    f = A.Flight(w.root, "morning", T, clock=lambda: w.now, runner=w.run)
    f.step("store_predict")["state"] = "done"

    def check(names):
        f.st["stored"] = {"store_predict": {"matched": 3, "missed": len(names), "missed_files": [f"out/x/{n}" for n in names]}}
        return next(x["result"] for x in flightcheck.crosscheck(f) if x["no"] == 7)
    assert [check([]), check(["run.log"]), check(["run.log", "predict.json"])] == [flightcheck.OK, flightcheck.UNKNOWN, flightcheck.NG]


def test_every_version_reaches_koyashi_after_it_comes_back(w):
    """肥しが止まっている間に元が上書きされ、消されても、復旧後に全部の版が入る。"""
    real_file(w)
    src = w.ex / "output" / "raw" / "2026-12-08" / "a.csv"
    first = src.read_bytes()
    w.fail["store:extractor_files"] = [1, 1]
    assert w.go() == "done" and w.step("store_raw") == "spooled"
    put(src, "コード,終値\n7203,9999\n")
    w.now += timedelta(minutes=11)
    w.go()                                             # まだ止まっている。2つ目の版も写す
    second = src.read_bytes()
    src.unlink()
    got = told(w)
    w.now += timedelta(minutes=11)
    w.go()
    assert w.step("store_raw") == "done" and got["a.csv"] == [first, second]


def test_low_space_stops_new_extraction_and_keeps_copies(w):
    w.go()
    n = len(list((w.root / "out" / "autopilot" / "spool").rglob("*")))
    A.edit(w.root, "morning", T, lambda st: A.reset(st, "extract"))
    for p in (w.ex / "output" / "manifest").glob("*.json"):
        p.unlink()
    config(w, SPACE.format(10 ** 9))
    assert w.go() == "blocked" and w.calls.count("extract") == 1 and w.st()["steps"]["extract"]["code"] == "E701"
    assert len(list((w.root / "out" / "autopilot" / "spool").rglob("*"))) == n


def test_copy_failure_is_told_but_does_not_stop(w, monkeypatch):
    monkeypatch.setattr(spool, "_copy", lambda *a: (_ for _ in ()).throw(OSError(28, "空きが無い")))
    assert w.go() == "done" and any("一時保存" in x["text"] for x in flightreport.notices(w.root))


# ---- 完了の印と、確かめたあとの変化 ----
@pytest.mark.parametrize("bad", ["old", "half"])
def test_marker_must_belong_to_this_run(w, bad):
    import os
    run = w.run

    def fake(cmd, *a):
        r = run(cmd, *a)
        if w.calls[-1] == "predict:stop_next_day":
            d = predict_file(w).parent
            if bad == "old":
                os.utime(d / "_DONE", (1, 1))
            else:
                put(d / "predict.json.tmp", "")
        return r
    w.run = fake
    assert w.go() == "waiting" and w.step("predict") == "retry" and "import_images" not in w.calls


def test_changed_input_is_collected_again(w):
    raw = w.root / "data" / "raw" / T.isoformat() / "x"
    run = w.run

    def fake(cmd, *a):
        r = run(cmd, *a)
        if w.calls[-1] == "collect":
            put(raw, "集めた")
        if w.calls[-1] == "store:extractor_files" and w.calls.count("collect") == 1:
            put(raw, "変わった")
        return r
    w.run = fake
    assert w.go() == "waiting" and "predict:stop_next_day" not in w.calls
    w.now += timedelta(minutes=6)
    assert w.go() == "done" and w.calls.count("collect") == 2


# ---- 整合性15項目・報告・知らせ ----
def checks(w, run=RUN) -> dict:
    d = json.loads((folder(w, run) / "mismatch.json").read_text(encoding="utf-8"))
    assert [x["no"] for x in d["items"]] == list(range(1, 16))
    return {x["no"]: x["result"] for x in d["items"]} | {"conclusion": d["conclusion"]}


def test_report_shows_what_is_not_known(w):
    real_file(w)
    told(w)
    assert w.go() == "done"
    c = checks(w)
    assert c["conclusion"] == "相違なし" and c[1] == c[2] == c[3] == c[8] == c[9] == c[11] == c[15] == "OK" and c[4] == "不明" and c[12] == "対象外"
    text = (folder(w) / "report.md").read_text(encoding="utf-8")
    assert "確かめられない" in text and "不明" in text and "結果: **完了**" in text and str(w.root.parent) not in text


def test_differences_are_found_and_nothing_is_fixed(w):
    real_file(w)
    told(w)
    w.go()
    pred = predict_file(w)
    put(pred, {**json.loads(pred.read_text(encoding="utf-8")), "stop_high": [{"code": "7203"}, {"code": "7203"}], "trade_date": "2026-12-04"})
    put(w.er / "output" / "plan.json", [{"kind": "morning", "date": T.isoformat(), "imageSha256": "0" * 64}])
    before = {k: tree(p) for k, p in (("er", w.er), ("ex", w.ex), ("ko", w.ko), ("pred", pred.parent))}
    f = A.Flight(w.root, "morning", T, clock=lambda: w.now, runner=w.run)
    got = {x["no"]: x["result"] for x in flightcheck.crosscheck(f)}
    assert {n for n, r in got.items() if r == "NG"} == {2, 6, 8, 11}
    f.st["reported"] = None
    flightreport.finish(f, "done")
    assert "条件付き" in (folder(w) / "report.md").read_text(encoding="utf-8") and checks(w)["conclusion"] == "条件付き"
    assert before == {k: tree(p) for k, p in (("er", w.er), ("ex", w.ex), ("ko", w.ko), ("pred", pred.parent))}


def test_notices_are_told_once_without_secrets(w):
    w.fail["extract"] = [1, 1, 1]
    run = w.run
    w.run = lambda cmd, *a: (lambda r: (r[0], "✗ user@example.com 090-1234-5678 C:\\Users\\taro\\x\\a.csv token=ABC"))(run(cmd, *a)) \
        if w.name(cmd) == "extract" else run(cmd, *a)
    for _ in range(5):
        w.go()
        w.now += timedelta(minutes=6)
    got = flightreport.notices(w.root)
    assert [x["level"] for x in got] == ["warn", "critical"] and len({x["key"] for x in got}) == 2
    text = "".join(x["text"] for x in got)
    assert "失敗" in text and not [x for x in ("example.com", "1234", "taro", "ABC") if x in text]


def test_notice_level(w):
    config(w, SPACE.format(0) + "[notify]\nlevel = \"critical\"\n")
    assert w.go() == "done" and flightreport.notices(w.root) == []


# ---- 運転モード・計画・画面 ----
@pytest.mark.parametrize("mode, slot, calls", [
    ("extract", "morning", ["ops", "extract", "collect", "readiness", "store:extractor_files"]),
    ("store", "morning", ["ops", "store:extractor_files", "store:nakayoshikun", "store:erume"]),
    ("maintenance", "morning", ["ops"])])
def test_modes_run_only_their_steps(w, mode, slot, calls):
    w.mode("approve")
    assert w.go(slot, mode=mode) == "done" and w.calls == calls
    assert set(A.MODES) == {"full", "semi", "dryrun", "extract", "predict", "judge", "prepare", "deliver", "store", "reimport", "maintenance"}


def test_modes_can_be_run_one_after_another(w):
    w.mode("approve")
    w.go(mode="extract")
    n = len(w.calls)
    assert w.go(mode="predict") == "done"
    assert w.calls[n:] == ["predict:stop_next_day", "predict:hold_1week", "predict:long_term", "types run", "store:nakayoshikun"]
    n = len(w.calls)
    assert w.go(mode="prepare") == "done" and w.calls[n:] == ["import_images", "plan_delivery"]
    n = len(w.calls)
    assert w.go(mode="deliver") == "done" and w.calls[n:] == ["erume", "store:erume"]


def test_wrong_slot_for_a_mode(w):
    with pytest.raises(ValueError, match="--slot close"):
        w.go("morning", mode="judge")


def test_plan_writes_nothing(w, capsys):
    before = {p: tree(p) for p in (w.root, w.ex, w.er, w.ko)}
    assert A.cli(_args("plan", slot="morning", date=T.isoformat(), mode="full"), w.root) == 0
    text = capsys.readouterr().out
    assert "何も書かず" in text and "erume の配信: しない（配信禁止）" in text and "抽出ロイド君で取得: 流す" in text
    assert w.calls == [] and before == {p: tree(p) for p in before}


def test_dashboard_reads_only_and_says_unknown(w):
    def get(path, **head):
        return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{box['srv'].server_port}{path}", headers=head), timeout=10).read().decode()
    box, up = {}, threading.Event()
    th = threading.Thread(target=flightreport.serve, args=(w.root, 0), daemon=True,
                          kwargs={"now": lambda: w.now, "ready": lambda s: (box.update(srv=s), up.set())})
    th.start()
    assert up.wait(10)
    try:
        assert "まだ流していない" in get("/")
        w.manifest(at=datetime(2026, 12, 8, 5, 30), files=[])
        w.go()
        before = tree(w.root)
        text = get("/")
        assert "不明" in text and "寄り前" in text and str(w.root) not in text and tree(w.root) == before       # 相場日が分からない
        d = json.loads(get("/data.json"))["slots"]["morning"]
        assert d["picks"] == 2 and d["market_date"] is None and d["steps"]["predict"]["status"] == "SUCCESS"
        for path, head in (("/x", {}), ("/", {"Host": "evil.example"})):
            with pytest.raises(urllib.error.HTTPError):
                get(path, **head)
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{box['srv'].server_port}/", data=b"x", timeout=10)
    finally:
        box["srv"].shutdown()
        th.join(10)


# ---- 再供給の比較 ----
def test_resupply_needs_five_matching_days(w):
    cal = Calendar.load(w.root / "config" / "holidays.csv")
    text = {"肥し": "同じ"}

    def collect(day, *, purpose, root, raw_dir, koyashi, force):
        put(raw_dir / "a.csv", text["肥し"] if koyashi else "同じ")
        put(raw_dir / "collect.json", {"trade_date": "2026-12-07", "manifests": [{"file": "r1" + ("" if koyashi else ".json")}]})
        return SimpleNamespace(missing=[])
    days = [T]
    while len(days) < 7:
        days.insert(0, cal.prev_business_day(days[0]))
    for i, d in enumerate(days):
        text["肥し"] = "違う" if i == 1 else "同じ"
        assert flightcheck.compare(w.root, d, "predict", collect=collect)["ok"] is (i != 1)
        assert flightcheck.resupply_ready(w.root, "predict", d, cal)[0] is (i == 6)     # 2日目に違ったので数え直し
    assert flightcheck.resupply_ready(w.root, "judge", T, cal)[0] is False


def test_unproven_koyashi_mode_falls_back_to_files(w):
    p = w.root / "config" / "collect.local.toml"
    put(p, p.read_text(encoding="utf-8") + "[koyashi]\nmode = \"koyashi\"\n")
    seen = []
    run = w.run
    w.run = lambda cmd, *a: (seen.append(cmd) if "collect" in cmd else None, run(cmd, *a))[1]
    assert w.go() == "done" and seen[0][seen[0].index("--extractor-out") + 1] == str(w.ex / "output")
    assert any(x["key"].endswith("/resupply") for x in flightreport.notices(w.root))
    put(flightcheck.compare_path(w.root), {"days": {"predict": {date(2026, 12, d).isoformat(): {"ok": True} for d in (1, 2, 3, 4, 7)}}})
    A.edit(w.root, "morning", T, lambda st: A.reset(st, "collect"))
    assert w.go() == "done" and "--extractor-out" not in seen[1]


def test_docs_and_schema_agree():
    assert set(link.schema()["properties"]) >= {"attempt_id", "files", "supersedes", "marker", "rule_version", "inputs", "timing", "delivery_status"}
    assert D < T
