"""予想が出たらすぐ配信（B）。status が _DONE / _JUDGED を置いた直後に動く。

設定は config/outputs.toml の [notify]（既定は切）。URL やトークンはリポジトリに書かず、
環境変数（url_env）か config/outputs.local.toml（git に入らない）に書く。

送り先の種類（[[notify.targets]] の type）:
- discord  … Discord の Webhook に文字で送る（{"content": 本文}、2000字まで）
- slack    … Slack の Incoming Webhook に文字で送る（{"text": 本文}）
- webhook  … 任意の URL に JSON で送る（本文 text と predict.json / judge.json の中身 payload）
- command  … 任意のコマンドを起動する（例: erume の deliver.mjs をすぐ流す）

送れなくても予想そのもの（predict.json・_DONE・終了コード）には影響しない。結果は notify.json と run.log に残す。
once = true（既定）なら、同じ日・同じパターンで一度送れた送り先には二度送らない（手で流し直したとき用）。
環境変数 NAKAYOSHI_NOTIFY=0 で一時的に止められる。
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from stoppred.writers.status import should_mark

NOTIFY_FILE = "notify.json"
DISCORD_MAX = 2000


# ---------------------------------------------------------------------------
# 送るかどうか
# ---------------------------------------------------------------------------
def settings(ctx) -> dict[str, Any]:
    return dict(ctx.outputs.get("notify") or {})


def wanted(ctx, cfg: dict[str, Any] | None = None) -> bool:
    cfg = settings(ctx) if cfg is None else cfg
    if not cfg.get("enabled", False):
        return False
    if os.environ.get("NAKAYOSHI_NOTIFY", "1").strip() in ("0", "false", "off", "no"):
        return False
    if ctx.kind not in cfg.get("kinds", ["predict"]):
        return False
    sts = cfg.get("strategies") or []
    if sts and ctx.strategy.name not in sts:
        return False
    if not should_mark(ctx) and not cfg.get("on_fail", False):
        return False
    return True


# ---------------------------------------------------------------------------
# 本文
# ---------------------------------------------------------------------------
def _yen(v: Any) -> str:
    try:
        return f"{float(v):,.0f}"
    except (TypeError, ValueError):
        return "-"


def _pct(v: Any) -> str:
    try:
        return f"{float(v):.0%}"
    except (TypeError, ValueError):
        return "-"


def message(ctx, top: int = 10) -> str:
    st = ctx.strategy
    what = "予想" if ctx.kind == "predict" else "答え合わせ"
    head = f"【仲良し君】{ctx.target_date} の{what}（{st.title or st.name}）"
    lines = [head]
    if not should_mark(ctx):
        e = ctx.error or {}
        lines.append(f"✗ 止まりました（終了コード {ctx.exit_code}）{e.get('message', '')}")
        return "\n".join(lines)
    sub = []
    if ctx.trade_date:
        sub.append(f"相場日 {ctx.trade_date}")
    dq = (ctx.meta or {}).get("data_quality")
    if dq and ctx.kind == "predict":
        sub.append(f"データ レベル{dq.get('level')}/5")
    if ctx.exit_code:
        sub.append(f"終了コード {ctx.exit_code}")
    if sub:
        lines.append("　".join(sub))
    pred = ctx.prediction
    labels = ctx.outputs.get("labels", {})
    lab = None
    if ctx.labels is not None and len(ctx.labels):
        lab = ctx.labels.set_index(["direction", "code"])
    if pred is not None and len(pred):
        for d in ("up", "down"):
            g = pred.loc[pred["direction"] == d].sort_values("rank")
            if not len(g):
                continue
            lines.append(f"■ {labels.get(d, d)} {len(g)}銘柄")
            for _, r in g.head(top).iterrows():
                ref = "（参考）" if bool(r.get("reference", False)) else ""
                s = (f"{int(r['rank'])}. {r['code']} {r.get('name') or ''} 確度{r.get('confidence') or '-'}"
                     f" 基準{_yen(r.get('base'))}→{_yen(r.get('stop'))} 到達率{_pct(r.get('hit_rate'))}{ref}")
                if lab is not None and (d, r["code"]) in lab.index:
                    s += f" → {lab.loc[(d, r['code']), 'mark']}"
                lines.append(s)
            if len(g) > top:
                lines.append(f"…ほか {len(g) - top} 銘柄")
    if ctx.kind == "predict":
        from stoppred.core.freshness import notes_of
        lines += [f"⚠ {t}" for t in notes_of(ctx.warnings)[:3]]
    if ctx.warnings:
        lines.append(f"⚠ 警告 {len(ctx.warnings)} 件（run.log を参照）")
    return "\n".join(lines)


def _payload(ctx) -> dict[str, Any]:
    from stoppred.writers.json import payload
    try:
        return payload(ctx)
    except Exception:  # noqa: BLE001  止まったときなど
        return {"strategy": ctx.strategy.name, "target_date": ctx.target_date, "exit_code": ctx.exit_code}


# ---------------------------------------------------------------------------
# 送り先
# ---------------------------------------------------------------------------
def resolve_url(target: dict[str, Any]) -> str:
    """url_env（環境変数の名前）を優先し、無ければ url（outputs.local.toml に書いたもの）。"""
    env = target.get("url_env")
    if env and os.environ.get(env):
        return os.environ[env].strip()
    return str(target.get("url") or "").strip()


def post_json(url: str, body: dict[str, Any], timeout: float) -> int:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                          "User-Agent": "nakayoshikun-notify"})
    with urllib.request.urlopen(req, timeout=timeout) as res:   # noqa: S310  URL は利用者の設定
        return int(res.status)


def placeholders(ctx) -> dict[str, str]:
    key = "predict_json" if ctx.kind == "predict" else "judge_json"
    return {
        "date": ctx.target_date,
        "strategy": ctx.strategy.name,
        "kind": ctx.kind,
        "erume_kind": "morning" if ctx.kind == "predict" else "result",
        "out_dir": str(ctx.out_dir),
        "json": str(ctx.path(key)),
        "exit_code": str(ctx.exit_code),
        "root": str(ctx.root),
    }


def run_command(ctx, target: dict[str, Any], timeout: float) -> str:
    cmd = target.get("command")
    if not cmd:
        raise ValueError("command がない")
    ph = placeholders(ctx)
    if isinstance(cmd, str):
        args: list[str] | str = cmd.format(**ph)
        shell = True
    else:
        args = [str(a).format(**ph) for a in cmd]
        shell = False
    cwd = target.get("cwd") or None
    env = dict(os.environ)
    env.update({f"NAKAYOSHI_{k.upper()}": v for k, v in ph.items()})
    if target.get("wait", False):
        r = subprocess.run(args, shell=shell, cwd=cwd, env=env, timeout=timeout,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise RuntimeError(f"終了コード {r.returncode} {(r.stderr or r.stdout).strip()[-200:]}")
        return "終了コード 0"
    # 待たない（予想の流れを止めない）。出力は out_dir/notify_command.log へ
    logf = open(Path(ctx.out_dir) / "notify_command.log", "a", encoding="utf-8")  # noqa: SIM115
    kw: dict[str, Any] = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen(args, shell=shell, cwd=cwd, env=env, stdout=logf, stderr=subprocess.STDOUT, **kw)
    logf.close()
    return f"起動 pid={p.pid}"


def send(ctx, target: dict[str, Any], text: str, timeout: float) -> str:
    typ = str(target.get("type", "")).lower()
    if typ == "command":
        return run_command(ctx, target, timeout)
    url = resolve_url(target)
    if not url:
        raise LookupError(f"URL が無い（環境変数 {target.get('url_env') or '-'} も url も空）")
    if typ == "discord":
        body: dict[str, Any] = {"content": text if len(text) <= DISCORD_MAX else text[:DISCORD_MAX - 1] + "…"}
    elif typ == "slack":
        body = {"text": text}
    elif typ == "webhook":
        body = {"text": text, "kind": ctx.kind, "strategy": ctx.strategy.name,
                "target_date": ctx.target_date, "ok": should_mark(ctx), "payload": _payload(ctx)}
    else:
        raise ValueError(f"知らない type {typ!r}（discord / slack / webhook / command）")
    code = post_json(url, body, timeout)
    return f"HTTP {code}"


def target_wanted(ctx, target: dict[str, Any]) -> bool:
    """送り先ごとの絞り込み（enabled・kinds・strategies）。書かなければ全体の設定どおり。"""
    if not target.get("enabled", True):
        return False
    if target.get("kinds") and ctx.kind not in target["kinds"]:
        return False
    if target.get("strategies") and ctx.strategy.name not in target["strategies"]:
        return False
    return True


def target_name(target: dict[str, Any], i: int) -> str:
    return str(target.get("name") or f"{target.get('type', '?')}#{i + 1}")


# ---------------------------------------------------------------------------
# 書き出しの入口（write_all が status の後に呼ぶ）
# ---------------------------------------------------------------------------
def write(ctx) -> list[Path]:
    """送れなくても・設定の書き方がまちがっていても、予想（_DONE・終了コード）には影響させない。"""
    try:
        return _write(ctx)
    except Exception as e:  # noqa: BLE001  [notify] の書きまちがいなど。中身（URL）は出さず種類だけ残す
        msg = f"配信（[notify]）を流せなかった（{type(e).__name__}）。config/outputs.local.toml の [notify] の書き方を確かめる"
        ctx.warnings.append(msg)
        try:
            with open(ctx.path("log"), "a", encoding="utf-8") as f:
                f.write(f"  ⚠ {msg}\n")
        except (OSError, KeyError):
            pass
        return []


def _write(ctx) -> list[Path]:
    cfg = settings(ctx)
    if not wanted(ctx, cfg):
        return []
    targets = [t for t in cfg.get("targets", []) or [] if target_wanted(ctx, t)]
    if not targets:
        return []
    rec_path = Path(ctx.out_dir) / NOTIFY_FILE
    try:
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = {}
    sent = rec.setdefault("sent", {})          # "<kind>:<送り先名>" → 送れた時刻
    history = rec.setdefault("history", [])
    text = message(ctx, int(cfg.get("top", 10)))
    timeout = float(cfg.get("timeout_sec", 15))
    once = bool(cfg.get("once", True))
    log_lines = []
    for i, t in enumerate(targets):
        name = target_name(t, i)
        key = f"{ctx.kind}:{name}"
        if once and should_mark(ctx) and key in sent:
            log_lines.append(f"  配信 {name}: 送信済み（{sent[key]}）なので飛ばした")
            continue
        try:
            detail = send(ctx, t, text, timeout)
            ok = True
        except (OSError, ValueError, LookupError, RuntimeError, subprocess.SubprocessError,
                urllib.error.URLError) as e:
            # 例外の文に URL がそのまま入ることがある（https:// の書き忘れなど）。URL は鍵なので記録に残さない
            url = resolve_url(t)
            detail = f"{type(e).__name__}: {e}"
            for secret in filter(None, (url, url.partition("://")[2], url.partition("?")[2])):
                detail = detail.replace(secret, "＊＊＊")
            ok = False
        history.append({"at": ctx.generated_at, "kind": ctx.kind, "target": name,
                        "ok": ok, "detail": detail, "exit_code": ctx.exit_code})
        if ok and should_mark(ctx):
            sent[key] = ctx.generated_at
        log_lines.append(f"  {'✓' if ok else '⚠'} 配信 {name}: {detail}")
    rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        with open(ctx.path("log"), "a", encoding="utf-8") as f:
            f.write("\n".join(log_lines) + "\n")
    except (OSError, KeyError):
        pass
    return [rec_path]
