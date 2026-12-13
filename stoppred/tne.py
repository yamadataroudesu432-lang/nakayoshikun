"""T_N_E（3つのツールで共通に使う受け渡しフォルダ）。

決まり（2026-12-13 ユーザー指定）
  デスクトップ/T_N_E/ の下に、ツールごとに「ツール名in」「ツール名out」を置く。
    ・ツールにデータを渡すときは「ツール名in」に置く
    ・ツールのデータを取りに行くときは「ツール名out」を探す

仲良し君がすること
  取りに行く  T_N_E/抽出ロイド君out/   … 抽出ロイド君が Raw/<日付>原本・Raw/<日付>加工 と manifest/（取得記録）を置く。
                                          manifest/ があれば collect はここを抽出ロイド君の出力として読む
  置く        T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/   … そのタイプの予想と、予想に使ったデータ
              T_N_E/仲良し君out/提供画像/予想画像/<予想日>.png         … 予想の提供スペース画像
              T_N_E/仲良し君out/提供画像/結果画像/<予想日>.png         … 答え合わせの画像
  （パターンが stop_next_day 以外・上昇と下落を別々にした画像は <予想日>_<パターン>_<上昇|下落>.png）

設定（config/control.toml の [tne]。メイン画面の「設定 → T_N_E」で config/control.local.toml に保存）
  enabled = true   … T_N_E のフォルダがあるときだけ使う。無い PC では今までと何も変わらない
  root = ""        … T_N_E の場所。空ならデスクトップの T_N_E（3つのツールで同じ場所にそろえる）
「セット」（設定画面のボタン・python -m stoppred tne setup）で T_N_E と仲良し君のフォルダを作る。
T_N_E がもうあれば、その中に足りないフォルダだけを作る。

置くのは写し。out/ や data/raw/ の中身は今までどおり残る。同じドライブならハードリンクにするのでディスクは増えない。
T_N_E に置けなくても予想そのものは止めない。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

ROOT_NAME = "T_N_E"
TOOL = "仲良し君"
IN_DIR = f"{TOOL}in"
OUT_DIR = f"{TOOL}out"
EXTRACTOR_OUT = "抽出ロイド君out"
IMAGES = "提供画像"
PREDICT_IMAGES = "予想画像"
JUDGE_IMAGES = "結果画像"
TYPE_PREFIX = "予想銘柄タイプ"
MAIN_STRATEGY = "stop_next_day"
# 1つのパターンでこれより多いファイルに当たったら写さず、場所の一覧（使用データ.json）だけにする
# （JPX株価_<コード>.json は1日 4,400 ファイルあり、タイプごとに写すと重い）
MAX_COPY_PER_PATTERN = 200

_DESKTOPS = ("~/Desktop", "~/OneDrive/Desktop", "~/OneDrive/デスクトップ", "~/デスクトップ")
_BAD = re.compile(r'[\\/:*?"<>|\r\n\t]')
DIR_TEXT = {"up": "上昇", "down": "下落"}


# ---------------------------------------------------------------------------
# 場所と設定
# ---------------------------------------------------------------------------
def config(root: str | Path | None) -> dict[str, Any]:
    if root is None:
        return {}
    try:
        from stoppred.control import load_control
        return dict(load_control(root).get("tne") or {})
    except Exception:  # noqa: BLE001
        return {}


def desktop() -> Path:
    cands = [Path(os.path.expanduser(p)) for p in _DESKTOPS]
    for d in cands:
        if (d / ROOT_NAME).is_dir():
            return d
    for d in cands:
        if d.is_dir():
            return d
    return cands[0]


def tne_root(cfg: dict[str, Any]) -> Path:
    v = str(cfg.get("root") or "").strip().strip('"')
    if v:
        return Path(os.path.expanduser(v)).resolve()
    return desktop() / ROOT_NAME


def enabled(cfg: dict[str, Any]) -> bool:
    v = cfg.get("enabled", True)
    return not (v is False or str(v).lower() in ("false", "0", "no", "off"))


def active(root: str | Path | None) -> Path | None:
    """使う T_N_E（オンで、フォルダがあるとき）。使わないなら None。"""
    if os.environ.get("NAKAYOSHI_TNE", "") == "0":
        return None
    cfg = config(root)
    if not enabled(cfg):
        return None
    r = tne_root(cfg)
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


def setup(root: str | Path, *, tne: str | Path | None = None) -> dict[str, Any]:
    """「セット」。T_N_E と 仲良し君in・仲良し君out（提供画像/予想画像・結果画像・予想銘柄タイプごと）を作る。"""
    cfg = config(root)
    r = Path(os.path.expanduser(str(tne))).resolve() if tne else tne_root(cfg)
    existed = r.is_dir()
    out = r / OUT_DIR
    want = [r, r / IN_DIR, out, out / IMAGES / PREDICT_IMAGES, out / IMAGES / JUDGE_IMAGES]
    want += [out / type_dir_name(t.id, t.title) for t in _types(root) if t.group in ("short", "long")]
    made = []
    for d in want:
        if not d.is_dir():
            d.mkdir(parents=True, exist_ok=True)
            made.append(str(d))
    return {"root": str(r), "root_existed": existed, "made": made, "in": str(r / IN_DIR), "out": str(out),
            "enabled": enabled(cfg)}


# ---------------------------------------------------------------------------
# 取りに行く（抽出ロイド君out）
# ---------------------------------------------------------------------------
def extractor_out(root: str | Path | None) -> Path | None:
    """T_N_E/抽出ロイド君out（manifest/ があるとき）。無ければ None（今までどおり config の extractor_out）。"""
    r = active(root)
    if r is None:
        return None
    d = r / EXTRACTOR_OUT
    return d if (d / "manifest").is_dir() else None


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


def image_name(target_date: str, strategy: str, src_name: str) -> str:
    """<予想日>.png。stop_next_day 以外は _<パターン>、上昇・下落を分けた画像は _上昇 / _下落 を付ける。"""
    name = str(target_date or "日付なし")
    if strategy and strategy != MAIN_STRATEGY:
        name += f"_{strategy}"
    stem = Path(src_name).stem
    for d, text in DIR_TEXT.items():
        if stem.endswith(f"_{d}"):
            name += f"_{text}"
    return safe_name(name) + ".png"


def save_images(root: str | Path, paths: list[Path], *, kind: str, target_date: str, strategy: str) -> list[Path]:
    """提供スペースの画像を T_N_E/仲良し君out/提供画像/予想画像（答え合わせは結果画像）に置く。"""
    r = active(root)
    if r is None or not paths:
        return []
    d = r / OUT_DIR / IMAGES / (JUDGE_IMAGES if kind == "judge" else PREDICT_IMAGES)
    out = []
    for p in paths:
        q = place(Path(p), d / image_name(target_date, strategy, Path(p).name))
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


def save_types(root: str | Path, res: Any, raw_dir: str | Path | None) -> list[Path]:
    """予想タイプごとに T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/ に、
    そのタイプの予想（予想.csv・予想.json）と予想に使ったデータ（入力フォルダから、そのタイプが要るファイル）を置く。"""
    r = active(root)
    if r is None:
        return []
    items = {t.id: t for t in _types(root)}
    sources = _sources(root)
    raw = Path(raw_dir) if raw_dir else None
    files = sorted(p for p in raw.iterdir() if p.is_file()) if raw and raw.is_dir() else []
    written: list[Path] = []
    for row in getattr(res, "rows", []) or []:
        if row.get("status") not in ("ok", "skipped"):
            continue
        item = items.get(str(row.get("id")))
        title = str(row.get("title") or (item.title if item else ""))
        d = r / OUT_DIR / type_dir_name(str(row.get("id")), title) / str(res.target_date)
        d.mkdir(parents=True, exist_ok=True)
        picks = row.get("picks") or []
        cols = ["direction", "rank", "code", "name", "score", "entry_px", "target_px", "settle_date", "why", "also"]
        head = ["方向", "順位", "コード", "銘柄名", "点数", "基準値段", "目標値段", "決済日", "理由", "同じ日に選んだ別のタイプ"]
        lines = [",".join(head)]
        for p in picks:
            vals = [DIR_TEXT.get(p.get("direction"), p.get("direction")) if c == "direction" else p.get(c) for c in cols]
            lines.append(",".join('"' + str("" if v is None else v).replace('"', '""') + '"' for v in vals))
        csv = d / "予想.csv"
        csv.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        body = {"target_date": res.target_date, "trade_date": getattr(res, "trade_date", ""), "type": row}
        js = d / "予想.json"
        js.write_text(json.dumps(body, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        written += [csv, js]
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
        uj = d / "使用データ.json"
        uj.write_text(json.dumps({"input_dir": str(raw) if raw else "", "files": used}, ensure_ascii=False, indent=1),
                      encoding="utf-8")
        written.append(uj)
    return written


__all__ = ["active", "setup", "extractor_out", "save_images", "save_types", "image_name", "type_dir_name",
           "tne_root", "config"]
