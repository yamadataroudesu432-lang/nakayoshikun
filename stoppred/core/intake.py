"""メイン画面の左下に落とした（ドラッグ＆ドロップ）ファイルを、入力フォルダ data/raw に入れる。

置き場所の決まり（zip の読み込み core/unzip.py と同じ考え方。読み込み・SQLite 保存は今までの流れに任せる）:
  - 日付の名前の zip（2026-12-08.zip）・中に日付フォルダがある zip（まとめ zip） → data/raw の直下
    （unpack_root が日付フォルダへ展開する）
  - それ以外の zip・CSV・Excel など → 表示中の日の入力フォルダ data/raw/<日付>/（zip は unpack_dir が展開する）
  - 日付の名前のフォルダ → その日の入力フォルダ（どの書き方の日付フォルダでも同じ日なら同じところへ）
  - 日付でない名前のフォルダ → 中のファイルを表示中の日の入力フォルダへ（中のフォルダはならす。zip と同じ）
  - 同じ名前・同じ中身のファイルは入れ直さない。同じ名前で中身が違うものは「上書きしてよいか」を聞く（apply の overwrite）
  - 書きかけを読ませないように、いったん .名前.part に書いてから名前を変える（. で始まる名前は入力として読まない）
元のファイルは消さない（コピーするだけ）。重い処理（pandas）は読まない。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

# 入れても意味の無いもの（Excel の作業中ファイル・OS が作るファイル）
SKIP_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}
SKIP_PREFIX = ("~$", ".")
MAX_FILES = 5000                     # フォルダを落としたときの上限（間違えて C:\ などを落としたとき用）


@dataclass
class Item:
    src: Path
    dst: Path
    kind: str                         # file / zip
    status: str = "new"               # new（新しく入れる）/ same（同じ中身があるので入れない）/ conflict（中身が違う）


@dataclass
class Plan:
    items: list[Item] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)      # 入れないもの（理由つき）
    dates: set[date] = field(default_factory=set)         # 入る日付

    @property
    def new(self) -> list[Item]:
        return [i for i in self.items if i.status == "new"]

    @property
    def conflicts(self) -> list[Item]:
        return [i for i in self.items if i.status == "conflict"]

    @property
    def same(self) -> list[Item]:
        return [i for i in self.items if i.status == "same"]


@dataclass
class Result:
    copied: list[Path] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dates: set[date] = field(default_factory=set)


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _same(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return _md5(a) == _md5(b)
    except OSError:
        return False


def _skip(name: str) -> bool:
    return name.lower() in SKIP_NAMES or name.startswith(SKIP_PREFIX) or name.lower().endswith(
        (".tmp", ".part", ".crdownload"))


def _date_of(name: str) -> date | None:
    from stoppred.core.datefmt import parse_folder
    try:
        return parse_folder(name)
    except Exception:  # noqa: BLE001
        return None


def _zip_has_date_dirs(p: Path) -> bool:
    """中に日付フォルダがある（まとめ zip）か。名前の一覧だけ見る（展開しない）。"""
    from stoppred.core.unzip import member_name
    try:
        with zipfile.ZipFile(p) as zf:
            for info in zf.infolist()[:2000]:
                parts = member_name(info).replace("\\", "/").split("/")[:-1]
                if any(_date_of(x) for x in parts):
                    return True
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError):
        return False
    return False


def day_dir(raw_root: Path, d: date) -> Path:
    """その日の入力フォルダ（あればどの書き方でもそれ、無ければ YYYY-MM-DD）。"""
    from stoppred.core.datefmt import raw_dir_for
    return raw_dir_for(raw_root, d)


def plan(root: str | Path, paths: list[str | Path], day: date) -> Plan:
    """落としたもの（ファイル・フォルダ）をどこへ入れるかを決める。まだ何も書かない。"""
    raw_root = Path(root) / "data" / "raw"
    pl = Plan()
    seen: set[Path] = set()

    def add(src: Path, dst: Path, kind: str, d: date | None) -> None:
        if dst in seen:
            pl.skipped.append(f"{src.name}: 同じ名前のファイルがほかにもある（先のものだけ入れる）")
            return
        seen.add(dst)
        it = Item(src, dst, kind)
        if dst.exists():
            it.status = "same" if _same(src, dst) else "conflict"
        pl.items.append(it)
        if d:
            pl.dates.add(d)

    for raw in paths:
        p = Path(raw)
        try:
            if raw_root.resolve() in p.resolve().parents or p.resolve() == raw_root.resolve():
                pl.skipped.append(f"{p.name}: もう入力フォルダ（data/raw）の中にある")
                continue
        except OSError:
            pass
        if not p.exists():
            pl.skipped.append(f"{p}: 見つからない")
            continue
        if p.is_dir():
            d = _date_of(p.name)
            dest = day_dir(raw_root, d) if d else day_dir(raw_root, day)
            n = 0
            for f in sorted(p.rglob("*")):
                if not f.is_file():
                    continue
                if _skip(f.name) or any(_skip(x) for x in f.relative_to(p).parts[:-1]):
                    continue
                n += 1
                if n > MAX_FILES:
                    pl.skipped.append(f"{p.name}: ファイルが {MAX_FILES} 本を超えるので残りは入れない（フォルダを間違えていないか確かめる）")
                    break
                add(f, dest / f.name, "zip" if f.suffix.lower() == ".zip" else "file", d or day)
            if n == 0:
                pl.skipped.append(f"{p.name}: 入れるファイルが無い")
            continue
        if _skip(p.name):
            pl.skipped.append(f"{p.name}: 作業中・OS のファイルなので入れない")
            continue
        if p.stat().st_size == 0:
            pl.skipped.append(f"{p.name}: 0 バイトなので入れない")
            continue
        if p.suffix.lower() == ".zip":
            d = _date_of(p.stem)
            if d or _zip_has_date_dirs(p):
                add(p, raw_root / p.name, "zip", d)          # 日付は展開してから分かる（まとめ zip）
                continue
            add(p, day_dir(raw_root, day) / p.name, "zip", day)
            continue
        add(p, day_dir(raw_root, day) / p.name, "file", day)
    return pl


def apply(pl: Plan, *, overwrite: bool = False, unpack: bool = True) -> Result:
    """決めたとおりにコピーし、zip は今までの決まりで展開する。"""
    res = Result(dates=set(pl.dates))
    for it in pl.items:
        if it.status == "same":
            res.lines.append(f"・{it.src.name}: 同じものが入っているので入れ直さない")
            continue
        if it.status == "conflict" and not overwrite:
            res.lines.append(f"・{it.src.name}: 同じ名前で中身の違うものがあるので入れなかった（{it.dst.parent.name}）")
            continue
        tmp = it.dst.with_name(f".{it.dst.name}.part")
        try:
            it.dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(it.src, tmp)
            os.replace(tmp, it.dst)
        except OSError as e:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            msg = str(e)
            hint = "（そのファイルを Excel などで開いていたら閉じる）" if "WinError 32" in msg or "Permission" in msg else ""
            res.errors.append(f"{it.src.name}: コピーできなかった: {msg}{hint}")
            continue
        res.copied.append(it.dst)
        rel = it.dst.parent.name if it.dst.parent.name != "raw" else "data/raw"
        res.lines.append(f"・{it.src.name} → {rel}/" + ("（上書き）" if it.status == "conflict" else ""))
    for s in pl.skipped:
        res.lines.append(f"・{s}")
    if unpack and any(p.suffix.lower() == ".zip" for p in res.copied):
        res.lines += _unpack(res)
    return res


def _unpack(res: Result) -> list[str]:
    """コピーした zip を、今までの決まり（core/unzip.py）で今すぐ展開する。待ち時間は飛ばす（コピー済みなので）。"""
    import time

    from stoppred.core.unzip import unpack_dir, unpack_root
    lines: list[str] = []
    folders = sorted({p.parent for p in res.copied if p.suffix.lower() == ".zip"})
    later = time.time() + 3600                       # 「コピー中かもしれない」の待ちを飛ばす
    for folder in folders:
        try:
            rep = unpack_root(folder, now=later) if folder.name == "raw" and folder.parent.name == "data" \
                else unpack_dir(folder, now=later)
        except Exception as e:  # noqa: BLE001
            lines.append(f"✗ {folder.name} の zip を展開できなかった: {type(e).__name__}: {e}")
            continue
        for ln in rep.lines():
            lines.append("  " + ln)
        if folder.name == "raw":
            for z in (p for p in res.copied if p.parent == folder and p.suffix.lower() == ".zip"):
                d = _date_of(z.stem)
                if d:
                    res.dates.add(d)
    return lines
