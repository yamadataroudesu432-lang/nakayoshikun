"""受け渡しの記録 tool-link/1（stoppred/link.py）。28項目・状態14種と移り方・版・再開の目印・運転の札。"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from stoppred import autopilot as A
from stoppred import link as L
from tests.test_autopilot import D, ROOT, T, World, put, w  # noqa: F401  w は fixture

RUN = "20261208-morning-01"


def folder(w, run=RUN):
    return w.root / "out" / "autopilot" / "link" / T.isoformat() / run


def read(w, name, run=RUN, suffix="") -> dict:
    d = json.loads((folder(w, run) / f"{L.ROUTE[name][0]}_{name}{suffix}.json").read_text(encoding="utf-8"))
    assert L.problems(d) == []
    return d


def run_json(w, run=RUN) -> dict:
    d = json.loads((folder(w, run) / "run.json").read_text(encoding="utf-8"))
    assert d["wrong_moves"] == []
    return d


def real_file(w, sha: str | None = None) -> None:
    """取得記録に載っているファイルを実際に置き、ハッシュ付きの取得記録にする。"""
    p = put(w.ex / "output" / "raw" / "2026-12-08" / "a.csv", "コード,終値\n7203,3000\n")
    w.manifest(at=datetime(2026, 12, 8, 5, 30), files=[
        {"path": "raw/2026-12-08/a.csv", "kind": "parsed", "rows": 1, "market_date": D.isoformat(),
         "sha256": sha or hashlib.sha256(p.read_bytes()).hexdigest()}])


def test_every_step_has_a_record(w, capsys):
    real_file(w)
    assert w.go() == "done"
    got = {n: read(w, n) for n in L.ROUTE}
    assert got["deliver"]["processing_status"] == "CANCELLED" and "設定で無効" in w.st()["steps"]["deliver"]["why"]
    assert {d["processing_status"] for n, d in got.items() if n != "deliver"} == {"SUCCESS"}
    assert set(L.schema()["required"]) <= set(got["predict"]) and len(L.schema()["required"]) == 28
    p = got["predict"]
    assert (p["run_id"], p["task_id"], p["attempt_id"], p["parent_task_id"]) == (RUN, f"{RUN}-10", f"{RUN}-10-1", f"{RUN}-08")
    assert p["evidence_id"] == f"{RUN}-10-1:{p['file_hash'][:12]}" and p["marker"]["path"].endswith("_DONE")
    assert (p["business_date"], p["prediction_date"], p["timing"], p["rule_version"]) == (D.isoformat(), T.isoformat(), "事前", "v4")
    assert (p["record_count"], p["symbol_count"], p["source_version"], p["source_commit"]) == (2, 2, "1.0.0", None)
    assert got["extract"]["evidence_id"] in p["inputs"] and p["acquisition_time"].endswith("+09:00")
    assert got["extract"]["quality_status"] == "OK" and got["extract"]["file_path"] == "output/raw/2026-12-08/a.csv"
    assert str(w.root.parent) not in json.dumps([got, run_json(w)], ensure_ascii=False)       # PC の絶対パスを書かない
    capsys.readouterr()
    A.cli(SimpleNamespace(action="status", date=T.isoformat(), slot=None, json=True), w.root)
    assert json.loads(capsys.readouterr().out)["link"]["morning"]["extract"] == "SUCCESS"


def test_off_writes_nothing(w):
    w.mode("off", "[link]\nenabled = false\n")
    assert w.go() == "done" and not folder(w).exists()


def test_same_calls_with_and_without_records(w):
    w.go()
    calls = list(w.calls)
    A.state_path(w.root, T, "morning").unlink()
    w.calls.clear()
    for p in (w.ex / "output" / "manifest").glob("*.json"):
        p.unlink()
    w.mode("off", "[link]\nenabled = false\n")
    assert w.go() == "done" and w.calls == calls


def test_mismatched_file_is_recorded(w):
    real_file(w, sha="0" * 64)
    assert w.go() == "done"
    d = read(w, "extract")
    assert (d["quality_status"], d["error_code"]) == ("NG", "E304")


def test_retry_keeps_task_and_raises_attempt(w):
    w.fail["extract"] = [1]
    w.go()
    d = read(w, "extract")
    assert (d["processing_status"], d["attempt_id"], d["retry_count"], d["error_code"]) == ("RETRYING", f"{RUN}-04-1", 0, "E102")
    w.now += timedelta(minutes=6)
    assert w.go() == "done"
    d = read(w, "extract")
    assert (d["task_id"], d["attempt_id"], d["retry_count"]) == (f"{RUN}-04", f"{RUN}-04-2", 1)
    moves = [(x["from"], x["to"]) for x in run_json(w)["history"] if x["step"] == "extract"]
    assert moves == [("PENDING", "QUEUED"), ("QUEUED", "RUNNING"), ("RUNNING", "RETRYING"), ("RETRYING", "QUEUED"), ("QUEUED", "RUNNING"),
                     ("RUNNING", "VALIDATING"), ("VALIDATING", "SUCCESS")]


def test_redo_is_a_new_run_with_a_new_revision(w):
    w.go()
    old = read(w, "predict")
    A.edit(w.root, "morning", T, lambda st: A.reset(st, "collect"))
    w.now += timedelta(minutes=30)
    assert w.go() == "done"
    new = read(w, "predict", run="20261208-morning-02")
    assert (new["revision"], new["supersedes"]) == (2, old["evidence_id"]) and new["file_hash"] != old["file_hash"]
    assert read(w, "predict") == old                                               # 前の運転の記録は変わらない
    assert run_json(w, "20261208-morning-02")["steps"]["extract"]["status"] == "SUCCESS"


@pytest.mark.parametrize("why", ["blocked", "stale", "code", "crash", "pause", "spool", "partial", "resolve"])
def test_only_listed_moves_happen(w, why):
    w.mode("register")
    run = w.run
    if why == "blocked":
        w.manifest(state="blocked", at=datetime(2026, 12, 8, 5, 30))
    elif why == "stale":
        w.market = "2026-12-04"
    elif why in ("code", "resolve"):
        w.deliver = "code=1"
    elif why == "crash":
        w.run = lambda cmd, *a: (_ for _ in ()).throw(KeyboardInterrupt()) if w.name(cmd) == "erume" else run(cmd, *a)
    elif why == "pause":
        w.fail["extract"] = [1]
    elif why == "spool":
        w.fail["store:extractor_files"] = [1]
    else:
        w.fail["predict:long_term"] = [1]
    for i in range(5):
        try:
            w.go()
        except KeyboardInterrupt:
            w.run = run
        if why == "pause" and i in (0, 1):
            put(A.flag(w.root, "PAUSE"), "x") if i == 0 else A.flag(w.root, "PAUSE").unlink()
        if why == "resolve" and i == 1:
            A.edit(w.root, "morning", T, A._resolve("sent"))
        w.now += timedelta(minutes=6)
    got = {n: s["status"] for n, s in run_json(w)["steps"].items()}
    want = {"blocked": ("extract", "BLOCKED"), "stale": ("collect", "FAILED"), "code": ("deliver", "UNKNOWN"), "crash": ("deliver", "UNKNOWN"),
            "pause": ("extract", "SUCCESS"), "spool": ("store_raw", "SUCCESS"), "partial": ("predict", "PARTIAL_SUCCESS"),
            "resolve": ("deliver", "SUCCESS")}[why]
    assert got[want[0]] == want[1]


def test_moves_table():
    assert L.route("PENDING", "SUCCESS") == ["QUEUED", "RUNNING", "VALIDATING", "SUCCESS"]
    assert L.route("SUCCESS", "RUNNING", by_person=True) is None and L.route("FAILED", "QUEUED") is None
    assert L.route("FAILED", "QUEUED", by_person=True) == ["QUEUED"] and L.route("UNKNOWN", "SUCCESS") is None
    assert L.route("RUNNING", "RETRYING") and L.route("RUNNING", "RETRYING", deliver=True) is None
    assert set(L.MOVES) == set(L.STATUSES) == set(L.schema()["properties"]["processing_status"]["enum"])
    assert set(L.STATUS.values()) <= set(L.STATUSES) and set(L.STATUS) == set(A.STATE_TEXT)


def test_old_state_file_is_still_read(w):
    """PR #104 のときの記録（番号や目印が無い）からも続けられる。"""
    w.go()
    st = w.st()
    old = {k: st[k] for k in ("schema", "slot", "date", "steps", "spool", "seal", "collected_at", "versions")}
    old["steps"]["store_delivery"] = {"state": "pending", "attempts": 0, "why": ""}
    put(A.state_path(w.root, T, "morning"), old)
    assert w.go() == "done" and read(w, "store_delivery")["processing_status"] == "SUCCESS"


