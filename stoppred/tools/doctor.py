"""運用チェック（python -m stoppred doctor）。毎日の流れがこの PC で本当に回っているかを1回で確かめる。

抽出ロイド君 → 仲良し君 → erume はファイルだけでつながっていて、どこかが止まっても
それぞれは「自分の仕事は終わった」と言うだけなので、つなぎ目は誰も見ていない。ここでは読むだけで:

  1. この PC の準備     … Python・ライブラリの版・休場日カレンダー・抽出ロイド君の場所・毎日の自動実行の登録
  2. 直近の営業日ごと   … 抽出ロイド君の取得記録（output/manifest/）から
                           「大引け後」「予想直前」が何時に動いたか、前営業日の夜間PTSが何時に取れたか、
                           答え合わせ用の4本値が何時までに入ったか（予想・答え合わせの待ち時間に間に合ったか）
                           仲良し君の予想・答え合わせの結果（終了コード・時刻・自動実行で動いたか）
                           erume などへの知らせ（config/outputs.toml の [notify]）の結果
  3. まとめ             … ✗（止まっている）・⚠（気をつける）と、その対応

何も書き換えない（結果を out/doctor.log に残すだけ）。終了コード 0 は ✗ なし、1 は ✗ あり。
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from stoppred.core.calendar import Calendar, to_date

# scripts/daily_predict・daily_judge の待ち時間の既定（WAIT_MIN・JUDGE_WAIT_MIN）。変えたらここも直す
PREDICT_WAIT_MIN = 30
JUDGE_WAIT_MIN = 200
MODE_LABEL = {"batch_stop": "大引け後", "batch_stop_pre": "予想直前"}
WEEK = "月火水木金土日"
LOG_NAME = "doctor.log"


@dataclass
class Issue:
    mark: str          # ✗ / ⚠
    text: str          # day があるときは「〜の日」の形（まとめで日付を並べる）
    todo: str = ""
    day: str = ""      # 営業日ごとの問題なら「12/9（水）」など
    detail: str = ""   # 日付のあとに付ける（時刻など）


@dataclass
class DoctorReport:
    lines: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    days: list[dict[str, Any]] = field(default_factory=list)

    def add(self, mark: str, text: str, todo: str = "") -> None:
        self.lines.append(f"  {mark} {text}")
        if mark in ("✗", "⚠"):
            self.issues.append(Issue(mark, text, todo))

    @property
    def exit_code(self) -> int:
        return 1 if any(i.mark == "✗" for i in self.issues) else 0

    def text(self) -> str:
        out = list(self.lines)
        out.append("")
        out.append("■ まとめ")
        if not self.issues:
            out.append("  ✓ 止まっているところは見つからなかった")
        groups: dict[tuple[str, str], list[Issue]] = {}
        for i in self.issues:
            groups.setdefault((i.mark, i.text), []).append(i)
        for (mark, text), items in sorted(groups.items(), key=lambda kv: kv[0][0] != "✗"):
            days = [f"{i.day}{i.detail}" for i in items if i.day]
            out.append(f"  {mark} {text}" + (f": {'・'.join(days)}" if days else ""))
            if items[0].todo:
                out.append(f"      → {items[0].todo}")
        return "\n".join(out)

    def to_dict(self) -> dict[str, Any]:
        return {"exit_code": self.exit_code, "days": self.days,
                "issues": [{"mark": i.mark, "text": i.text, "day": i.day, "detail": i.detail, "todo": i.todo}
                           for i in self.issues]}


# ---------------------------------------------------------------------------
# 小物
# ---------------------------------------------------------------------------
def _hm(t: datetime | None, base: date | None = None) -> str:
    if t is None:
        return "—"
    if base is not None and t.date() == base:
        return f"{t:%H:%M}"
    return f"{t.month}/{t.day} {t:%H:%M}"


def _md(d: date) -> str:
    return f"{d.month}/{d.day}（{WEEK[d.weekday()]}）"


def _at(d: date, hhmm: str) -> datetime:
    h, m = str(hhmm).split(":")
    return datetime(d.year, d.month, d.day, int(h), int(m))


def _ts(s: Any) -> datetime | None:
    if not s:
        return None
    try:
        t = datetime.fromisoformat(str(s))
    except ValueError:
        return None
    return t.replace(tzinfo=None) if t.tzinfo else t


def _read_json(p: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _version(mod: str) -> str | None:
    try:
        from importlib.metadata import version
        return version(mod)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# 1. この PC の準備
# ---------------------------------------------------------------------------
def check_pc(root: Path, rep: DoctorReport, today: date, *, schedule_run: Callable | None,
             system: str | None) -> Calendar | None:
    rep.lines.append("■ この PC の準備")
    v = sys.version_info
    rep.add("✓" if v >= (3, 11) else "✗", f"Python {v.major}.{v.minor}.{v.micro}",
            "Python 3.11 以上で setup.bat をもう一度")
    libs = {m: _version(m) for m in ("pandas", "openpyxl", "xlrd")}
    lacking = [m for m, ver in libs.items() if not ver]
    if lacking:
        rep.add("✗", f"ライブラリが入っていない: {'・'.join(lacking)}", "setup.bat をもう一度ダブルクリック（pip で入れ直す）")
    else:
        rep.add("✓", "ライブラリ " + "・".join(f"{m} {ver}" for m, ver in libs.items()))
        major = int(re.match(r"\d+", libs["pandas"] or "0").group())
        if major >= 4:
            rep.add("✗", f"pandas {libs['pandas']} は .xls（東証の空売り規制など）を読めない版",
                    'setup.bat をもう一度（pyproject.toml の "pandas<4" で入れ直す）')

    cal = None
    hol = root / "config" / "holidays.csv"
    try:
        cal = Calendar.load(hol)
    except Exception as e:  # noqa: BLE001
        rep.add("✗", f"休場日カレンダー（config/holidays.csv）が読めない: {e}", "python -m stoppred calendar")
    if cal is not None:
        need = [today.year, today.year + 1]
        miss = [y for y in need if y not in cal.covered_years]
        if miss:
            rep.add("⚠" if today.year not in miss else "✗",
                    f"休場日カレンダーに {'・'.join(map(str, miss))} 年が無い",
                    "メイン画面の「休場日カレンダー更新」か python -m stoppred calendar（毎朝の自動実行も足す）")
        else:
            rep.add("✓", f"休場日カレンダー {today.year}・{today.year + 1} 年あり")

    if schedule_run is not False:
        from stoppred.gui.state import schedule_status
        try:
            lines = schedule_status(root, system=system, run=schedule_run)
        except Exception as e:  # noqa: BLE001
            lines = [f"⚠ 自動実行の登録状況が分からない: {e}"]
        for ln in lines:
            mark, _, text = ln.partition(" ")
            rep.add(mark if mark in ("✓", "✗", "⚠") else "・", "自動実行 " + text,
                    "setup.bat をもう一度（タスク スケジューラ / crontab に登録し直す）")
    return cal


# ---------------------------------------------------------------------------
# 2. 抽出ロイド君の取得記録
# ---------------------------------------------------------------------------
def load_extractor(root: Path, rep: DoctorReport) -> list[dict[str, Any]] | None:
    from stoppred.collect import extractor_out_dir, load_collect_config, read_manifests
    try:
        out_dir = extractor_out_dir(load_collect_config(root), root)
    except Exception as e:  # noqa: BLE001
        rep.add("✗", f"抽出ロイド君の場所が決まっていない（{e}）",
                "抽出ロイド君のフォルダを setup.bat の上にドラッグ＆ドロップ")
        return None
    if not out_dir.is_dir():
        rep.add("✗", f"抽出ロイド君の output フォルダが無い: {out_dir}",
                "抽出ロイド君のフォルダを setup.bat の上にドラッグ＆ドロップ（config/collect.local.toml に書く）")
        return None
    if not (out_dir / "manifest").is_dir():
        rep.add("✗", f"抽出ロイド君の取得記録のフォルダが無い: {out_dir / 'manifest'}",
                "抽出ロイド君を取得記録（manifest）つきの版に更新する。手でファイルを置く運用ならこのままでよい")
        return None
    recs = read_manifests(out_dir)
    last = max((r["_finished"] for r in recs), default=None)
    rep.add("✓", f"抽出ロイド君 {out_dir}（取得記録 {len(recs)} 件、最後 {_hm(last)}）")
    return recs


def _files(recs: list[dict[str, Any]]) -> list[tuple[str, datetime, dict[str, Any]]]:
    out = []
    for r in recs:
        for f in r.get("files") or []:
            p = f.get("path")
            if p:
                out.append((Path(p).name, _ts(f.get("saved_at")) or r["_finished"], r))
    return out


def _matches(name: str, patterns: list[str]) -> bool:
    from stoppred.collect import base_name
    from stoppred.core.discover import _match
    b = base_name(name)
    return any(_match(b, p) for p in patterns)


def extractor_day(t: date, d: date, recs: list[dict[str, Any]], sources: dict, times: dict[str, str],
                  now: datetime) -> dict[str, Any]:
    """予想日 T（前営業日 D）について、抽出ロイド君が何時に何を取ったか。"""
    p_start, p_end = _at(d, "15:30"), _at(t, "08:30")
    p_deadline = _at(t, times["predict"]) + timedelta(minutes=PREDICT_WAIT_MIN)
    j_start, j_end = _at(t, "15:30"), _at(t + timedelta(days=1), "15:30")
    j_deadline = _at(t, times["judge"]) + timedelta(minutes=JUDGE_WAIT_MIN)

    def runs(mode: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        return [r for r in recs if r.get("mode") == mode and start <= r["_started"] < end]

    info: dict[str, Any] = {"date": t.isoformat(), "prev": d.isoformat(),
                            "predict_deadline": p_deadline.isoformat(timespec="minutes"),
                            "judge_deadline": j_deadline.isoformat(timespec="minutes")}
    for key, mode, s, e in (("close_prev", "batch_stop", p_start, p_end), ("pre", "batch_stop_pre", p_start, p_end),
                            ("close", "batch_stop", j_start, j_end)):
        rs = runs(mode, s, e)
        info[key] = [{"file": r["_file"], "started": r["_started"].isoformat(timespec="minutes"),
                      "finished": r["_finished"].isoformat(timespec="minutes"), "state": r.get("state"),
                      "warnings": list(r.get("warnings") or [])} for r in rs]

    # 前営業日 D の夜間PTS（ファイル名に D の日付）が最初に取れた時刻（D 15:30〜T の翌日まで探す）
    night_pat = list(sources["pts_night"].patterns) if "pts_night" in sources else ["pts_Japannext_*_FSA四本値_夜.csv"]
    later = [r for r in recs if p_start <= r["_started"] < _at(t + timedelta(days=1), "23:59")]
    hits = sorted(ts for name, ts, _ in _files(later)
                  if _matches(name, night_pat) and d.isoformat() in name)
    info["pts_night_first"] = hits[0].isoformat(timespec="minutes") if hits else None

    # 答え合わせ用の当日の4本値（quote_today に当たるファイル）の最後の保存時刻
    q_pat = list(sources["quote_today"].patterns) if "quote_today" in sources else ["JPX株価_[0-9]*.json"]
    close_recs = runs("batch_stop", j_start, j_end)
    qs = [(name, ts) for name, ts, _ in _files(close_recs) if _matches(name, q_pat)]
    from stoppred.collect import base_name
    info["quote_count"] = len({base_name(n) for n, _ in qs})
    info["quote_last"] = max((ts for _, ts in qs), default=None)
    info["quote_last"] = info["quote_last"].isoformat(timespec="minutes") if info["quote_last"] else None
    info["predict_due"] = now >= p_deadline
    info["judge_due"] = now >= j_deadline
    return info


def report_extractor_day(rep: DoctorReport, info: dict[str, Any]) -> None:
    t, d = to_date(info["date"]), to_date(info["prev"])
    pdl, jdl = _ts(info["predict_deadline"]), _ts(info["judge_deadline"])

    def run_text(key: str, label: str, base: date) -> str:
        rs = info[key]
        if not rs:
            return f"{label} なし"
        r = rs[-1]
        s = f"{label} {_hm(_ts(r['started']), base)}〜{_hm(_ts(r['finished']), base)}"
        return s + ("" if r.get("state") == "done" else f"（{r.get('state')}）")

    # 予想用
    head = f"抽出（予想用）: {run_text('close_prev', f'大引け後 {d.month}/{d.day}', d)} ／ {run_text('pre', '予想直前', t)}"
    pts = _ts(info["pts_night_first"])
    if pts is None:
        pts_text = f"夜間PTS（{d.month}/{d.day} 夜の分）取れていない"
    else:
        pts_text = f"夜間PTS（{d.month}/{d.day} 夜の分）{_hm(pts, t)}"
    if not info["predict_due"]:
        rep.add("・", f"{head} ／ {pts_text}（予想の時刻 {pdl:%H:%M} より前）")
    else:
        late = pts is not None and pts > pdl
        miss_run = not info["close_prev"] or not info["pre"]
        mark = "✗" if (pts is None or miss_run) else ("⚠" if late else "✓")
        rep.lines.append(f"  {mark} {head} ／ {pts_text}" + (f"（予想は {pdl:%H:%M} まで待つ）" if late else ""))
        if not info["close_prev"]:
            rep.issues.append(Issue("✗", "予想用の「ストップ予想 大引け後」（前営業日 17:30）が動いていない日",
                                    "抽出ロイド君の自動トリガー（trigger_plan）に平日 17:30「ストップ予想 大引け後」を入れる",
                                    _md(t)))
        if not info["pre"]:
            rep.issues.append(Issue("✗", "「ストップ予想 予想直前」（5:30）が動いていない日",
                                    "抽出ロイド君の自動トリガー（trigger_plan）に平日 5:30「ストップ予想 予想直前」を入れ、PC を起こしておく",
                                    _md(t)))
        if pts is None:
            rep.issues.append(Issue("✗", "予想に要る前営業日の夜間PTSが取れていない日",
                                    "Japannext の FSA四本値_夜 が出る時刻を確かめる。間に合わない日は "
                                    "メイン画面の「足りなくても代用して予想する」で出す（信用度が下がる）", _md(t)))
        elif late:
            rep.issues.append(Issue("⚠", f"夜間PTSが予想の待ち（{pdl:%H:%M}）より後に取れた日",
                                    "予想の時刻（config/setup.toml の predict）を遅らせるか、"
                                    "その日は手で「朝の処理をまとめて」を押す", _md(t), f" {_hm(pts, t)}"))
        for r in info["pre"]:
            for w in r.get("warnings") or []:
                rep.lines.append(f"      ⚠ 抽出ロイド君: {w}")

    # 答え合わせ用
    if info["judge_due"]:
        head = f"抽出（答え合わせ用）: {run_text('close', '大引け後', t)}"
        ql = _ts(info["quote_last"])
        if not info["close"] or not info["quote_count"]:
            rep.lines.append(f"  ✗ {head} ／ 当日の4本値なし")
            rep.issues.append(Issue("✗", "答え合わせに要る当日の4本値（jpxquote / JPX株価_<コード>.json）が取れていない日",
                                    "抽出ロイド君の「ストップ予想 大引け後」（17:30）に jpxquote が入っているか確かめる", _md(t)))
        else:
            late = ql is not None and ql > jdl
            rep.lines.append(f"  {'⚠' if late else '✓'} {head} ／ 当日の4本値 {info['quote_count']} 本・最後 {_hm(ql, t)}"
                             + (f"（答え合わせは {jdl:%H:%M} まで待つ）" if late else ""))
            if late:
                rep.issues.append(Issue("⚠", f"当日の4本値が答え合わせの待ち（{jdl:%H:%M}）より後まで入っていた日",
                                        "答え合わせの時刻（config/setup.toml の judge）を遅らせるか、入り終わってから"
                                        "メイン画面の「夜の処理をまとめて」を押す（足りない銘柄は － になる）",
                                        _md(t), f" {_hm(ql, t)}"))


# ---------------------------------------------------------------------------
# 仲良し君の結果と erume への知らせ
# ---------------------------------------------------------------------------
_EXIT_SHORT = {0: "正常", 1: "必須ファイルなし", 2: "日付が合わない", 3: "休場日", 4: "候補不足（参考で補った）",
               5: "レイアウト不一致"}


def daily_log_runs(root: Path) -> dict[tuple[str, str, str], int]:
    """out/daily.log の「predict 2026-12-09 stop_next_day 終了コード 4」から (kind, 日付, パターン) → 終了コード。"""
    p = root / "out" / "daily.log"
    out: dict[tuple[str, str, str], int] = {}
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for m in re.finditer(r"\b(predict|judge) (\d{4}-\d{2}-\d{2}) (\S+) 終了コード (-?\d+)", text):
        out[(m.group(1), m.group(2), m.group(3))] = int(m.group(4))
    return out


def stoppred_day(root: Path, t: date, cal: Calendar | None, strategy: str = "stop_next_day") -> dict[str, Any]:
    od = root / "out" / t.isoformat() / strategy
    st = _read_json(od / "status.json") or {}
    pj = _read_json(od / "predict.json")
    jj = _read_json(od / "judge.json")
    res: dict[str, Any] = {"dir": str(od)}
    if pj is not None:
        res["predict"] = {"exit_code": pj.get("exit_code", 0), "at": pj.get("generated_at"),
                          "done": (od / "_DONE").exists(), "level": (pj.get("data_quality") or {}).get("level"),
                          "substituted": (pj.get("data_quality") or {}).get("substituted") or []}
    elif st.get("kind") == "predict":
        res["predict"] = {"exit_code": st.get("exit_code"), "at": st.get("generated_at"), "done": False,
                          "error": (st.get("error") or {}).get("message", "")}
    if jj is not None:
        res["judge"] = {"exit_code": jj.get("exit_code", 0), "at": jj.get("generated_at"),
                        "done": (od / "_JUDGED").exists(), "summary": jj.get("summary") or {}}
    elif st.get("kind") == "judge":
        res["judge"] = {"exit_code": st.get("exit_code"), "at": st.get("generated_at"), "done": False,
                        "error": (st.get("error") or {}).get("message", "")}
    res["notify"] = _read_json(od / "notify.json")
    return res


def report_stoppred_day(rep: DoctorReport, t: date, info: dict[str, Any], auto: dict,
                        now: datetime, times: dict[str, str]) -> None:
    p_due = now >= _at(t, times["predict"]) + timedelta(minutes=PREDICT_WAIT_MIN)
    j_due = now >= _at(t, times["judge"]) + timedelta(minutes=JUDGE_WAIT_MIN)
    for kind, label, due in (("predict", "予想", p_due), ("judge", "答え合わせ", j_due)):
        r = info.get(kind)
        ran = auto.get((kind, t.isoformat(), "stop_next_day"))
        how = "自動実行" if ran is not None else "手で流した（自動実行の記録なし）"
        if r is None:
            if due:
                why = "自動実行の記録も無い" if ran is None else f"自動実行は終了コード {ran}"
                rep.lines.append(f"  ✗ {label}: 出ていない（{why}）")
                rep.issues.append(Issue("✗", f"{label}が出ていない日" + ("（自動実行の記録も無い）" if ran is None else ""),
                                        "out/daily.log の最後を見る。自動実行の記録が無ければ、その時刻に PC が止まって"
                                        f"いなかったか、タスク スケジューラの「仲良し君 {label}」を確かめる",
                                        _md(t), "" if ran is None else f"（{why}）"))
            else:
                rep.lines.append(f"  ・ {label}: まだ")
            continue
        code = r.get("exit_code")
        at = _ts(r.get("at"))
        ok = r.get("done")
        extra = ""
        if kind == "predict" and r.get("level") is not None and r.get("substituted"):
            extra = f"・代用あり（レベル {r['level']}）"
        if kind == "judge" and r.get("summary"):
            sm = r["summary"]
            extra = "・" + " ".join(f"{'S高' if k == 'stop_high' else 'S安'} " +
                                    "".join(f"{m}{n}" for m, n in (v.get('marks') or {}).items() if n)
                                    for k, v in sm.items() if isinstance(v, dict))
        mark = "✓" if ok else "✗"
        rep.lines.append(f"  {mark} {label}: {_hm(at, t)} 終了コード {code}（{_EXIT_SHORT.get(code, '')}）{extra}・{how}")
        if not ok:
            msg = r.get("error") or _EXIT_SHORT.get(code, "")
            rep.issues.append(Issue("✗", f"{label}が止まった日",
                                    f"メイン画面でその日を開き、{label}のカードと run.log の ✗ 行を見る",
                                    _md(t), f"（終了コード {code}: {msg}）"))
    nt = info.get("notify")
    hist = nt.get("history") if isinstance(nt, dict) else None
    if isinstance(hist, list):
        last: dict[tuple[str, str], dict[str, Any]] = {}
        for x in hist:                                   # 送り先・種類ごとに最後の1回
            if isinstance(x, dict):
                last[(str(x.get("kind", "")), str(x.get("target", "")))] = x
        for (kind, target), x in sorted(last.items()):
            ok = bool(x.get("ok"))
            label = "予想" if kind == "predict" else "答え合わせ"
            rep.lines.append(f"  {'✓' if ok else '⚠'} 知らせ {target}（{label}）{_hm(_ts(x.get('at')), t)}: "
                             f"{x.get('detail', '') or ('送った' if ok else '送れなかった')}")
            if not ok:
                rep.issues.append(Issue("⚠", f"{label}の知らせ {target} が送れなかった日",
                                        "config/outputs.local.toml の送り先（URL・コマンド・cwd）を確かめる",
                                        _md(t), f"（{x.get('detail', '')}）"))


def check_handoff(root: Path, rep: DoctorReport) -> None:
    """erume などへの受け渡し（config/outputs.toml の [notify] と config/gui.toml の image_dirs）。"""
    from stoppred.writers import load_outputs
    rep.lines.append("")
    rep.lines.append("■ erume への受け渡し")
    out_dir = (root / "out").resolve()
    rep.add("・", f"予想・答え合わせの置き場所: {out_dir}（erume はここの _DONE / _JUDGED を見て読む）")
    try:
        nt = dict(load_outputs(root).get("notify") or {})
    except Exception as e:  # noqa: BLE001
        rep.add("⚠", f"config/outputs.toml が読めない: {e}", "config/outputs.toml を元に戻す")
        return
    if not nt.get("enabled"):
        rep.add("・", "予想が出たらすぐ知らせる（[notify]）は切。erume は erume 自身の時刻に読みに来る")
    else:
        targets = [t for t in nt.get("targets") or [] if t.get("enabled", True)]
        if not targets:
            rep.add("⚠", "[notify] は入だが送り先（[[notify.targets]]）が無い",
                    "config/outputs.local.toml に送り先を書く（見本は config/outputs.local.toml.example）")
        for t in targets:
            name, typ = t.get("name", ""), t.get("type", "")
            if typ == "command":
                cwd = t.get("cwd")
                if cwd and not Path(str(cwd)).expanduser().is_dir():
                    rep.add("✗", f"知らせ {name}（command）の cwd が無い: {cwd}",
                            "config/outputs.local.toml の cwd を erume のフォルダに直す")
                else:
                    rep.add("✓", f"知らせ {name}（command）: {' '.join(map(str, t.get('command') or []))}")
            else:
                import os
                env = t.get("url_env")
                has = bool((env and os.environ.get(env)) or t.get("url"))
                rep.add("✓" if has else "✗", f"知らせ {name}（{typ}）" + ("" if has else f": URL が無い（{env or 'url'}）"),
                        f"環境変数 {env} か config/outputs.local.toml の url に Webhook の URL を書く")
    from stoppred.gui.state import gui_config
    dirs = list(gui_config(root).get("image_dirs") or [])
    for d in dirs:
        p = Path(str(d)).expanduser()
        p = p if p.is_absolute() else root / p
        rep.add("✓" if p.is_dir() else "⚠", f"画像フォルダ（config/gui.toml の image_dirs）: {p}"
                + ("" if p.is_dir() else " が無い"), "config/gui.toml の image_dirs を erume の画像フォルダに直す")


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------
def run_doctor(root: str | Path, *, end: date | str | None = None, days: int = 5, now: datetime | None = None,
               schedule_run: Callable | None | bool = None, system: str | None = None,
               write_log: bool = True) -> DoctorReport:
    from stoppred.core.discover import load_sources
    from stoppred.gui.state import jst_now, schedule_times

    root = Path(root)
    now = now or jst_now().replace(tzinfo=None)
    today = to_date(end) if end else now.date()
    rep = DoctorReport()
    rep.lines.append(f"仲良し君 運用チェック {now:%Y-%m-%d %H:%M}（直近 {days} 営業日）")
    rep.lines.append("")
    cal = check_pc(root, rep, today, schedule_run=schedule_run, system=system)
    recs = load_extractor(root, rep)
    times = schedule_times(root)
    try:
        sources, _ = load_sources(root / "config" / "sources.toml")
    except Exception:  # noqa: BLE001
        sources = {}
    auto = daily_log_runs(root)

    targets: list[date] = []
    if cal is not None:
        d = today
        for _ in range(60):
            try:
                if cal.is_business_day(d):
                    targets.append(d)
            except ValueError:
                break
            if len(targets) >= days:
                break
            d -= timedelta(days=1)
    for t in reversed(targets):
        rep.lines.append("")
        rep.lines.append(f"■ {_md(t)}")
        day: dict[str, Any] = {"date": t.isoformat()}
        if recs is not None:
            try:
                prev = cal.prev_business_day(t)
            except ValueError:
                prev = t - timedelta(days=1)
            ex = extractor_day(t, prev, recs, sources, times, now)
            report_extractor_day(rep, ex)
            day["extractor"] = ex
        st = stoppred_day(root, t, cal)
        report_stoppred_day(rep, t, st, auto, now, times)
        day["stoppred"] = {k: v for k, v in st.items() if k != "notify"}
        rep.days.append(day)
    check_handoff(root, rep)

    if write_log:
        try:
            (root / "out").mkdir(parents=True, exist_ok=True)
            (root / "out" / LOG_NAME).write_text(rep.text() + "\n", encoding="utf-8")
        except OSError:
            pass
    return rep
