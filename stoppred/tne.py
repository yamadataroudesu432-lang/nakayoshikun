"""T_N_E（3つのツールで共通に使う受け渡しフォルダ）。

決まり（2026-12-13 ユーザー指定）
  デスクトップ/T_N_E/ の下に、ツールごとに「ツール名in」「ツール名out」を置く。
    ・ツールにデータを渡すときは「ツール名in」に置く
    ・ツールのデータを取りに行くときは「ツール名out」を探す
      （抽出ロイド君in・抽出ロイド君out・仲良し君in・仲良し君out・erumein・erumeout）

仲良し君がすること
  取りに行く  T_N_E/抽出ロイド君out/manifest/       … 抽出ロイド君の取得記録。あれば collect はここを抽出ロイド君の出力として読む
              T_N_E/抽出ロイド君out/Raw/<日付>原本・<日付>加工 … 取得記録が無くても、日付フォルダとして読む（前営業日と当日だけ）
              T_N_E/仲良し君in/<日付>/             … ほかのツールが仲良し君に送ったデータ（同じく日付フォルダとして読む）
  置く        T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/
                  予想.csv・予想.json（そのタイプの予想）・使った値.csv（選んだ銘柄の、予想に使った値）
                  使用データ/・使用データ.json（そのタイプが要る入力の写しと元の場所）・メモ.txt（予想した／データ不足／エラー）
              T_N_E/仲良し君out/提供画像/予想画像/<予想日>.png   … 予想の提供スペース画像（erume が取りに来る名前）
              T_N_E/仲良し君out/提供画像/結果画像/<予想日>.png   … 答え合わせの画像
                  どちらにも <予想日>_<予想を作った時刻 HHMM>.png の写しも置く（予想し直したときの前の版が残る）
              stop_next_day 以外のパターンは _<パターン>、上昇と下落を別々にした画像は _上昇 / _下落 が付く

設定（config/control.toml の [tne]。メイン画面の「設定 → 保存先（T_N_E）」で config/control.local.toml に保存）
  enabled = true      … T_N_E のフォルダがあるときだけ使う。無い PC では今までと何も変わらない
  root = ""           … T_N_E の場所。空ならデスクトップの T_N_E（3つのツールで同じ場所にそろえる）
  read_raw・read_in   … 抽出ロイド君out/Raw・仲良し君in の日付フォルダを読むか
  save_types・save_images … 予想タイプ別・提供画像を置くか
  auto_images         … [image] auto が切でも、予想・答え合わせのたびに stop_next_day の画像を書いて T_N_E に置く
                        （erume が朝に読むため。T_N_E が無い PC では何もしない）
  auto_setup          … T_N_E があれば、仲良し君in・仲良し君out など足りないフォルダを起動のたびに1回だけ自動で作る
                        （T_N_E そのものは作らない。抽出ロイド君・erume だけがセット済みの PC でも in/out がそろう）
「セット」（設定画面のボタン・python -m stoppred tne setup）で T_N_E と中のフォルダを作る。
T_N_E がもうあれば、その中に足りないフォルダだけを作る。既存のファイル・フォルダは消さない・上書きしない。

置くのは写し。out/ や data/raw/ の中身は今までどおり残る。同じドライブならハードリンクにするのでディスクは増えない。
T_N_E に置けなくても予想そのものは止めない。T_N_E が無いうちは何もしない（勝手にデスクトップに作らない）。
環境変数: NAKAYOSHI_TNE=0 で使わない（テスト用）。STOPPRED_TNE_ROOT は設定の root が空のときの場所（テスト・一時的な切り替え用）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import date, datetime
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

ROOT_NAME = "T_N_E"
TOOL = "仲良し君"
TOOLS = ("抽出ロイド君", "仲良し君", "erume")
IN_DIR = f"{TOOL}in"
OUT_DIR = f"{TOOL}out"
EXTRACTOR_OUT = "抽出ロイド君out"
RAW = "Raw"
RAW_KINDS = ("原本", "加工")
IMAGES = "提供画像"
PREDICT_IMAGES = "予想画像"
JUDGE_IMAGES = "結果画像"
TYPE_PREFIX = "予想銘柄タイプ"
MAIN_STRATEGY = "stop_next_day"
# 1つのパターンでこれより多いファイルに当たったら写さず、場所の一覧（使用データ.json）だけにする
# （JPX株価_<コード>.json は1日 4,400 ファイルあり、タイプごとに写すと重い）
MAX_COPY_PER_PATTERN = 200

DEFAULTS: dict[str, Any] = {"enabled": True, "root": "", "read_raw": True, "read_in": True,
                            "save_types": True, "save_images": True, "auto_images": True, "auto_setup": True}
_FLAGS = ("enabled", "read_raw", "read_in", "save_types", "save_images", "auto_images", "auto_setup")
_DESKTOPS = ("~/Desktop", "~/OneDrive/Desktop", "~/OneDrive/デスクトップ", "~/デスクトップ")
_BAD = re.compile(r'[\\/:*?"<>|\r\n\t]')
DIR_TEXT = {"up": "上昇", "down": "下落"}


# ---------------------------------------------------------------------------
# 場所と設定
# ---------------------------------------------------------------------------
def _flag(v: Any) -> bool:
    return not (v is False or v is None or str(v).strip().lower() in ("false", "0", "no", "off", ""))


def config(root: str | Path | None = None, *, ctl: dict[str, Any] | None = None) -> dict[str, Any]:
    """[tne] の設定（無い項目は既定）。ctl は control.load_control の戻り（あればそれを使う）。"""
    if ctl is None and root is not None:
        try:
            from stoppred.control import load_control
            ctl = load_control(root)
        except Exception:  # noqa: BLE001
            ctl = {}
    t = dict(DEFAULTS)
    t.update((ctl or {}).get("tne") or {})
    for k in _FLAGS:
        t[k] = _flag(t.get(k))
    t["root"] = str(t.get("root") or "").strip().strip('"')
    return t


def _windows_desktop() -> Path | None:
    import platform
    try:
        from stoppred.tools.setup_env import desktop_dir
        d = desktop_dir(platform.system())
        return Path(d) if d else None
    except Exception:  # noqa: BLE001
        return None


def desktop() -> Path:
    """デスクトップ。T_N_E がある方を優先（抽出ロイド君・erume と同じ候補＋Windows に聞いた場所）。
    どこにも無ければ Windows に聞いた場所（OneDrive に移したデスクトップでも合う）→ 候補で最初にあるもの。"""
    win = _windows_desktop()
    cands = [Path(os.path.expanduser(p)) for p in _DESKTOPS]
    for d in ([win] if win else []) + cands:
        if (d / ROOT_NAME).is_dir():
            return d
    if win is not None and win.is_dir():
        return win
    for d in cands:
        if d.is_dir():
            return d
    return cands[0]


def tne_root(cfg: dict[str, Any] | None) -> Path:
    """T_N_E のルート。設定が空なら（STOPPRED_TNE_ROOT →）デスクトップ/T_N_E。"""
    v = str((cfg or {}).get("root") or "").strip().strip('"')
    if v:
        r = Path(os.path.expandvars(os.path.expanduser(v))).resolve()
        if r.name in {f"{t}{io}" for t in TOOLS for io in ("in", "out")} and r.parent.name == ROOT_NAME:
            return r.parent                        # 中の 抽出ロイド君out などを選んでいる
        return r
    env = os.environ.get("STOPPRED_TNE_ROOT", "")
    if env:
        return Path(os.path.expanduser(env))
    return desktop() / ROOT_NAME


def enabled(cfg: dict[str, Any] | None) -> bool:
    return _flag((cfg or {}).get("enabled", True))


def active(root: str | Path | None, tc: dict[str, Any] | None = None) -> Path | None:
    """使う T_N_E（オンで、フォルダがあるとき）。使わないなら None。"""
    if os.environ.get("NAKAYOSHI_TNE", "") == "0":
        return None
    tc = tc if tc is not None else config(root)
    if not enabled(tc):
        return None
    r = tne_root(tc)
    return r if r.is_dir() else None


def safe_name(s: str) -> str:
    s = _BAD.sub("_", str(s)).strip().strip(".")
    return re.sub(r"\s+", " ", s) or "_"


def type_dir_name(tid: str, title: str) -> str:
    """予想銘柄タイプ1_翌日ストップ高・安（現行 v4）"""
    return safe_name(f"{TYPE_PREFIX}{tid}_{title}")


def _types(root: str | Path) -> list[Any]:
    try:
        from stoppred import ptypes as P
        return list(P.load_catalog(root)["types"])
    except Exception:  # noqa: BLE001
        return []


def layout(base: Path, types: list[tuple[str, str]] | None = None) -> list[Path]:
    """セットで作るフォルダ（親から順）。types は [(id, title)]。"""
    out = [base]
    for t in TOOLS:
        out += [base / f"{t}in", base / f"{t}out"]
    out.append(base / EXTRACTOR_OUT / RAW)
    img = base / OUT_DIR / IMAGES
    out += [img, img / PREDICT_IMAGES, img / JUDGE_IMAGES]
    out += [base / OUT_DIR / type_dir_name(tid, title) for tid, title in types or []]
    return out


def _why(e: OSError) -> str:
    if isinstance(e, PermissionError):
        return "書き込みの権限が無い（OneDrive の同期中・ほかのアプリが使用中・管理者の制限）"
    return f"{type(e).__name__}: {e}"


def setup(root: str | Path, *, tne: str | Path | None = None) -> dict[str, Any]:
    """「セット」。T_N_E と各ツールの in・out、抽出ロイド君out/Raw、仲良し君out の提供画像・予想銘柄タイプごとのフォルダを作る。
    あるものはそのまま（消さない・上書きしない）。同じ名前のファイルがあって作れないものは errors に理由。"""
    cfg = config(root)
    r = Path(os.path.expanduser(str(tne))).resolve() if tne else tne_root(cfg)
    res: dict[str, Any] = {"root": str(r), "root_existed": r.is_dir(), "made": [], "existed": 0, "errors": [],
                           "in": str(r / IN_DIR), "out": str(r / OUT_DIR), "enabled": enabled(cfg)}
    if r.exists() and not r.is_dir():
        res["errors"].append(f"{r} は同じ名前のファイルがあるのでフォルダを作れない（名前を変えるか、設定でほかの場所を選ぶ）")
        return res
    types = [(t.id, t.title) for t in _types(root) if t.group in ("short", "long")]
    for d in layout(r, types):
        if d.is_dir():
            res["existed"] += 1
            continue
        if d.exists():
            res["errors"].append(f"{d} は同じ名前のファイルがあるので作れない（中身は触っていない）")
            continue
        try:
            d.mkdir(parents=True, exist_ok=True)
            res["made"].append(str(d))
        except OSError as e:
            res["errors"].append(f"{d} を作れない: {_why(e)}")
    return res


_ENSURED: dict[str, dict[str, Any]] = {}


def ensure(root: str | Path) -> dict[str, Any] | None:
    """T_N_E があるとき、足りないフォルダ（仲良し君in/out など）だけを自動で作る。プロセスごとに1回だけ。
    T_N_E が無い・オフ・auto_setup が切なら何もしない（None）。T_N_E そのものは作らない。"""
    try:
        tc = config(root)
        base = active(root, tc)
    except Exception:  # noqa: BLE001  設定が読めなくても本体は止めない
        return None
    if base is None or not tc.get("auto_setup", True):
        return None
    key = str(base)
    if key in _ENSURED and (base / IN_DIR).is_dir() and (base / OUT_DIR).is_dir():
        return _ENSURED[key]
    res = setup(root, tne=base)
    _ENSURED[key] = res
    return res


def tool_dirs(base: Path) -> dict[str, Path]:
    """T_N_E の中の受け渡しフォルダ（作らない）。in = 仲良し君が受け取る、out = 仲良し君が渡す。"""
    return {"extractor_out": base / EXTRACTOR_OUT, "in": base / IN_DIR, "out": base / OUT_DIR,
            "erume_in": base / "erumein"}


def setup_lines(res: dict[str, Any]) -> list[str]:
    """setup の結果を画面・CLI 用の文に。"""
    out = [f"T_N_E: {res['root']}（{'もうあったので、足りないフォルダだけ作った' if res['root_existed'] else '新しく作った'}）"]
    out += [f"  ＋ 作った: {d}" for d in res["made"]]
    if res.get("existed"):
        out.append(f"  ✓ もうあった（そのまま）: {res['existed']} 個")
    out += [f"  ✗ {e}" for e in res.get("errors") or []]
    if not res["made"] and not res.get("errors"):
        out.append("  ✓ 必要なフォルダは全部そろっている（何も変えていない）")
    if not res.get("enabled", True):
        out.append("  ※「T_N_E を使う」がオフなので、まだ使いません（設定 → 保存先（T_N_E））")
    return out


# ---------------------------------------------------------------------------
# 取りに行く（抽出ロイド君out・仲良し君in）
# ---------------------------------------------------------------------------
def extractor_out(root: str | Path | None) -> Path | None:
    """T_N_E/抽出ロイド君out（manifest/ があるとき）。無ければ None（今までどおり config の extractor_out）。"""
    r = active(root)
    if r is None:
        return None
    d = r / EXTRACTOR_OUT
    return d if (d / "manifest").is_dir() else None


def is_extractor_out(p: str | Path) -> bool:
    """T_N_E の 抽出ロイド君out か（抽出ロイド君の本体の場所はここからは分からない）。"""
    p = Path(p)
    return p.name == EXTRACTOR_OUT


def read_dirs(root: str | Path, tc: dict[str, Any] | None = None) -> list[Path]:
    """日付フォルダを探す T_N_E の場所（絶対パス）: 抽出ロイド君out/Raw・仲良し君in。T_N_E が無い・オフなら空。"""
    tc = tc if tc is not None else config(root)
    base = active(root, tc)
    if base is None:
        return []
    out = []
    if tc["read_raw"]:
        out.append(base / EXTRACTOR_OUT / RAW)
    if tc["read_in"]:
        out.append(base / IN_DIR)
    return [p for p in out if p.is_dir()]


def raw_day_dirs(base: Path, d: date) -> dict[str, Path]:
    """抽出ロイド君out/Raw/<日付>原本・<日付>加工 の場所（作らない）。"""
    raw = Path(base) / EXTRACTOR_OUT / RAW
    return {k: raw / f"{d.isoformat()}{k}" for k in RAW_KINDS}


# ---------------------------------------------------------------------------
# 置く
# ---------------------------------------------------------------------------
def _same(a: Path, b: Path) -> bool:
    try:
        if os.path.samefile(a, b):
            return True
        if a.stat().st_size != b.stat().st_size:
            return False
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def place(src: Path, dst: Path, *, overwrite: bool = True) -> Path | None:
    """src を dst に置く。overwrite なら同名を置きかえる（画像は新しい方が正しい）。"""
    src, dst = Path(src), Path(dst)
    if not src.is_file():
        return None
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if _same(src, dst):
            return dst
        if not overwrite:
            n = 2
            while dst.with_name(f"{dst.stem}_{n}{dst.suffix}").exists():
                n += 1
            dst = dst.with_name(f"{dst.stem}_{n}{dst.suffix}")
    tmp = dst.with_name(dst.name + ".tmp")
    try:
        if tmp.exists():
            tmp.unlink()
        os.link(src, tmp)
    except OSError:
        shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return dst


def stamp_of(generated_at: str | None, target_date: str | None) -> str:
    """予想の日時: <予想日>_<予想を作った時刻 HHMM>。時刻が読めなければ予想日だけ。"""
    td = str(target_date or "")[:10]
    hm = ""
    try:
        if generated_at:
            hm = datetime.fromisoformat(str(generated_at)).strftime("%H%M")
    except ValueError:
        hm = ""
    if not td:
        try:
            td = datetime.fromisoformat(str(generated_at)).date().isoformat()
        except (TypeError, ValueError):
            td = date.today().isoformat()
    return f"{td}_{hm}" if hm else td


def image_name(target_date: str, strategy: str, src_name: str, *, stamp: str = "") -> str:
    """<予想日>.png（stamp を渡せば <予想日>_<HHMM>.png）。stop_next_day 以外は _<パターン>、
    上昇・下落を分けた画像は _上昇 / _下落 を付ける。"""
    name = str(stamp or target_date or "日付なし")
    if strategy and strategy != MAIN_STRATEGY:
        name += f"_{strategy}"
    stem = Path(src_name).stem
    for d, text in DIR_TEXT.items():
        if stem.endswith(f"_{d}"):
            name += f"_{text}"
    return safe_name(name) + ".png"


def save_images(root: str | Path, paths: list[Path], *, kind: str, target_date: str, strategy: str,
                generated_at: str | None = None) -> list[Path]:
    """提供スペースの画像を T_N_E/仲良し君out/提供画像/予想画像（答え合わせは結果画像）に置く。
    <予想日>.png（erume が読む名前。同じ日に予想し直したら新しい方）と、generated_at（予想を作った時刻。
    結果画像も予想の時刻）が分かれば <予想日>_<HHMM>.png にも。T_N_E が無い・オフなら何もしない。"""
    tc = config(root)
    r = active(root, tc)
    if r is None or not paths or not tc["save_images"]:
        return []
    d = r / OUT_DIR / IMAGES / (JUDGE_IMAGES if kind == "judge" else PREDICT_IMAGES)
    stamp = stamp_of(generated_at, target_date) if generated_at else ""
    out = []
    for p in paths:
        names = [image_name(target_date, strategy, Path(p).name)]
        if stamp and stamp != str(target_date)[:10]:
            names.append(image_name(target_date, strategy, Path(p).name, stamp=stamp))
        for n in names:
            q = place(Path(p), d / n)
            if q:
                out.append(q)
    return out


def _patterns_for(item: Any, sources: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """タイプが要るデータ → (名前, ファイル名のパターン)。表（table）は config/sources.toml の同じ論理名のパターン。
    features（予想の入力）は必須の入力ぜんぶ。"""
    out = []
    for need in list(getattr(item, "needs", None) or []):
        kind = need.get("kind")
        label = str(need.get("label") or need.get("table") or need.get("source") or "")
        if kind == "file":
            out.append((label, [str(x) for x in need.get("patterns") or []]))
        elif kind == "table":
            table = str(need.get("table") or "")
            if table == "features":
                for name, s in sources.items():
                    if isinstance(s, dict) and s.get("required"):
                        out.append((name, [str(x) for x in s.get("patterns") or []]))
            elif isinstance(sources.get(table), dict):
                out.append((label, [str(x) for x in sources[table].get("patterns") or []]))
    return out


def _sources(root: str | Path) -> dict[str, Any]:
    try:
        import tomllib
        with open(Path(root) / "config" / "sources.toml", "rb") as f:
            return tomllib.load(f)
    except Exception:  # noqa: BLE001
        return {}


STATUS_TEXT = {"ok": "予想した", "skipped": "今日はもう流した（前の予想のまま）", "no_data": "データ不足", "error": "エラー"}
PICK_COLS = ["direction", "rank", "code", "name", "score", "entry_px", "target_px", "settle_date", "why", "also"]
PICK_HEAD = ["方向", "順位", "コード", "銘柄名", "点数", "基準値段", "目標値段", "決済日", "理由", "同じ日に選んだ別のタイプ"]


def _write_text(path: Path, text: str, encoding: str) -> Path:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)
    return path


def save_types(root: str | Path, res: Any, raw_dir: str | Path | None) -> list[Path]:
    """予想タイプごとに T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/ に置く。
      予想したタイプ: 予想.csv・予想.json・使った値.csv（選んだ銘柄の、予想に使った値）・
                      使用データ/・使用データ.json（そのタイプが要る入力。多すぎる種類は場所だけ）・メモ.txt
      データ不足・エラーのタイプ: メモ.txt だけ（なぜ予想が無いか）。オフのタイプは書かない。"""
    tc = config(root)
    r = active(root, tc)
    if r is None or not tc["save_types"]:
        return []
    import pandas as pd
    from stoppred.core.io_utils import write_csv
    items = {t.id: t for t in _types(root)}
    sources = _sources(root)
    raw = Path(raw_dir) if raw_dir else None
    files = sorted(p for p in raw.iterdir() if p.is_file()) if raw and raw.is_dir() else []
    used_values = getattr(res, "used", None) or {}
    written: list[Path] = []
    for row in getattr(res, "rows", []) or []:
        status = row.get("status")
        if status not in STATUS_TEXT:
            continue
        tid = str(row.get("id"))
        item = items.get(tid)
        title = str(row.get("title") or (item.title if item else ""))
        d = r / OUT_DIR / type_dir_name(tid, title) / str(res.target_date)
        d.mkdir(parents=True, exist_ok=True)
        memo = [f"予想タイプ: {tid} {title}", f"予想日: {res.target_date}",
                f"結果: {STATUS_TEXT[status]}（{row.get('n', 0)} 銘柄）"]
        if row.get("note"):
            memo.append(f"メモ: {row['note']}")
        if row.get("missing"):
            memo.append("足りないデータ: " + "・".join(map(str, row["missing"])))
        memo.append(f"入力フォルダ: {raw}" if raw else "入力フォルダ: （なし）")
        memo.append("書いた時刻: " + datetime.now().isoformat(timespec="seconds"))
        written.append(_write_text(d / "メモ.txt", "\n".join(memo) + "\n", "utf-8-sig"))
        if status not in ("ok", "skipped"):
            continue
        picks = row.get("picks") or []
        df = pd.DataFrame([[DIR_TEXT.get(p.get("direction"), p.get("direction")) if c == "direction" else p.get(c)
                            for c in PICK_COLS] for p in picks], columns=PICK_HEAD)
        written.append(write_csv(df, d / "予想.csv") or d / "予想.csv")
        body = {"target_date": res.target_date, "trade_date": getattr(res, "trade_date", ""), "type": row}
        written.append(_write_text(d / "予想.json", json.dumps(body, ensure_ascii=False, indent=1, default=str), "utf-8"))
        u = used_values.get(tid)
        if u is not None and len(u):
            written.append(write_csv(u, d / "使った値.csv") or d / "使った値.csv")
        # 使ったデータ
        used: list[dict[str, Any]] = []
        if item is not None and files:
            data_dir = d / "使用データ"
            for label, pats in _patterns_for(item, sources):
                for pat in pats:
                    hit = [f for f in files if fnmatch(f.name, pat)]
                    if not hit:
                        continue
                    copy = len(hit) <= MAX_COPY_PER_PATTERN
                    for f in hit:
                        q = place(f, data_dir / f.name) if copy else None
                        used.append({"データ": label, "ファイル": f.name, "元の場所": str(f),
                                     "置いた場所": str(q) if q else "", "写していない理由": "" if copy else
                                     f"同じ種類が {len(hit)} ファイルあるので写さず場所だけ残した"})
                    break                                       # sources と同じく、最初に当たったパターンを使う
        if item is not None:
            for need in item.needs:
                if need.get("kind") == "days":
                    used.append({"データ": str(need.get("label") or need.get("source")),
                                 "ファイル": "", "元の場所": "data/store/nakayoshi.sqlite（貯めたデータ）",
                                 "置いた場所": "", "写していない理由": "データベースに貯めた日足・指標を使う"})
        written.append(_write_text(d / "使用データ.json",
                                   json.dumps({"input_dir": str(raw) if raw else "", "files": used},
                                              ensure_ascii=False, indent=1), "utf-8"))
    return written


# ---------------------------------------------------------------------------
# 表示
# ---------------------------------------------------------------------------
def describe(root: str | Path) -> list[str]:
    """今の設定と場所（画面と CLI の表示用）。"""
    tc = config(root)
    base = tne_root(tc)
    on = active(root, tc) is not None
    lines = [f"T_N_E の場所: {base}" + ("（設定で指定）" if tc["root"] else "（既定: デスクトップ/T_N_E）"),
             "  " + ("✓ ある" if base.is_dir() else "－ まだ無い（設定 → 保存先（T_N_E）の「セット」か python -m stoppred tne setup で作る）")]
    if not tc["enabled"]:
        lines.append("  － 設定で T_N_E を使わないことになっている（読みも書きもしない）")
    elif base.is_dir():
        lines.append("  使う: " + ("はい" if on else "いいえ"))
    ex = extractor_out(root)
    lines.append(f"  取りに行く（取得記録）: {base / EXTRACTOR_OUT / 'manifest'}"
                 + ("" if ex else "（まだ無い。今までどおり config/collect.toml の extractor_out を読む）"))
    lines.append(f"  取りに行く（日付フォルダ）: {base / EXTRACTOR_OUT / RAW}{os.sep}<日付>原本・<日付>加工"
                 + ("" if tc["read_raw"] else "（オフ）"))
    lines.append(f"  取りに行く（日付フォルダ）: {base / IN_DIR}" + ("" if tc["read_in"] else "（オフ）"))
    lines.append(f"  予想タイプ別: {base / OUT_DIR}{os.sep}{TYPE_PREFIX}<番号>_<名前>{os.sep}<予想日>"
                 + ("" if tc["save_types"] else "（オフ）"))
    img = base / OUT_DIR / IMAGES
    for title, sub in (("予想画像", PREDICT_IMAGES), ("結果画像", JUDGE_IMAGES)):
        lines.append(f"  {title}: {img / sub}{os.sep}<予想日>.png・<予想日>_<予想の時刻>.png"
                     + ("" if tc["save_images"] else "（オフ）"))
    lines.append("  画像を自動で書く（翌日ストップ・erume 用）: "
                 + ("はい" if tc["auto_images"] and tc["save_images"] else "いいえ（「画像を書き出す」を押したときだけ）"))
    return lines


__all__ = ["DEFAULTS", "active", "config", "describe", "desktop", "enabled", "ensure", "extractor_out", "tool_dirs", "image_name",
           "is_extractor_out", "layout", "place", "raw_day_dirs", "read_dirs", "safe_name", "save_images",
           "save_types", "setup", "setup_lines", "stamp_of", "tne_root", "type_dir_name"]
