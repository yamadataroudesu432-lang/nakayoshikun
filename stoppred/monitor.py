"""状況モニター（拡張機能の「現在の状況ビュワー」用）。out/monitor/ に今の状態と出来事を書く。

仕様は docs/トリガーとオプション機能.md の「状況モニター」。読む側はこのフォルダを見るだけでよく、仲良し君に問い合わせない。

  out/monitor/<出どころ>.json   出どころ（gui＝メイン画面 / watch＝自動読み込み / cli＝コマンド）ごとの今の状態。
                                書くのはその出どころの1プロセスだけ（二つのプロセスが同じファイルを書き合わない）。
                                書くときは .tmp に書いてから置き換えるので、読む側が書きかけを読むことはない。
  out/monitor/events.jsonl      出来事を1行1つの JSON で足していく（大きくなったら events.1.jsonl に回す）。

軽さ: 状態が変わったとき（始まった・段が進んだ・終わった・トリガーが動いた）だけ書く。時計で回して書くことはしない。
config/control.toml の [monitor] enabled = false なら何も書かない。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from stoppred import __version__

SCHEMA = "nakayoshi-monitor/1"
JST = timezone(timedelta(hours=9))


def _now() -> str:
    return datetime.now(JST).isoformat(timespec="seconds")


class Monitor:
    """出どころ1つ分。state は今の状態（running・last・triggers など）で、変えたら write() で書く。"""

    def __init__(self, root: str | Path, source: str, *, enabled: bool | None = None,
                 events_max_kb: int | None = None) -> None:
        self.root = Path(root)
        self.source = source
        if enabled is None or events_max_kb is None:
            try:
                from stoppred.control import load_control
                mc = load_control(self.root)["monitor"]
            except Exception:  # noqa: BLE001  設定が読めなくても本体は止めない
                mc = {"enabled": True, "events_max_kb": 1024}
            enabled = bool(mc.get("enabled", True)) if enabled is None else enabled
            events_max_kb = int(mc.get("events_max_kb", 1024)) if events_max_kb is None else events_max_kb
        self.enabled = bool(enabled)
        self.max_bytes = max(16, int(events_max_kb)) * 1024
        self.dir = self.root / "out" / "monitor"
        self.state: dict[str, Any] = {"schema": SCHEMA, "source": source, "version": __version__, "pid": os.getpid(),
                                      "started_at": _now(), "updated_at": _now(),
                                      "running": None, "last": None, "last_error": None}

    # ---------------------------------------------------------------- 書く
    def write(self) -> None:
        if not self.enabled:
            return
        self.state["updated_at"] = _now()
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            p = self.dir / f"{self.source}.json"
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
            os.replace(tmp, p)
        except OSError:
            pass

    def event(self, event: str, /, **data: Any) -> None:
        if not self.enabled:
            return
        rec = {"at": _now(), "source": self.source, **data, "event": event}
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            p = self.dir / "events.jsonl"
            try:
                if p.stat().st_size > self.max_bytes:
                    os.replace(p, self.dir / "events.1.jsonl")
            except OSError:
                pass
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass

    # ---------------------------------------------------------------- よく使う形
    def job_start(self, title: str, *, trigger: str, kind: str = "", date: str = "", strategy: str = "",
                  steps: list[str] | None = None) -> None:
        self.state["running"] = {"title": title, "kind": kind, "trigger": trigger, "date": date,
                                 "strategy": strategy, "started_at": _now(), "steps": list(steps or []),
                                 "step_index": 0, "step": (steps or [""])[0] if steps else ""}
        self.event("job_start", title=title, kind=kind, trigger=trigger, date=date, strategy=strategy,
                   steps=list(steps or []))
        self.write()

    def step(self, index: int, label: str) -> None:
        r = self.state.get("running")
        if r is not None:
            r["step_index"], r["step"] = index, label
        self.event("step", index=index, step=label)
        self.write()

    def step_done(self, label: str, code: int) -> None:
        self.event("step_done", step=label, exit_code=code)
        if code not in (0, 3, 4):
            self.state["last_error"] = {"at": _now(), "step": label, "exit_code": code,
                                        "title": (self.state.get("running") or {}).get("title", "")}
            self.write()

    def job_done(self, title: str, codes: list[tuple[str, int]], *, cancelled: bool = False) -> None:
        worst = max((c for _, c in codes), default=0)
        result = "stopped" if cancelled else ("ok" if worst == 0 else "warn" if worst in (3, 4) else "error")
        r = self.state.get("running") or {}
        self.state["last"] = {"title": title, "kind": r.get("kind", ""), "trigger": r.get("trigger", ""),
                              "date": r.get("date", ""), "strategy": r.get("strategy", ""),
                              "started_at": r.get("started_at"), "ended_at": _now(), "result": result,
                              "exit_codes": {k: v for k, v in codes}}
        self.state["running"] = None
        self.event("job_done", title=title, result=result, exit_codes={k: v for k, v in codes})
        self.write()

    def set(self, key: str, value: Any, *, write: bool = True) -> None:
        self.state[key] = value
        if write:
            self.write()


def read_all(root: str | Path) -> dict[str, Any]:
    """out/monitor/*.json をまとめて読む（拡張機能・テスト用）。"""
    d = Path(root) / "out" / "monitor"
    out: dict[str, Any] = {}
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            out[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return out


__all__ = ["Monitor", "SCHEMA", "read_all"]
