"""4ツールの共通の受け渡し情報（stoppred/link.py、link/1.0）。既定では書かない・状態の対応・版・運転を止めないこと。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from stoppred import autopilot as A
from stoppred import link as L
from tests.test_autopilot import D, ROOT, T, World, put, w  # noqa: F401  w は fixture

ON = "[link]\nenabled = true\n"
SCHEMA = json.loads((ROOT / "schemas" / "link.schema.json").read_text(encoding="utf-8"))
TYPES = {"string": str, "integer": int, "null": type(None), "array": list}


def check(value, rule, where="link") -> None:
    """schemas/link.schema.json で使っている決まりだけを確かめる（jsonschema は入れない）。"""
    if "const" in rule:
        assert value == rule["const"], where
    if "enum" in rule:
        assert value in rule["enum"], (where, value)
    if "type" in rule and rule["type"] != "object":
        kinds = rule["type"] if isinstance(rule["type"], list) else [rule["type"]]
        assert type(value) in [TYPES[k] for k in kinds], (where, value)
    if value is not None and "pattern" in rule:
        assert re.fullmatch(rule["pattern"], value), (where, value)
    if value is not None and "minimum" in rule:
        assert value >= rule["minimum"], where
    if value is not None and rule.get("format") == "date-time":
        assert datetime.fromisoformat(value).tzinfo, (where, value)
    if "properties" in rule:
        assert set(value) == set(rule["required"]) == set(rule["properties"]), where      # 足りない・余分のどちらも無い
        for k, v in rule["properties"].items():
            check(value[k], v, f"{where}.{k}")
    for x in value if "items" in rule else ():
        check(x, rule["items"], f"{where}[]")


def folder(w, slot="morning"):
    return A.state_path(w.root, T, slot).with_suffix("")


def read(w, name, slot="morning", suffix="") -> dict:
    d = json.loads((folder(w, slot) / f"{name}{suffix}.link.json").read_text(encoding="utf-8"))
    check(d, SCHEMA)
    return d


def real_file(w, sha: str | None = None) -> None:
    """取得記録に載っているファイルを実際に置き、ハッシュ付きの取得記録にする。"""
    p = put(w.ex / "output" / "a.csv", "コード,終値\n7203,3000\n")
    w.manifest(at=datetime(2026, 12, 8, 5, 30), files=[
        {"path": "a.csv", "kind": "parsed", "rows": 1, "market_date": D.isoformat(),
         "sha256": sha or hashlib.sha256(p.read_bytes()).hexdigest()}])


def test_off_by_default_writes_nothing(w, capsys):
    assert A.load_config(ROOT)["link"]["enabled"] is False
    assert w.go() == "done" and not folder(w).exists() and "run_id" not in w.st()
    A.cli(SimpleNamespace(action="status", date=T.isoformat(), slot=None, json=True), w.root)
    assert '"link"' not in capsys.readouterr().out


def test_on_changes_no_call_and_covers_every_step(w, capsys):
    w.go()
    calls = list(w.calls)
    A.state_path(w.root, T, "morning").unlink()
    w.calls.clear()
    for p in (w.ex / "output" / "manifest").glob("*.json"):
        p.unlink()
    w.mode("off", ON)
    assert w.go() == "done" and w.calls == calls
    got = {n: read(w, n) for n in A.STEPS}
    assert list(L.ROUTE) == list(A.STEPS)
    assert got["deliver"]["processing_status"] == "CANCELLED"
    assert {d["processing_status"] for n, d in got.items() if n != "deliver"} == {"SUCCESS"}
    assert len({d["run_id"] for d in got.values()}) == 1
    assert got["check"]["parent_task_id"] is None and got["collect"]["parent_task_id"] == got["extract"]["task_id"]
    assert got["predict"]["business_date"] == D.isoformat() and got["predict"]["prediction_date"] == T.isoformat()
    assert str(w.root.parent) not in json.dumps(got, ensure_ascii=False)           # PC の絶対パスを書かない
    capsys.readouterr()
    A.cli(SimpleNamespace(action="status", date=T.isoformat(), slot=None, json=True), w.root)
    assert json.loads(capsys.readouterr().out)["link"]["morning"]["extract"] == "SUCCESS"


def test_files_carry_hash_and_mismatch_is_shown(w):
    w.mode("off", ON)
    real_file(w)
    w.go()
    d = read(w, "extract")
    assert d["quality_status"] == "OK" and d["files"][0]["row_count"] == 1 and d["files"][0]["file_path"] == "output/a.csv"
    assert d["evidence_id"].startswith("output/manifest/") and d["acquisition_time"].endswith("+09:00")
    A.state_path(w.root, T, "morning").unlink()
    real_file(w, sha="0" * 64)
    assert w.go() == "done"                                                        # 記録に残すだけで、進め方は変えない
    d = read(w, "extract")
    assert (d["quality_status"], d["error_code"]) == ("NG", "E06")


def test_new_prediction_keeps_the_old_record(w):
    w.mode("off", ON)
    w.go()
    old = read(w, "predict")
    A.edit(w.root, "morning", T, lambda st: A.reset(st, "collect"))
    w.now += timedelta(minutes=30)
    run = w.run

    def other(cmd, *a):
        r = run(cmd, *a)
        if w.calls[-1] == "predict:stop_next_day":
            p = w.root / "out" / T.isoformat() / "stop_next_day" / "predict.json"
            put(p, {**json.loads(p.read_text(encoding="utf-8")), "again": True})
        return r
    w.run = other
    assert w.go() == "done"
    new, kept = read(w, "predict"), read(w, "predict", suffix=".r1")
    assert (old["revision"], new["revision"]) == (1, 2)
    assert kept == old and new["files"][0]["file_hash"] != old["files"][0]["file_hash"]


def test_source_refusal_is_blocked(w):
    w.mode("off", ON)
    w.manifest(state="blocked", at=datetime(2026, 12, 8, 5, 30))
    assert w.go() == "blocked" and "extract" not in w.calls
    d = read(w, "extract")
    assert (d["processing_status"], d["error_code"]) == ("BLOCKED", "E12")


def test_retry_failed_and_stale(w):
    w.mode("off", ON)
    w.market = "2026-12-04"
    w.go()
    d = read(w, "collect")
    assert (d["processing_status"], d["quality_status"], d["error_code"]) == ("RETRYING", "NG", "E03") and not d["completed_at"]
    for _ in range(3):
        w.now += timedelta(minutes=6)
        w.go()
    d = read(w, "collect")
    assert d["processing_status"] == "FAILED" and d["retry_count"] == 2 and not (folder(w) / "predict.link.json").exists()


def test_unclear_delivery_is_unknown_until_a_person_decides(w):
    w.mode("register", ON)
    w.deliver = "code=1"
    w.go()
    w.now += timedelta(hours=1)
    assert w.go() == "blocked" and w.calls.count("erume") == 1
    d = read(w, "deliver")
    assert (d["processing_status"], d["error_code"], d["completed_at"]) == ("UNKNOWN", "E16", None)
    A.edit(w.root, "morning", T, A._resolve("sent"))
    assert w.go() == "done" and w.calls.count("erume") == 1
    d = read(w, "deliver")
    assert d["processing_status"] == "SUCCESS" and d["error_code"] is None


def test_approval_partial_and_spool(w):
    w.mode("register", ON)
    w.fail["predict:long_term"] = [1]
    w.fail["store:erume"] = [1]
    seen = []
    run = w.run

    def watch(cmd, *a):
        if w.name(cmd) in ("erume", "collect"):
            seen.append(read(w, {"erume": "deliver"}.get(w.name(cmd), "collect"))["processing_status"])
        return run(cmd, *a)
    w.run = watch
    w.go()
    assert seen == ["VALIDATING", "WAITING_APPROVAL"]
    assert read(w, "predict")["processing_status"] == "PARTIAL_SUCCESS"
    d = read(w, "store_delivery")
    assert (d["processing_status"], d["error_code"], d["completed_at"]) == ("PARTIAL_SUCCESS", "E17", None)


def test_pause_is_shown_and_cleared(w):
    w.mode("off", ON)
    w.fail["extract"] = [1]
    w.go()
    put(A.flag(w.root, "PAUSE"), "x")
    assert w.go() == "halted" and read(w, "extract")["processing_status"] == "PAUSED"
    A.flag(w.root, "PAUSE").unlink()
    w.now += timedelta(minutes=6)
    assert w.go() == "done" and read(w, "extract")["processing_status"] == "SUCCESS"


def test_write_failure_does_not_stop_the_run(w, capsys):
    w.mode("off", ON)
    put(folder(w), "フォルダを作れなくする")
    assert w.go() == "done" and "書けなかった" in capsys.readouterr().out


def test_secrets_are_masked(w):
    w.mode("off", ON)
    run = w.run
    w.run = lambda cmd, *a: (1, "✗ token=ABC123 で失敗") if w.name(cmd) == "extract" else run(cmd, *a)
    w.go()
    assert "ABC123" not in (folder(w) / "extract.link.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("state", list(A.STATE_TEXT))
def test_every_state_has_a_common_status(state):
    assert L.STATUS[state] in SCHEMA["properties"]["processing_status"]["enum"]
