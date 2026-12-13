"""T_N_E フォルダ（ツールどうしの受け渡しの置き場）の場所・フォルダ作成・書き出し。

決まり（ユーザー指定 2026-12-13）:
  - ルートの既定は デスクトップ/T_N_E（デスクトップの場所は Windows に聞く。OneDrive に移したデスクトップでも合う）。
    設定（config/control.toml [tne] root）で変えられる。
  - 各ツールにデータを送るときは「ツール名in」に置き、データを取りに行くときは「ツール名out」を探す:
      抽出ロイド君in・抽出ロイド君out・仲良し君in・仲良し君out・erumein・erumeout
  - 仲良し君が取りに行く場所: 抽出ロイド君out/Raw/<日付>原本（抽出したまま）・<日付>加工（output の Excel）と 仲良し君in
  - 仲良し君の保存先:
      仲良し君out/予想銘柄タイプ<タイプ>/<予想日>/   … 予想タイプ別に、予想と予想で使った値
      仲良し君out/提供画像/予想画像/<予想の日時>.png
      仲良し君out/提供画像/結果画像/<予想の日時>.png
      （1枚にまとめた画像は erume が読む <予想日>.png にも。erume は 予想画像・結果画像/<日付>.png を見に来る）

軽さ:
  - 書くとき・読むときに T_N_E があるかを1回見るだけ。無ければ何もしない（勝手にデスクトップに作らない）。
    T_N_E があれば、足りないフォルダだけ作る（mkdir exist_ok）。
  - フォルダ作成（セット）は既存のファイル・フォルダを消さない・上書きしない。
  - ここは tomllib と標準ライブラリだけ（pandas は書き出す関数の中でだけ読む）。
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT_NAME = "T_N_E"
TOOLS = ("抽出ロイド君", "仲良し君", "erume")
EXTRACTOR_RAW = ("抽出ロイド君out", "Raw")
NAKAYOSHI_IN = "仲良し君in"
NAKAYOSHI_OUT = "仲良し君out"
IMAGES = (NAKAYOSHI_OUT, "提供画像")
IMG_PREDICT = "予想画像"
IMG_JUDGE = "結果画像"
TYPE_PREFIX = "予想銘柄タイプ"
RAW_KINDS = ("原本", "加工")

DEFAULTS: dict[str, Any] = {"enabled": True, "root": "", "read_raw": True, "read_in": True,
                            "save_types": True, "save_images": True}
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def config(cfg: dict[str, Any] | None = None, root: str | Path | None = None) -> dict[str, Any]:
    """[tne] の設定（無い項目は既定）。cfg は control.load_control の戻り。"""
    if cfg is None and root is not None:
        from stoppred.control import load_control
        cfg = load_control(root)
    t = dict(DEFAULTS)
    t.update((cfg or {}).get("tne") or {})
    for k in ("enabled", "read_raw", "read_in", "save_types", "save_images"):
        t[k] = bool(t.get(k))
    t["root"] = str(t.get("root") or "").strip()
    return t


def desktop() -> Path:
    """デスクトップの実際の場所（Windows は Windows に聞く）。分からなければ ホーム/Desktop。"""
    import platform
    try:
        from stoppred.tools.setup_env import desktop_dir
        d = desktop_dir(platform.system())
        if d:
            return Path(d)
    except Exception:  # noqa: BLE001
        pass
    home = Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or Path.home())
    for rel in ("OneDrive/Desktop", "OneDrive/デスクトップ", "Desktop", "デスクトップ"):
        if (home / rel).is_dir():
            return home / rel
    return home / "Desktop"


def root_dir(tc: dict[str, Any]) -> Path:
    """T_N_E のルート。設定が空なら デスクトップ/T_N_E。"""
    r = tc.get("root") or os.environ.get("STOPPRED_TNE_ROOT", "")     # 環境変数はテスト・一時的な切り替え用
    if r:
        return Path(os.path.expandvars(os.path.expanduser(r)))
    return desktop() / ROOT_NAME


def safe_name(s: str) -> str:
    """Windows のフォルダ名に使えない文字を全角にする・末尾の点と空白を取る。"""
    table = {"\\": "＼", "/": "／", ":": "：", "*": "＊", "?": "？", '"': "”", "<": "＜", ">": "＞", "|": "｜"}
    out = "".join(table.get(c, c) for c in str(s))
    out = _BAD.sub("", out).strip().rstrip(". ")
    return out or "_"


def type_folder_name(type_id: str, title: str) -> str:
    """予想銘柄タイプ01_翌日ストップ高・安（現行 v4）。番号は並び順がそろうように2桁に。"""
    m = re.fullmatch(r"([A-Za-z]*)(\d+)", str(type_id))
    tid = f"{m.group(1)}{int(m.group(2)):02d}" if m else str(type_id)
    return safe_name(f"{TYPE_PREFIX}{tid}_{title}")


def layout(base: Path, types: list[tuple[str, str]] | None = None) -> list[Path]:
    """セットで作るフォルダ（親から順）。types は [(id, title)]。"""
    out = [base]
    for t in TOOLS:
        out += [base / f"{t}in", base / f"{t}out"]
    out.append(base.joinpath(*EXTRACTOR_RAW))
    img = base.joinpath(*IMAGES)
    out += [img, img / IMG_PREDICT, img / IMG_JUDGE]
    for tid, title in types or []:
        out.append(base / NAKAYOSHI_OUT / type_folder_name(tid, title))
    return out


def catalog_types(root: str | Path) -> list[tuple[str, str]]:
    try:
        from stoppred.ptypes import load_catalog
        return [(x.id, x.title) for x in load_catalog(root)["types"]]
    except Exception:  # noqa: BLE001
        return []


@dataclass
class SetResult:
    base: Path
    created: list[Path] = field(default_factory=list)
    existed: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    base_existed: bool = False

    @property
    def ok(self) -> bool:
        return not self.errors

    def lines(self) -> list[str]:
        out = [f"T_N_E: {self.base}" + ("（もうあったので、足りないフォルダだけ作った）" if self.base_existed
                                         else "（新しく作った）" if self.created else "")]
        for p in self.created:
            out.append(f"  ＋ 作った: {_rel(p, self.base)}")
        if self.existed:
            out.append(f"  ✓ もうあった（そのまま）: {len(self.existed)} 個")
        for e in self.errors:
            out.append(f"  ✗ {e}")
        if not self.created and not self.errors:
            out.append("  ✓ 必要なフォルダは全部そろっている（何も変えていない）")
        return out


def _rel(p: Path, base: Path) -> str:
    try:
        r = p.relative_to(base)
        return str(r) if str(r) != "." else str(base)
    except ValueError:
        return str(p)


def setup_folders(root: str | Path, tc: dict[str, Any] | None = None, *, base: Path | None = None) -> SetResult:
    """「セット」: T_N_E と中のフォルダを作る。あるものはそのまま（消さない・上書きしない）。"""
    tc = tc or config(root=root)
    base = Path(base) if base else root_dir(tc)
    res = SetResult(base, base_existed=base.is_dir())
    if base.exists() and not base.is_dir():
        res.errors.append(f"{base} は同じ名前のファイルがあるのでフォルダを作れない（名前を変えるか、設定でほかの場所を選ぶ）")
        return res
    for p in layout(base, catalog_types(root)):
        if p.is_dir():
            res.existed.append(p)
            continue
        if p.exists():
            res.errors.append(f"{_rel(p, base)} は同じ名前のファイルがあるので作れない（中身は触っていない）")
            continue
        try:
            p.mkdir(parents=False, exist_ok=True)
            res.created.append(p)
        except FileNotFoundError:
            try:
                p.mkdir(parents=True, exist_ok=True)
                res.created.append(p)
            except OSError as e:
                res.errors.append(f"{_rel(p, base)} を作れない: {_why(e)}")
        except OSError as e:
            res.errors.append(f"{_rel(p, base)} を作れない: {_why(e)}")
    return res


def _why(e: OSError) -> str:
    if isinstance(e, PermissionError):
        return "書き込みの権限が無い（OneDrive の同期中・ほかのアプリが使用中・管理者の制限）"
    return f"{type(e).__name__}: {e}"


def active_root(root: str | Path, tc: dict[str, Any] | None = None) -> Path | None:
    """使える T_N_E（設定でオン かつ フォルダがある）。無ければ None（そのときは何もしない）。"""
    tc = tc or config(root=root)
    if not tc["enabled"]:
        return None
    base = root_dir(tc)
    return base if base.is_dir() else None


# ---------------------------------------------------------------------------
# 取りに行く場所（抽出ロイド君out/Raw の <日付>原本・<日付>加工、仲良し君in）
# ---------------------------------------------------------------------------
def read_dirs(root: str | Path, tc: dict[str, Any] | None = None) -> list[Path]:
    """日付フォルダを探す T_N_E の場所（絶対パス）。T_N_E が無い・オフなら空。"""
    tc = tc or config(root=root)
    base = active_root(root, tc)
    if base is None:
        return []
    out = []
    if tc["read_raw"]:
        out.append(base.joinpath(*EXTRACTOR_RAW))
    if tc["read_in"]:
        out.append(base / NAKAYOSHI_IN)
    return [p for p in out if p.is_dir()]


def raw_day_dirs(base: Path, d: date) -> dict[str, Path]:
    """抽出ロイド君out/Raw/<日付>原本・<日付>加工 の場所（作らない）。"""
    raw = base.joinpath(*EXTRACTOR_RAW)
    return {k: raw / f"{d.isoformat()}{k}" for k in RAW_KINDS}


# ---------------------------------------------------------------------------
# 保存（予想タイプ別・提供画像）
# ---------------------------------------------------------------------------
def stamp_of(generated_at: str | None, target_date: str | None) -> str:
    """画像の名前（予想の日時）: <予想日>_<予想を作った時刻 HHMM>。時刻が読めなければ予想日だけ。"""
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


def copy_images(root: str | Path, paths: list[Path], *, kind: str, stamp: str,
                tc: dict[str, Any] | None = None) -> tuple[list[Path], str]:
    """提供画像を 仲良し君out/提供画像/予想画像|結果画像/<予想の日時>[ _上昇|_下落].png に写す。
    上昇と下落を1枚にした画像は、erume が読む <予想日>.png にも写す（erume の scripts/lib/tne.py は
    T_N_E/仲良し君out/提供画像/予想画像・結果画像/<YYYY-MM-DD>.png を探す。2026-12-13 確認）。同じ日に予想し直したら新しい方。
    (写したもの, 理由)。T_N_E が無い・オフなら何もしない。"""
    tc = tc or config(root=root)
    if not tc["save_images"]:
        return [], ""
    base = active_root(root, tc)
    if base is None:
        return [], ""
    dest = base.joinpath(*IMAGES) / (IMG_JUDGE if kind == "judge" else IMG_PREDICT)
    out = []
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for p in paths:
            p = Path(p)
            suffix = "_上昇" if p.stem.endswith("_up") else "_下落" if p.stem.endswith("_down") else ""
            names = [f"{safe_name(stamp)}{suffix}.png"]
            day = stamp[:10]
            if not suffix and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and day != stamp:
                names.append(f"{day}.png")    # erume が読む名前（<日付>.png。scripts/lib/tne.py predictor_image）
            for n in names:
                dst = dest / n
                tmp = dst.with_name(dst.name + ".tmp")
                shutil.copyfile(p, tmp)
                os.replace(tmp, dst)
                out.append(dst)
    except OSError as e:
        return out, f"T_N_E に画像を写せなかった（{dest}）: {_why(e)}"
    return out, ""


def save_type_day(root: str | Path, *, target_date: str, rows: list[dict[str, Any]], used: dict[str, Any],
                  raw_dir: Path | None, catalog_items: dict[str, Any] | None = None,
                  tc: dict[str, Any] | None = None) -> tuple[list[Path], str]:
    """予想タイプ別に 仲良し君out/予想銘柄タイプ<タイプ>/<予想日>/ へ書く。
      予想.csv          … そのタイプの予想（方向・順位・コード・銘柄名・点数・基準値段・目標値段・決済日・理由）
      使った値.csv       … 選んだ銘柄について、予想に使った値（特徴量・長期の指標の行）
      入力ファイル一覧.csv … その日の入力フォルダのファイル（名前・大きさ・更新時刻・場所。中身は data/raw に残っている）
      メモ.txt          … 結果（予想した・データ不足・エラー）と注意書き
    rows は runner の RunResult.rows。used は {タイプの id: DataFrame}。(書いたフォルダ, 理由)。"""
    tc = tc or config(root=root)
    if not tc["save_types"]:
        return [], ""
    base = active_root(root, tc)
    if base is None:
        return [], ""
    import pandas as pd
    from stoppred.core.io_utils import write_csv
    files = _raw_listing(raw_dir)
    written: list[Path] = []
    try:
        for r in rows:
            if r.get("status") not in ("ok", "no_data", "error"):
                continue                     # オフ・今日はもう流した長期は書かない
            d = base / NAKAYOSHI_OUT / type_folder_name(r["id"], r.get("title", "")) / target_date
            d.mkdir(parents=True, exist_ok=True)
            picks = pd.DataFrame([{
                "方向": {"up": "上昇", "down": "下落", "flat": "横ばい"}.get(p.get("direction"), p.get("direction")),
                "順位": p.get("rank"), "コード": p.get("code"), "銘柄名": p.get("name"), "点数": p.get("score"),
                "基準値段": p.get("entry_px"), "目標値段": p.get("target_px"), "決済日": p.get("settle_date"),
                "理由": p.get("why"), "同じ日に選んだ別のタイプ": p.get("also")} for p in r.get("picks") or []],
                columns=["方向", "順位", "コード", "銘柄名", "点数", "基準値段", "目標値段", "決済日", "理由",
                         "同じ日に選んだ別のタイプ"])
            write_csv(picks, d / "予想.csv")
            u = used.get(r["id"])
            if u is not None and len(u):
                write_csv(u, d / "使った値.csv")
            write_csv(files, d / "入力ファイル一覧.csv")
            status = {"ok": "予想した", "no_data": "データ不足", "error": "エラー"}[r["status"]]
            memo = [f"予想タイプ: {r['id']} {r.get('title', '')}", f"予想日: {target_date}", f"結果: {status}（{r.get('n', 0)} 銘柄）"]
            if r.get("note"):
                memo.append(f"メモ: {r['note']}")
            if r.get("missing"):
                memo.append("足りないデータ: " + "・".join(map(str, r["missing"])))
            memo.append(f"入力フォルダ: {raw_dir}" if raw_dir else "入力フォルダ: （なし）")
            memo.append("書いた時刻: " + datetime.now().isoformat(timespec="seconds"))
            tmp = d / "メモ.txt.tmp"
            tmp.write_text("\n".join(memo) + "\n", encoding="utf-8-sig")
            os.replace(tmp, d / "メモ.txt")
            written.append(d)
    except OSError as e:
        return written, f"T_N_E に予想タイプのデータを書けなかった: {_why(e)}"
    return written, ""


def _raw_listing(raw_dir: Path | None):
    import pandas as pd
    recs = []
    if raw_dir and Path(raw_dir).is_dir():
        try:
            with os.scandir(raw_dir) as it:
                for e in it:
                    if not e.is_file() or e.name.startswith("."):
                        continue
                    st = e.stat()
                    recs.append({"ファイル": e.name, "大きさ(バイト)": st.st_size,
                                 "更新時刻": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                                 "場所": str(Path(raw_dir) / e.name)})
        except OSError:
            pass
    recs.sort(key=lambda x: x["ファイル"])
    return pd.DataFrame(recs, columns=["ファイル", "大きさ(バイト)", "更新時刻", "場所"])


def describe(root: str | Path, tc: dict[str, Any] | None = None) -> list[str]:
    """今の設定と場所（画面と CLI の表示用）。"""
    tc = tc or config(root=root)
    base = root_dir(tc)
    lines = [f"T_N_E の場所: {base}" + ("（既定: デスクトップ/T_N_E）" if not tc["root"] else "（設定で指定）"),
             "  " + ("✓ ある" if base.is_dir() else "－ まだ無い（設定 → 保存先（T_N_E）の「セット」で作る）")]
    if not tc["enabled"]:
        lines.append("  － 設定で T_N_E を使わないことになっている（読みも書きもしない）")
    raw = base.joinpath(*EXTRACTOR_RAW)
    lines.append(f"  取りに行く: {raw}" + os.sep + "<日付>原本・<日付>加工" + ("" if tc["read_raw"] else "（オフ）"))
    lines.append(f"  取りに行く: {base / NAKAYOSHI_IN}" + ("" if tc["read_in"] else "（オフ）"))
    lines.append(f"  予想タイプ別: {base / NAKAYOSHI_OUT}" + os.sep + f"{TYPE_PREFIX}<タイプ>" + os.sep + "<予想日>" + ("" if tc["save_types"] else "（オフ）"))
    img = base.joinpath(*IMAGES)
    lines.append(f"  予想画像: {img / IMG_PREDICT}" + os.sep + "<予想の日時>.png" + ("" if tc["save_images"] else "（オフ）"))
    lines.append(f"  結果画像: {img / IMG_JUDGE}" + os.sep + "<予想の日時>.png" + ("" if tc["save_images"] else "（オフ）"))
    return lines


__all__ = ["DEFAULTS", "SetResult", "active_root", "config", "copy_images", "describe", "desktop", "layout",
           "raw_day_dirs", "read_dirs", "root_dir", "safe_name", "save_type_day", "setup_folders", "stamp_of",
           "type_folder_name"]