@pytest.mark.parametrize("change, word", [
    ({"processing_status": "DONE"}, "processing_status"), ({"file_hash": "xyz"}, "file_hash"), ({"generated_at": "2026-12-08T06:00:00"}, "generated_at"),
    ({"prediction_date": "12/8"}, "prediction_date"), ({"error_code": "E99"}, "error_code"), ({"retry_count": -1}, "retry_count"),
    ({"customer_name": "x"}, "customer_name"), ({"電話番号": "x"}, "電話番号"), ({"run_id": None}, "run_id"), ({"file_size": True}, "file_size"),
    ({"processing_status": "FAILED", "error_code": None}, "error_code"), ({"file_name": None}, "file_name")])
def test_schema_refuses_bad_records(w, change, word):
    w.go()
    d = read(w, "predict")
    assert L.problems({**d, "new_field": 1}) == []                                 # 知らない欄は無視する
    assert any(word in x for x in L.problems({**d, **change}))
    assert L.problems({k: v for k, v in d.items() if k != "task_id"})


def test_unwritable_record_keeps_results_but_never_delivers(w, capsys):
    w.mode("register")
    put(w.root / "out" / "autopilot" / "link", "フォルダを作れなくする")
    assert w.go() == "blocked" and "erume" not in w.calls and "書けなかった" in capsys.readouterr().out
    assert w.step("predict") == "done" and w.step("prepare") == "done"
    assert "記録" in w.st()["steps"]["deliver"]["why"] and w.st()["steps"]["deliver"]["code"] == "E303"


