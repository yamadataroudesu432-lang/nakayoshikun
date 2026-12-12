"""取得できなかった URL の一括解析・一括抽出。

  python -m stoppred urls list    --date D [--for predict|judge]   取得できなかった入力と URL の一覧だけ
  python -m stoppred urls analyze --date D [--for predict|judge]   それぞれの URL に今つながるか・なぜ取れないかを調べる
  python -m stoppred urls extract --date D [--for predict|judge]   取れなかった分を抽出ロイド君にまとめて取り直させ、集め直す

「取得できなかった」もの:
  1. その日の入力（data/raw/<日付>/）で、無い（missing）・別の日のものしか無い（wrongday）・代わりのファイルで読んだ（fallback）入力。
     URL は config/source_info.toml の url（<相場日> は実際の日付に置き換える）
  2. 抽出ロイド君の取得記録（output/manifest/*.json）で、その日の取得のうち state が done でないもの・warnings に URL が書かれたもの

一括解析は URL ごとに最初の 1 バイトだけ取りにいく（Range: bytes=0-0。ファイルそのものは落とさない）ので軽い。
結果は out/<日付>/urls.json と out/<日付>/urls.md（人が読む用）。
一括抽出は足りない入力からモードを決め（config/collect.toml の [auto_extract.modes]）、抽出ロイド君の cli.py を流してから
collect をやり直す。予想用は予想日の 8:30 まで、答え合わせ用は当日 15:30 以降だけ（答えが混ざるのを防ぐ。collect と同じ決まり）。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

JST = timezone(timedelta(hours=9))
URL_RE = re.compile(r"https?://[^\s\"'<>）)、,]+")
FAILED = ("missing", "wrongday", "fallback")
STATUS_TEXT = {"missing": "無い", "wrongday": "別の日のものしか無い", "fallback": "代わりのファイルで読んだ"}


@dataclass
class Failed:
    logical: str
    label: str
    status: str                 # missing / wrongday / fallback / manifest
    url: str = ""
    site: str = ""
    when: str = ""
    extractor: str = ""
    note: str = ""
    result: dict[str, Any] = field(default_factory=dict)    # 一括解析の結果

    def line(self) -> str:
        s = f"{self.label}（{self.logical}）: {STATUS_TEXT.get(self.status, self.status)}"
        if self.url:
            s += f"  {self.url}"
        if self.result:
            s += f"\n      → {self.result.get('verdict', '')}"
        return s


def _fill(text: Any, trade: date | None) -> str:
    text = str(text or "")
    return text.replace("<相場日>", trade.isoformat()) if trade else text


def list_failed(root: str | Path, t: date, *, purpose: str = "predict", raw: str | Path | None = None,
                assess: Callable[..., Any] | None = None, manifests: list[dict[str, Any]] | None = None) -> list[Failed]:
    """その日の取得できなかった入力と URL（同じ URL は1つにまとめる）。"""
    root = Path(root)
    out: list[Failed] = []
    if assess is None:
        from stoppred.core.calendar import Calendar
        from stoppred.core.datefmt import default_raw
        from stoppred.core.readiness import assess as _assess
        cal = Calendar.load(root / "config" / "holidays.csv")
        r = _assess(Path(raw) if raw else default_raw(root, t), t, root, cal=cal)
    else:
        r = assess(t)
    trade = getattr(r, "trade_date", None)
    for x in getattr(r, "rows", []):
        if x.status in FAILED:
            info = x.info or {}
            out.append(Failed(x.logical, x.label, x.status, _fill(info.get("url"), trade), str(info.get("site", "")),
                              str(info.get("when", "")), str(info.get("extractor", "")), str(x.note or "")))
    # 抽出ロイド君の取得記録で失敗したもの
    if manifests is None:
        manifests = _manifests(root, t, purpose)
    for rec in manifests:
        bad_state = str(rec.get("state", "done")) not in ("done", "ok", "success")
        texts = [str(w) for w in rec.get("warnings") or []] + ([str(rec.get("note") or "")] if bad_state else [])
        urls = [u for w in texts for u in URL_RE.findall(w)]
        if bad_state and not urls:
            out.append(Failed(f"mode:{rec.get('mode')}", f"抽出ロイド君 {rec.get('label') or rec.get('mode')}",
                              "manifest", "", "", "", str(rec.get("mode", "")),
                              f"取得記録 {rec.get('_file', '')} の state = {rec.get('state')}"))
        for u in urls:
            w = next((w for w in texts if u in w), "")
            out.append(Failed(f"mode:{rec.get('mode')}", f"抽出ロイド君 {rec.get('label') or rec.get('mode')}",
                              "manifest", u, "", "", str(rec.get("mode", "")), w[:200]))
    seen: set[tuple[str, str]] = set()
    uniq = []
    for f in out:
        k = (f.logical, f.url)
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return uniq


def _manifests(root: Path, t: date, purpose: str) -> list[dict[str, Any]]:
    """その日に関わる取得記録（予想用は前の日の 15:30〜当日 8:30、答え合わせ用は当日 15:30〜）。"""
    try:
        from stoppred import extractor as X
        from stoppred.collect import extractor_out_dir, load_collect_config, read_manifests
        cfg = load_collect_config(root)
        if not X.load_settings(root).use_extractor:
            return []
        recs = read_manifests(extractor_out_dir(cfg, root))
    except Exception:  # noqa: BLE001  抽出ロイド君が無くても入力の側だけで続ける
        return []
    if purpose == "judge":
        start = datetime(t.year, t.month, t.day, 15, 30)
        end = start + timedelta(hours=16)
    else:
        end = datetime(t.year, t.month, t.day, 8, 30)
        start = end - timedelta(days=4)                      # 連休明けでも前の営業日の夜に届くよう広めに
    out = []
    for r in recs:
        s = r.get("_started")
        if s is None:
            continue
        s = s.replace(tzinfo=None) if getattr(s, "tzinfo", None) else s
        if start <= s <= end:
            out.append(r)
    return out


# ---------------------------------------------------------------------------
# 一括解析
# ---------------------------------------------------------------------------
def probe(url: str, timeout: float = 8, opener: Callable[..., Any] | None = None) -> dict[str, Any]:
    """URL に最初の 1 バイトだけ取りにいき、取れない理由を決める。"""
    if not url or "<" in url:
        return {"verdict": "URL が決まっていない（日付などが入る形）。config/source_info.toml を確かめる", "code": None}
    req = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": "nakayoshikun-url-check/1"})
    t0 = datetime.now()
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
            code = int(getattr(r, "status", 200) or 200)
            ctype = str(r.headers.get("Content-Type", "")) if getattr(r, "headers", None) else ""
        ms = int((datetime.now() - t0).total_seconds() * 1000)
        v = "つながる（今なら取れる。一括抽出で取り直す）"
        if "html" in ctype.lower() and not url.lower().endswith((".htm", ".html", ".aspx", "/")):
            v = "つながるが中身が HTML（エラーページ・ログイン画面の見込み。URL が変わったかもしれない）"
        return {"verdict": v, "code": code, "content_type": ctype, "ms": ms}
    except urllib.error.HTTPError as e:
        code = e.code
        v = {404: "見つからない（404）: まだ公開されていない時刻か、URL が変わった",
             403: "アクセスを断られた（403）: ログイン・アクセス制限・回数制限",
             401: "ログインが要る（401）",
             429: "取りすぎで止められた（429）: 時間をおいて取り直す",
             410: "消された（410）: URL が変わった"}.get(code)
        if v is None:
            v = f"相手のサーバーの不調（{code}）: 時間をおいて取り直す" if code >= 500 else f"取れない（HTTP {code}）"
        return {"verdict": v, "code": code}
    except urllib.error.URLError as e:
        reason = str(getattr(e, "reason", e))
        if "timed out" in reason.lower():
            return {"verdict": f"時間切れ（{timeout:g} 秒）: 相手が重いか、ネットワークが遅い", "code": None}
        if "getaddrinfo" in reason or "Name or service" in reason or "nodename" in reason:
            return {"verdict": "名前が引けない: ネットワークが切れているか、URL のサイト名が違う", "code": None}
        return {"verdict": f"つながらない: {reason}", "code": None}
    except TimeoutError:
        return {"verdict": f"時間切れ（{timeout:g} 秒）: 相手が重いか、ネットワークが遅い", "code": None}
    except Exception as e:  # noqa: BLE001
        return {"verdict": f"調べられない: {type(e).__name__}: {e}", "code": None}


def analyze(items: list[Failed], *, timeout: float = 8, workers: int = 4,
            opener: Callable[..., Any] | None = None) -> list[Failed]:
    targets = [f for f in items if f.url]
    with ThreadPoolExecutor(max_workers=max(1, min(int(workers), 8))) as ex:
        for f, res in zip(targets, ex.map(lambda f: probe(f.url, timeout, opener), targets)):
            f.result = res
    for f in items:
        if not f.url and not f.result:
            f.result = {"verdict": "URL が無い（取得記録の失敗。抽出ロイド君のログを見る）" if f.status == "manifest"
                        else "URL が source_info.toml に無い", "code": None}
    return items


def write_report(root: str | Path, t: date, items: list[Failed], purpose: str) -> list[Path]:
    d = Path(root) / "out" / t.isoformat()
    d.mkdir(parents=True, exist_ok=True)
    body = {"target_date": t.isoformat(), "purpose": purpose,
            "checked_at": datetime.now(JST).isoformat(timespec="seconds"), "items": [asdict(f) for f in items]}
    pj = d / "urls.json"
    pj.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    lines = [f"# {t} 取得できなかった URL（{'予想用' if purpose == 'predict' else '答え合わせ用'}）", ""]
    if not items:
        lines.append("取得できなかったものはありません。")
    for f in items:
        lines += [f"## {f.label}（{f.logical}）", f"- 状態: {STATUS_TEXT.get(f.status, f.status)}"]
        for k, v in (("URL", f.url), ("取得元", f.site), ("いつ出るか", f.when), ("抽出ロイド君", f.extractor),
                     ("メモ", f.note), ("解析", (f.result or {}).get("verdict", ""))):
            if v:
                lines.append(f"- {k}: {v}")
        lines.append("")
    pm = d / "urls.md"
    pm.write_text("﻿" + "\n".join(lines), encoding="utf-8")
    return [pj, pm]


# ---------------------------------------------------------------------------
# 一括抽出
# ---------------------------------------------------------------------------
def extract(root: str | Path, t: date, items: list[Failed], *, purpose: str = "predict",
            now: datetime | None = None, runner=None, collect: bool = True,
            progress: Callable[[str], None] | None = None) -> tuple[int, list[str]]:
    """取れなかった分のモードを抽出ロイド君に流させ、collect をやり直す。(終了コード, 画面に出す行)。"""
    from stoppred import extractor as X
    from stoppred.collect import _at, extractor_out_dir, load_collect_config, run_collect
    root = Path(root)
    cfg = load_collect_config(root)
    say = progress or (lambda s: None)
    lines: list[str] = []
    if not items:
        return 0, ["取得できなかったものはありません。抽出はしません。"]
    clock = now or datetime.now()
    if purpose == "predict":
        end = _at(t, (cfg.get("predict") or {}).get("until", "08:30"))
        if clock > end:
            return 1, [f"✗ 予想用の抽出はしない（{end:%m/%d %H:%M} を過ぎて取ると答えが混ざるため）"]
    elif clock < _at(t, (cfg.get("judge") or {}).get("from", "15:30")):
        return 1, ["✗ 答え合わせ用の抽出は当日の大引け後（15:30）から"]
    missing = [f.logical for f in items if not f.logical.startswith("mode:")]
    modes_direct = [f.extractor for f in items if f.logical.startswith("mode:") and f.extractor]
    modes = X.modes_for(missing, modes_direct, purpose, cfg)
    if not modes:
        return 1, ["✗ 流すモードが決まらない（config/collect.toml の [auto_extract.modes]）"]
    out_dir = extractor_out_dir(cfg, root)
    lines.append(f"抽出ロイド君に取り直させる: {'・'.join(modes)}（取れなかった入力: {'・'.join(missing) or 'なし'}）")
    say(lines[-1])
    runs = X.run_extraction(out_dir, modes, cfg=cfg, root=root, runner=runner, progress=say)
    lines += [r.line() for r in runs]
    ok = any(r.exit_code == 0 for r in runs)
    if ok and collect:
        res = run_collect(t, purpose=purpose, root=root, force=False, auto_extract=False)
        lines.append(f"集め直した（終了コード {res.exit_code}）" + (f"。まだ足りない: {'・'.join(res.missing)}"
                                                                if getattr(res, "missing", None) else ""))
    return (0 if ok else 1), lines


__all__ = ["Failed", "analyze", "extract", "list_failed", "probe", "write_report"]
