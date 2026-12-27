"""トリガー（予想をいつ始めるか）とオプション機能の設定（config/control.toml ＋ config/control.local.toml）。

仕様は docs/トリガーとオプション機能.md。ここは読む・書く・決まった形に直すだけで、重いものは読まない
（pandas を読まないので、自動読み込み watch やメイン画面から何度呼んでも軽い）。

  load_control(root)                 設定（control.toml に control.local.toml を重ねたもの。足りない項目は既定値）
  save_control(root, {"trigger": {...}})   渡した節・項目だけ control.local.toml に書く（ほかは残す）
  request_stop(root) / stop_requested(root) / clear_stop(root)   分析の中断（out/monitor/stop.request）
  IMAGE_COLUMNS                      画像（提供スペース）に出せる列の一覧
  pick_counts(cfg)                   予想する銘柄数（[count] の up・down。0〜MAX_COUNT）
  predict_target(now, is_bday, cfg)  予想する日（[target]。既定は大引け 15:30 より後なら翌営業日）
  judge_day(d, today, is_bday)       答え合わせする日（まだ来ていない日なら、直前の営業日に戻す）
"""
from __future__ import annotations

import json
import os
import re
import time
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

JST = timezone(timedelta(hours=9))
CONFIG = "control.toml"
LOCAL = "control.local.toml"

DEFAULTS: dict[str, dict[str, Any]] = {
    "trigger": {"on_file": True, "on_button": True, "on_time": False, "times": ["08:00"], "time_collect": True,
                "time_business_days_only": True, "time_notify": False},
    "options": {"force_predict": True, "stop_analysis": True, "cleanup": True, "url_analyze": True,
                "url_extract": True, "extract_button": True, "image_columns": True, "image_export": True,
                "factcheck": True},
    "force": {"notify": False},
    "extract": {"mode": "", "collect_after": True},
    "urls": {"timeout_sec": 8, "workers": 4},
    "cleanup": {"raw_keep_days": 60, "out_keep_days": 0, "errors_keep_days": 30, "store_keep_days": 0, "temp_files": True,
                "log_max_mb": 5},
    "image": {"predict_columns": ["code", "name", "base"],
              "judge_columns": ["code", "name", "base", "mark", "return", "remark"],
              "split": "both", "auto": False, "width": 1400, "font": "", "labels": {},
              "font_latin": "", "font_jp": "", "font_jp_black": ""},
    # 画像の見た目（フォント・文字の大きさ・セルの色・文字の色）。空なら仕様どおり。
    # 書くのは変えた項目だけ（head_size = 70 など。名前と既定値は imaging.STYLE_DEFAULTS）
    "image_style": {},
    "factcheck": {"auto": True, "gate": False, "cross_check": True},
    "monitor": {"enabled": True, "events_max_kb": 1024},
    "links": {"enabled": True, "interval_sec": 30, "erume_dir": "", "extractor_dir": ""},
    # 3アプリの見守りモニター（stoppred/appwatch.py・gui/monitor_window.py）。項目の意味は appwatch.DEFAULTS
    "appmonitor": {"enabled": True, "open_on_start": False, "fps": 8, "poll_sec": 2, "topmost": False, "demo": False,
                   "stall_sec": 180, "error_hold_sec": 600, "extractor_port": 0},
    # 3アプリを一緒に起動（stoppred/trio.py）。項目の意味は trio.DEFAULTS
    "trio": {"enabled": True, "extractor": True, "nakayoshi": True, "erume": True, "follow": True, "check_sec": 10,
             "open_browser": True, "wait_sec": 120, "stop_together": True, "erume_port": 5152},
    # 予想する銘柄数（上昇・下落それぞれ 0〜MAX_COUNT。0 はその側を出さない）。予想・画像・見本の行数がこれに合う
    "count": {"up": 10, "down": 10},
    # T_N_E フォルダ（ツールどうしの受け渡し。stoppred/tne.py）。root が空なら デスクトップ/T_N_E
    # 当日の4本値（JPX株価の現在値・jpx 日報）が無いとき、JPX株価の日足・JPXクオートなどから代わりを作る（loaders/substitute.py）
    # jax_missing は、JAX の値幅表が無いとき東証の値幅の決まりで計算して予想する（loaders/limit_calc.py）
    # 取り込んだファイルの中身を自動で調べ、足りない入力の代わりに使う（core/autosub.py）。auto_types は予想タイプの判定にも使う
    "substitute": {"quote_today": True, "jax_missing": True, "auto_files": True, "auto_types": True, "auto_keep": 0.9, "max_mb": 50},
    # 予想する日の決め方（predict_target）。auto = 営業日の switch_at（大引け 15:30）より前は今日・後は翌営業日、
    # today = いつも今日（休場日なら次の営業日。前の決め方）、next = いつも翌営業日
    "target": {"mode": "auto", "switch_at": "15:30"},
    "tne": {"enabled": True, "root": "", "read_raw": True, "read_in": True, "save_types": True, "save_images": True,
            "auto_images": True},
    # 統合自動運転との受け渡し。ticket = 運転の札がある間は予約を見送る（core/runticket.py）、
    # lock = 同じ予想日・同じパターンは1度に1つだけ（core/runlock.py）、
    # handoff = 足りない過去の日足を肥しの受け渡しファイルから補う（stoppred/handoff.py。既定オフ）
    "link": {"ticket": True, "lock": True, "handoff": False, "handoff_file": ""},
    # 記録と設定の自動の控え（stoppred/backup.py。毎日の答え合わせの最後に1日1回）
    "backup": {"enabled": True, "keep": 10, "folder": ""},
}
MAX_COUNT = 10          # 1方向の上限（strategies/*.toml の n。今までの「上昇10・下落10」）