def test_broken_run_json_stops_before_anything(w):
    put(folder(w) / "run.json", "{壊れ")
    with pytest.raises(ValueError, match="読めない"):
        w.go()
    assert w.calls == [] and (folder(w) / "run.json").read_text(encoding="utf-8") == "{壊れ"


def test_secrets_are_masked(w):
    run = w.run
    w.run = lambda cmd, *a: (1, "✗ token=ABC123 で失敗") if w.name(cmd) == "extract" else run(cmd, *a)
    w.go()
    assert "ABC123" not in "".join(p.read_text(encoding="utf-8") for p in folder(w).glob("*.json"))


# ---- 運転の札 ----
@pytest.fixture
def tne(w, tmp_path, monkeypatch):
    (tmp_path / "T_N_E").mkdir()
    monkeypatch.setenv("NAKAYOSHI_TNE", "1")
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(tmp_path / "T_N_E"))
    return tmp_path / "T_N_E" / "連携"


def test_records_go_to_tne(w, tne):
    assert w.go() == "done"
    assert (tne / T.isoformat() / RUN / "10_predict.json").is_file() and not (w.root / "out" / "autopilot" / "link").exists()


def test_ticket(w, tne):
    p = tne / "運転の札.json"
    A.ticket(w.root, w.now)
    assert not p.exists()                                                          # 既定はオフ
    w.mode("off", "[ticket]\nenabled = true\n")
    A.ticket(w.root, datetime(2026, 12, 8, 5, 0))
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d == {"schema_version": "tool-link/1", "data_type": "run.ticket", "run_id": RUN, "target_date": T.isoformat(), "session": "morning",
                 "started_at": "2026-12-08T05:00:00+09:00", "expires_at": "2026-12-08T08:55:00+09:00"}
    A.ticket(w.root, datetime(2026, 12, 8, 6, 0))
    assert json.loads(p.read_text(encoding="utf-8")) == d                          # 同じ時間帯では書き直さない
    A.ticket(w.root, datetime(2026, 12, 8, 9, 0))
    d = json.loads(p.read_text(encoding="utf-8"))
    assert (d["session"], d["expires_at"], d["run_id"]) == ("night", "2026-12-08T23:30:00+09:00", "20261208-night-01")
    w.mode("off")
    A.ticket(w.root, datetime(2026, 12, 8, 9, 1))
    assert not p.exists()                                                          # オフにすると元に戻る
    w.mode("off", "[ticket]\nenabled = true\n")
    A.ticket(w.root, datetime(2026, 12, 12, 6, 0))
    assert not p.exists()                                                          # 休場日は置かない


def test_run_id():
    assert L.run_id_of(date(2026, 12, 28), "morning") == "20261228-morning-01" and ROOT.is_dir()
