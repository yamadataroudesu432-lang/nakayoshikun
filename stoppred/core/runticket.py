"""統合運転の札（T_N_E/連携/運転の札.json）を読む。書くのは統合コントローラーだけ。

統合運転の日は、コントローラーが取得・予想・配信を順に頼む。このツールの予約（毎日の BAT・時刻トリガー・
ファイルが入った時の自動予想）まで動くと同じ予想を2回出すので、札が有効な間は見送る。

    {"schema_version": "tool-link/1", "data_type": "run.ticket",
     "run_id": "20261228-morning-01",
     "target_date": "2026-12-28",                   … 対象日（日本の日付）
     "session": "morning",                          … 時間帯（morning／night）
     "started_at": "2026-12-28T05:30:00+09:00",     … 始めた時刻
     "expires_at": "2026-12-28T08:55:00+09:00"}     … 期限（この時刻を過ぎたら効かない）

  札が無い・別の日・期限切れ … 今までどおり動く
  今日の札が期限内           … 見送る
  札が壊れていて読めない     … 見送って知らせる（二重に出すより、出さないほうを選ぶ）

画面のボタンと predict・judge のコマンドは札を見ない（人の操作とコントローラーの依頼は通す。重なりは core/runlock.py で防ぐ）。
設定 config/control.toml の [link] ticket = false で、札を見ない。
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from stoppred import tne
from stoppred.core.datefmt import JST

LINK_DIR, NAME = "連携", "運転の札.json"
OFF, ACTIVE, BROKEN = "", "active", "broken"
SESSIONS = {"morning": "朝", "night": "夜"}


def _when(value: str) -> datetime:
    """ISO の日時。時差が書いてなければ日本時間とみなす。"""
    d = datetime.fromisoformat(value)
    return d if d.tzinfo else d.replace(tzinfo=JST)


def _load(p: Path) -> Any:
    for left in (2, 1, 0):
        try:
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            raise
        except (OSError, ValueError):
            if not left:
                raise
            time.sleep(0.2)              # 書き換えの最中かもしれない


def check(root: str | Path, now: datetime | None = None, *, ctl: dict[str, Any] | None = None) -> tuple[str, str]:
    """(状態, 理由)。状態は OFF（今までどおり動く）・ACTIVE（見送る）・BROKEN（見送って知らせる）。例外は出さない。"""
    if ctl is None:
        from stoppred.control import load_control
        ctl = load_control(root)
    if not tne._flag((ctl.get("link") or {}).get("ticket", True)):
        return OFF, ""
    base = tne.active(root, tne.config(ctl=ctl))
    if base is None:
        return OFF, ""
    p = base / LINK_DIR / NAME
    now = (now or datetime.now(JST)).astimezone(JST)
    try:
        t = _load(p)
        if date.fromisoformat(t["target_date"]) != now.date():
            return OFF, ""
        until = _when(t["expires_at"]).astimezone(JST)
        session = SESSIONS.get(t.get("session"), "")
    except FileNotFoundError:
        return OFF, ""
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        return BROKEN, f"運転の札が読めません（{p}: {type(e).__name__}）。直すか消すまで、予約の予想・答え合わせをしません"
    if now >= until:
        return OFF, ""
    return ACTIVE, f"統合運転の実行中（{session}{'・' if session else ''}{until:%H:%M} まで）"