# 画像（提供スペース）に出せる列: 名前 → (見出し, 幅の比, 寄せ c/w/e, 答え合わせだけか)
# 幅の比 1 ＝ 画像の 193px（仕様の列は imaging.COLUMN_STYLE の画素で描く。見本の幅もこの比）
# 日付・予想（上昇／下落）の2列はいつも左端に付くので、ここには入れない。
IMAGE_COLUMNS: dict[str, tuple[str, float, str, bool]] = {
    "code": ("コード", 1.5, "c", False),
    "name": ("銘柄名", 3.85, "w", False),
    "base": ("前日終値", 2.06, "e", False),
    "stop": ("ストップ値段", 2.05, "e", False),
    "pts": ("PTS値段", 1.9, "e", False),
    "pts_value": ("PTS売買代金", 2.2, "e", False),
    "r": ("r", 1.2, "e", False),
    "conditions": ("条件", 1.6, "c", False),
    "confidence": ("確度", 1.1, "c", False),
    "hit_rate": ("到達率見積り", 1.9, "e", False),
    "confidence_pct": ("予想信頼度", 2.6, "e", False),   # 到達率見積りを % で（「確度」の記号とは別の列）
    "material": ("材料", 3.6, "w", False),
    "sector": ("業種", 2.2, "w", False),
    "mark": ("的中", 1.04, "c", True),
    "return": ("騰落率", 1.45, "e", True),
    "pnl_100": ("100株損益", 2.0, "e", True),
    "close": ("当日終値", 2.05, "e", True),
    "high": ("高値", 2.05, "e", True),
    "low": ("安値", 2.05, "e", True),
    "remark": ("備考", 4.87, "w", True),
    # 自由欄: 中身は空で、見本でダブルクリックして書く（見出しの名前も右クリックで変えられる）
    "free1": ("自由欄1", 2.4, "w", False),
    "free2": ("自由欄2", 2.4, "w", False),
    "free3": ("自由欄3", 2.4, "w", False),
}
FIXED_IMAGE_COLUMNS = [("date", "日付"), ("direction", "予想")]

OPTION_LABELS = {
    "force_predict": "強制的に予想を出す",
    "stop_analysis": "分析の中断",
    "cleanup": "いらないデータの削除",
    "url_analyze": "取得できなかったURLの一括解析",
    "url_extract": "取得できなかったURLの一括抽出",
    "extract_button": "抽出ロイド君で抽出",
    "image_columns": "画像の列を選ぶ",
    "image_export": "画像を書き出す",
    "factcheck": "結果配信のファクトチェック",
}

_HHMM = re.compile(r"^\s*(\d{1,2})[:：](\d{2})\s*$")


# ---------------------------------------------------------------------------
# 読む・書く
# ---------------------------------------------------------------------------
def _read(p: Path) -> dict[str, Any]:
    try:
        with open(p, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def config_mtime(root: str | Path) -> tuple:
    """設定が変わったかどうかの印（watch が毎回読み直さずに済むよう、ファイルの時刻だけ見る）。"""
    out = []
    for name in (CONFIG, LOCAL):
        try:
            out.append(os.stat(Path(root) / "config" / name).st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def load_control(root: str | Path) -> dict[str, dict[str, Any]]:
    cfg = {k: dict(v) for k, v in DEFAULTS.items()}
    for name in (CONFIG, LOCAL):
        for sec, body in _read(Path(root) / "config" / name).items():
            if isinstance(body, dict):
                cfg.setdefault(sec, {}).update(body)
    t = cfg["trigger"]
    t["times"] = normalize_times(t.get("times"))
    for key in ("predict_columns", "judge_columns"):
        cfg["image"][key] = normalize_columns(cfg["image"].get(key), judge=key == "judge_columns")
    if cfg["image"].get("split") not in ("both", "separate", "up", "down"):
        cfg["image"]["split"] = "both"
    cfg["count"] = {d: _count(cfg["count"].get(d), DEFAULTS["count"][d]) for d in ("up", "down")}
    cfg["target"] = normalize_target(cfg.get("target"))
    return cfg


# ---------------------------------------------------------------------------
# 予想する日（[target]）
# ---------------------------------------------------------------------------
TARGET_MODES = {"auto": "自動（大引け後は翌営業日）", "today": "いつも今日", "next": "いつも翌営業日"}


def normalize_target(v: Any) -> dict[str, str]:
    """[target] を決まった形に（読めない mode は auto、読めない時刻は 15:30）。"""
    v = v if isinstance(v, dict) else {}
    mode = str(v.get("mode") or "auto").strip().lower()
    times = normalize_times([v.get("switch_at")]) if v.get("switch_at") not in (None, "") else []
    return {"mode": mode if mode in TARGET_MODES else "auto",
            "switch_at": times[0] if times else DEFAULTS["target"]["switch_at"]}


def _next_bday(d: date, is_bday: Callable[[date], bool]) -> date:
    for _ in range(31):                                  # 年末年始・連休でも 1 か月は続かない
        d += timedelta(days=1)
        if is_bday(d):
            return d
    return d


def predict_target(now: datetime, is_bday: Callable[[date], bool], cfg: dict[str, Any] | None = None) -> date:
    """予想する日。now は日本時間。cfg は load_control の結果か [target] の中身（無ければ既定 auto・15:30）。
    auto: 営業日の switch_at より前は今日（朝の予想。データは前営業日まで）、switch_at 以降は翌営業日
          （その日の大引けまでのデータで次の営業日を予想する）。休場日は次の営業日。
    「最新データ（相場日）の翌営業日」をファイルを探さずに時計だけで決める（軽い）。"""
    sec = cfg.get("target") if isinstance(cfg, dict) and isinstance(cfg.get("target"), dict) else cfg
    t = normalize_target(sec)
    today = now.date()
    if t["mode"] == "next" or not is_bday(today):
        return _next_bday(today, is_bday)
    if t["mode"] == "today":
        return today
    h, m = (int(x) for x in t["switch_at"].split(":"))
    return _next_bday(today, is_bday) if (now.hour, now.minute) >= (h, m) else today


def judge_day(d: date, today: date, is_bday: Callable[[date], bool]) -> date:
    """答え合わせする日。d がまだ来ていない日（大引け後に翌営業日を表示しているときなど）なら、
    今日以前でいちばん近い営業日に戻す（まだ相場が無い日は答え合わせできないため）。"""
    if d <= today:
        return d
    x = today
    for _ in range(31):
        if is_bday(x):
            return x
        x -= timedelta(days=1)
    return x


def _count(v: Any, default: int) -> int:
    """0〜MAX_COUNT の整数に（読めなければ既定）。"""
    try:
        n = int(str(v).strip().translate(str.maketrans("０１２３４５６７８９", "0123456789")))
    except (TypeError, ValueError):
        return default
    return max(0, min(MAX_COUNT, n))


def pick_counts(cfg: dict[str, Any] | None = None, root: str | Path | None = None) -> dict[str, int]:
    """予想する銘柄数 {"up": 上昇, "down": 下落}。cfg（load_control の結果）が無ければ root から読む。"""
    if cfg is None:
        cfg = load_control(root) if root is not None else {"count": dict(DEFAULTS["count"])}
    c = cfg.get("count") or {}
    return {d: _count(c.get(d), DEFAULTS["count"][d]) for d in ("up", "down")}


def normalize_times(v: Any) -> list[str]:
    """["8:00", "08：15", "25:00"] → ["08:00", "08:15"]（読めない・ありえない時刻は捨てる。並べて重複を除く）。"""
    if isinstance(v, str):
        v = re.split(r"[,、\s]+", v)
    out: set[str] = set()
    for s in v or []:
        m = _HHMM.match(str(s))
        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
            out.add(f"{int(m.group(1)):02d}:{int(m.group(2)):02d}")
    return sorted(out)


def normalize_columns(v: Any, *, judge: bool) -> list[str]:
    """一覧に無い名前・答え合わせだけの列（予想のとき）を除き、重複を除く。空になったら既定。"""
    out: list[str] = []
    for k in v or []:
        k = str(k)
        if k in IMAGE_COLUMNS and k not in out and (judge or not IMAGE_COLUMNS[k][3]):
            out.append(k)
    if not out:
        out = list(DEFAULTS["image"]["judge_columns" if judge else "predict_columns"])
    return out


def image_spec(cfg: dict[str, Any], judged: bool) -> list[tuple[str, str, float, str]]:
    """画像の列の並び: [(名前, 見出し, 幅の比, 寄せ)]。左端の日付・予想を含む。"""
    labels = cfg["image"].get("labels") or {}
    head = [("date", "日付", 1.565, "c"), ("direction", "予想", 1.016, "c")]        # 仕様の 302px・196px
    keys = cfg["image"]["judge_columns" if judged else "predict_columns"]
    return [(k, str(labels.get(k) or lab), w, a) for k, lab, w, a in head] + \
        [(k, str(labels.get(k) or IMAGE_COLUMNS[k][0]), IMAGE_COLUMNS[k][1], IMAGE_COLUMNS[k][2]) for k in keys]


def column_key(judged: bool) -> str:
    return "judge_columns" if judged else "predict_columns"


def edit_columns(root: str | Path, judged: bool, op: str, key: str, other: str = "") -> list[str]:
    """見本の右クリックで列を直す。op: left / right / remove / add（key の右に other）/ replace（key を other に）。
    保存して新しい並びを返す（config/control.local.toml。次に開いたときも同じ）。"""
    cfg = load_control(root)
    ck = column_key(judged)
    cols = list(cfg["image"][ck])
    if key in FIXED_KEYS:
        i = -1
    else:
        i = cols.index(key) if key in cols else -1
    if op == "left" and i > 0:
        cols[i - 1], cols[i] = cols[i], cols[i - 1]
    elif op == "right" and 0 <= i < len(cols) - 1:
        cols[i + 1], cols[i] = cols[i], cols[i + 1]
    elif op == "remove" and i >= 0 and len(cols) > 1:
        cols.pop(i)
    elif op == "add" and other in IMAGE_COLUMNS and other not in cols:
        cols.insert(i + 1, other)
    elif op == "replace" and i >= 0 and other in IMAGE_COLUMNS and other not in cols:
        cols[i] = other
    cols = normalize_columns(cols, judge=judged)
    save_control(root, {"image": {ck: cols}})
    return cols


def rename_column(root: str | Path, key: str, label: str) -> None:
    """列の見出しの名前を変える（空なら元の名前に戻す）。"""
    labels = dict(load_control(root)["image"].get("labels") or {})
    if label.strip():
        labels[key] = label.strip()
    else:
        labels.pop(key, None)
    save_control(root, {"image": {"labels": labels}})


FIXED_KEYS = ("date", "direction")


def _value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    if isinstance(v, dict):                      # インラインの表（[image] labels など。キーは英字）
        return "{ " + ", ".join(f"{k} = {_value(x)}" for k, x in v.items()) + " }" if v else "{}"
    s = str(v)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def save_control(root: str | Path, changes: dict[str, dict[str, Any]], *, replace: tuple[str, ...] = ()) -> Path:
    """config/control.local.toml に、渡した節・項目だけ書く（手で足したほかの項目は残す）。
    replace に入れた節は、渡した中身で丸ごと置きかえる（既定に戻した項目を消すため。空なら節ごと消す）。"""
    path = Path(root) / "config" / LOCAL
    data = _read(path)
    for sec, body in changes.items():
        cur = data.get(sec) if isinstance(data.get(sec), dict) and sec not in replace else {}
        data[sec] = {**cur, **body}
        if not data[sec] and sec in replace:
            data.pop(sec)
    lines = ["# この PC だけの設定（メイン画面の「設定」が書く。git には入れない）。",
             "# config/control.toml の同じ名前の項目を上書きする。中身の説明は control.toml を見る。", ""]
    for sec, body in data.items():
        if not isinstance(body, dict):
            continue
        lines.append(f"[{sec}]")
        for k, v in body.items():
            lines.append(f"{k} = {_value(v)}")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------------------
# 時刻トリガー
# ---------------------------------------------------------------------------
def due_times(times: list[str], now: datetime, fired: set[str], *, grace_min: int = 30) -> list[str]:
    """今の時刻に動かす時刻（もう動かしたもの・grace_min 分より前に過ぎたものは除く。PC が寝ていて
    大きく過ぎたときに後から何度も動かないように）。"""
    out = []
    for t in times:
        h, m = (int(x) for x in t.split(":"))
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if t not in fired and at <= now <= at + timedelta(minutes=grace_min):
            out.append(t)
    return out


def next_time(times: list[str], now: datetime) -> datetime | None:
    """次に時刻トリガーが動く時刻（休場日は見ない。画面とモニターの目安）。"""
    best = None
    for t in times:
        h, m = (int(x) for x in t.split(":"))
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if at <= now:
            at += timedelta(days=1)
        best = at if best is None or at < best else best
    return best


# ---------------------------------------------------------------------------
# 分析の中断（メイン画面の「分析の中断」→ 自動読み込み watch が流している予想・分析も止める）
# ---------------------------------------------------------------------------
STOP_MAX_AGE_SEC = 600


def stop_path(root: str | Path) -> Path:
    return Path(root) / "out" / "monitor" / "stop.request"


def request_stop(root: str | Path, by: str = "gui") -> Path:
    p = stop_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at": datetime.now(JST).isoformat(timespec="seconds"), "by": by}) + "\n",
                 encoding="utf-8")
    return p


def stop_requested(root: str | Path) -> bool:
    """中断の頼みがあるか（古すぎるもの＝10分より前は捨てる）。見るのはファイルがあるかだけなので軽い。"""
    p = stop_path(root)
    try:
        age = time.time() - p.stat().st_mtime
    except OSError:
        return False
    if age > STOP_MAX_AGE_SEC:
        clear_stop(root)
        return False
    return True


def clear_stop(root: str | Path) -> None:
    try:
        stop_path(root).unlink()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 安全な終了（stop_all.bat → stoppred.tools.launcher）。見張り役・メイン画面に「閉じて」と頼む。
# 見るのはファイルがあるかだけ（1秒に1回の stat）なので軽い。
# ---------------------------------------------------------------------------
def quit_path(root: str | Path, tool: str) -> Path:
    return Path(root) / "out" / "monitor" / f"quit_{tool}.request"


def request_quit(root: str | Path, tool: str) -> Path:
    p = quit_path(root, tool)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(datetime.now(JST).isoformat(timespec="seconds") + "\n", encoding="utf-8")
    return p


def quit_requested(root: str | Path, tool: str) -> bool:
    p = quit_path(root, tool)
    try:
        age = time.time() - p.stat().st_mtime
    except OSError:
        return False
    if age > STOP_MAX_AGE_SEC:          # 前の終了で残った古い頼みでは閉じない
        clear_quit(root, tool)
        return False
    return True


def clear_quit(root: str | Path, tool: str) -> None:
    try:
        quit_path(root, tool).unlink()
    except OSError:
        pass


# 2つ目を開こうとしたとき、開いている方を前に出す頼み（KI-15）。開いている画面は quit と同じ1秒ごとの stat で見る。
def raise_path(root: str | Path, tool: str = "gui") -> Path:
    return Path(root) / "out" / "monitor" / f"raise_{tool}.request"


def request_raise(root: str | Path, tool: str = "gui") -> Path:
    p = raise_path(root, tool)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(datetime.now(JST).isoformat(timespec="seconds") + "\n", encoding="utf-8")
    return p


def take_raise(root: str | Path, tool: str = "gui") -> bool:
    """頼みがあれば消して True。"""
    p = raise_path(root, tool)
    try:
        p.unlink()
        return True
    except OSError:
        return False


__all__ = ["DEFAULTS", "TARGET_MODES", "judge_day", "normalize_target", "predict_target", "MAX_COUNT", "pick_counts", "clear_quit", "raise_path", "request_raise", "take_raise", "quit_path", "quit_requested", "request_quit", "FIXED_IMAGE_COLUMNS", "IMAGE_COLUMNS", "OPTION_LABELS", "clear_stop", "config_mtime",
           "column_key", "due_times", "edit_columns", "image_spec", "rename_column", "load_control", "next_time", "normalize_columns", "normalize_times",
           "request_stop", "save_control", "stop_path", "stop_requested"]
