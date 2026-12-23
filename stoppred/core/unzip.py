"""zip で届いた入力を展開する（自動読み込み・手で置いたときの両方）。

置き方は3通りとも読める:
  1. 日付フォルダの中の zip          data/raw/2026-12-08/届いた.zip      → そのフォルダに中身を出す
  2. 日付の名前の zip                data/raw/2026-12-08.zip（12月8日.zip なども）→ data/raw/2026-12-08.zip のフォルダ名で出す
  3. 日付フォルダごと入った zip      data/raw/まとめ.zip（中に 2026-12-08/… 2026-12-09/…）→ それぞれの日付フォルダに出す

- 日本語のファイル名: Windows の「圧縮フォルダー」が作る Shift_JIS（cp932）の名前も、UTF-8 の名前も読む。
- 安全のため: フォルダの外に出る名前（../・C:\\）は出さない。暗号化されたもの・大きすぎるもの（zip 爆弾）は出さない。
  __MACOSX・.DS_Store・Thumbs.db は出さない。zip の中の zip も出す（3段まで）。
- 中のフォルダの入れ子はならして、ファイル名だけで出す（日付フォルダの中の zip は、そのフォルダの入力として読むため）。
- 同じ名前で中身が違うファイルが既にあるときは「名前__zip名.拡張子」で出す（どちらも消さない）。同じ中身なら出さない。
- 元の zip は消さない。展開したことは同じフォルダの .zips.json に残し、同じ zip は二度展開しない。
- コピー中の zip（壊れて見える・最後の変更から settle_sec 秒たっていない）は、次に見たときにやり直す。

pandas などの重いものは読まない（自動読み込みの見張り役からも呼ぶため）。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

RECORD = ".zips.json"
JUNK = {".ds_store", "thumbs.db", "desktop.ini"}
MAX_FILE = 1 << 30          # 1ファイル 1GB まで
MAX_TOTAL = 4 << 30         # 1つの zip で合わせて 4GB まで
MAX_RATIO = 400             # 圧縮率がこれを超える大きなファイルは zip 爆弾とみなす
MAX_DEPTH = 3


@dataclass
class ZipReport:
    extracted: list[str] = field(default_factory=list)      # 「zip名 → 出した先」
    skipped: list[str] = field(default_factory=list)        # 同じ中身がある・ごみ
    problems: list[str] = field(default_factory=list)       # 出せなかったもの（理由つき）
    waiting: list[str] = field(default_factory=list)        # コピー中などで、あとでやり直す

    def __bool__(self) -> bool:
        return bool(self.extracted or self.skipped or self.problems or self.waiting)

    def merge(self, o: "ZipReport") -> None:
        self.extracted += o.extracted
        self.skipped += o.skipped
        self.problems += o.problems
        self.waiting += o.waiting

    def lines(self) -> list[str]:
        return ([f"・zip 展開 {x}" for x in self.extracted] + [f"・zip 展開しない {x}" for x in self.skipped]
                + [f"✗ zip {x}" for x in self.problems] + [f"・zip 待つ {x}" for x in self.waiting])


def member_name(info: zipfile.ZipInfo) -> str:
    """zip の中の名前。UTF-8 の印が無い名前は cp437 として読まれているので、cp932（Shift_JIS）で読み直す。"""
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    # Windows の Python は名前の中の「\」を「/」に置き換えてから filename に入れる。Shift_JIS の「表」「ソ」「能」などは
    # 2バイト目が「\」（0x5C）なので、置き換えたあとの名前では読み直せない。置き換える前の orig_filename から読む
    orig = getattr(info, "orig_filename", None) or name
    try:
        raw = orig.encode("cp437")
    except UnicodeEncodeError:
        return name
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


def _safe_parts(name: str) -> list[str] | None:
    """フォルダの外に出ない名前の部品。危ない名前は None。"""
    n = name.replace("\\", "/")
    if n.startswith("/") or (len(n) > 1 and n[1] == ":"):
        return None
    parts = [p for p in PurePosixPath(n).parts if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return None
    return parts


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _key(p: Path) -> str:
    st = p.stat()
    return f"{p.name}|{st.st_size}|{st.st_mtime_ns}"


def _load_record(folder: Path) -> dict:
    try:
        return json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_record(folder: Path, rec: dict) -> None:
    tmp = folder / (RECORD + ".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, folder / RECORD)


def _settle(folder: Path) -> float:
    try:
        import tomllib
        from stoppred.core.ready import DEFAULT_SOURCES
        root = folder
        for _ in range(6):                                  # data/raw/… から config/sources.toml を探す
            if (root / "config" / "sources.toml").exists():
                with open(root / "config" / "sources.toml", "rb") as f:
                    return float(tomllib.load(f).get("settle_sec", 60))
            root = root.parent
        with open(DEFAULT_SOURCES, "rb") as f:
            return float(tomllib.load(f).get("settle_sec", 60))
    except Exception:  # noqa: BLE001
        return 60.0


def _write_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, dst_dir: Path, base: str, zip_stem: str,
                  rep: ZipReport, label: str) -> Path | None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / base
    tmp = dst_dir / (base + ".part")                       # 書いている途中は .part（読み込みは待つ）
    with zf.open(info) as src, open(tmp, "wb") as out:
        h = hashlib.md5()
        n = 0
        for b in iter(lambda: src.read(1 << 20), b""):
            n += len(b)
            if n > MAX_FILE:
                break
            h.update(b)
            out.write(b)
    if n > MAX_FILE:
        tmp.unlink(missing_ok=True)
        rep.problems.append(f"{label}: 大きすぎる（1GB 超）ので出さない")
        return None
    md5 = h.hexdigest()
    if dst.exists():
        if dst.stat().st_size == n and _md5(dst) == md5:
            tmp.unlink(missing_ok=True)
            rep.skipped.append(f"{label}（同じ中身の {dst.name} がもうある）")
            return dst
        stem, dot, ext = base.rpartition(".")
        alt = f"{stem}__{zip_stem}.{ext}" if dot else f"{base}__{zip_stem}"
        dst = dst_dir / alt
        if dst.exists() and dst.stat().st_size == n and _md5(dst) == md5:
            tmp.unlink(missing_ok=True)
            rep.skipped.append(f"{label}（同じ中身の {dst.name} がもうある）")
            return dst
    os.replace(tmp, dst)
    try:                                                   # 時刻は zip の中の時刻（いちばん新しいものを選ぶときに使う）
        t = datetime(*info.date_time).timestamp()
        os.utime(dst, (t, t))
    except (ValueError, OverflowError, OSError):
        pass
    rep.extracted.append(f"{label} → {dst}")
    return dst


def _extract(zpath: Path, place, rep: ZipReport, depth: int = 1) -> list[Path]:
    """zpath を展開する。place(部品のリスト) → 出すフォルダ（None なら出さない）。出したファイルを返す。"""
    out: list[Path] = []
    try:
        zf = zipfile.ZipFile(zpath)
    except (zipfile.BadZipFile, OSError) as e:
        raise _Broken(str(e)) from e
    with zf:
        total = 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = member_name(info)
            label = f"{zpath.name}:{name}"
            parts = _safe_parts(name)
            if parts is None:
                rep.problems.append(f"{label}: フォルダの外を指す名前なので出さない")
                continue
            if not parts:                                       # 「.」だけの名前（中身を置く先が無い）
                continue
            base = parts[-1]
            if "__MACOSX" in parts or base.lower() in JUNK or base.startswith("._"):
                continue
            if info.flag_bits & 0x1:
                rep.problems.append(f"{label}: パスワード付きなので出せない（パスワードを外して zip し直す）")
                continue
            total += info.file_size
            if total > MAX_TOTAL:
                rep.problems.append(f"{label}: zip の中身が合わせて 4GB を超えたので、ここから先は出さない")
                break
            if info.compress_size and info.file_size > (64 << 20) and info.file_size / info.compress_size > MAX_RATIO:
                rep.problems.append(f"{label}: 圧縮率が異常に高い（zip 爆弾のおそれ）ので出さない")
                continue
            dst_dir = place(parts)
            if dst_dir is None:
                continue
            try:
                dst = _write_member(zf, info, dst_dir, base, zpath.stem, rep, label)
            except (zipfile.BadZipFile, OSError, EOFError, RuntimeError) as e:
                rep.problems.append(f"{label}: 読めない（{type(e).__name__}: {e}）")
                continue
            if dst is None:
                continue
            if dst.suffix.lower() == ".zip":                 # zip の中の zip
                if depth >= MAX_DEPTH:
                    rep.problems.append(f"{label}: zip が {MAX_DEPTH} 段より深いので中は出さない")
                else:
                    try:
                        out += _extract(dst, lambda ps, d=dst.parent: d, rep, depth + 1)
                    except _Broken as e:
                        rep.problems.append(f"{label}: 中の zip が壊れている（{e}）")
                    else:
                        dst.unlink(missing_ok=True)            # 出し終えた中の zip は残さない（元の zip は残る）
                    continue
            out.append(dst)
    return out


class _Broken(Exception):
    pass


def _zips_in(folder: Path) -> list[Path]:
    try:
        return sorted(p for p in folder.iterdir()
                      if p.is_file() and p.suffix.lower() == ".zip" and not p.name.startswith("."))
    except OSError:
        return []


def _run(folder: Path, place_for, *, now: float | None = None) -> ZipReport:
    rep = ZipReport()
    zips = _zips_in(folder)
    if not zips:
        return rep
    rec = _load_record(folder)
    settle = _settle(folder)
    now = time.time() if now is None else now
    changed = False
    for z in zips:
        try:
            key = _key(z)
            age = now - z.stat().st_mtime
        except OSError:
            continue
        if key in rec:
            continue
        if age < settle:
            rep.waiting.append(f"{z.name}（コピー中かもしれない。{settle:.0f} 秒待つ）")
            continue
        sub = ZipReport()
        files: list[Path] = []
        try:
            files = _extract(z, place_for(z), sub)
        except _Broken as e:
            if age < 600:                                   # 10分以内ならコピー中とみなしてやり直す
                rep.waiting.append(f"{z.name}（まだ読めない。コピー中かもしれない: {e}）")
                continue
            sub.problems.append(f"{z.name}: zip が壊れていて開けない（{e}）。取り直すか、zip し直す")
        rec[key] = {"zip": z.name, "at": datetime.now().isoformat(timespec="seconds"),
                    "files": [str(f) for f in files], "extracted": sub.extracted, "skipped": sub.skipped,
                    "problems": sub.problems}
        changed = True
        rep.merge(sub)
    if changed:
        try:
            _save_record(folder, rec)
        except OSError as e:
            rep.problems.append(f"{folder / RECORD} を書けない: {e}")
    return rep


def extracted_files(folder: str | Path) -> set[str]:
    """このフォルダに zip から出したファイルの名前（書き終わりを待たなくてよい）。"""
    folder = Path(folder)
    names: set[str] = set()
    for rec_dir in (folder, folder.parent, folder.parent.parent, folder.parent.parent.parent):
        if not (rec_dir / RECORD).exists():
            continue
        for v in _load_record(rec_dir).values():
            for f in (v.get("files") or []) if isinstance(v, dict) else []:
                p = Path(f)
                if p.parent == folder:
                    names.add(p.name)
    return names


def pending_zips(folder: str | Path) -> list[str]:
    """まだ展開していない zip の名前（.zips.json に無いもの）。"""
    folder = Path(folder)
    zips = _zips_in(folder)
    if not zips:
        return []
    rec = _load_record(folder)
    out = []
    for z in zips:
        try:
            if _key(z) not in rec:
                out.append(z.name)
        except OSError:
            continue
    return out


def unpack_dir(raw_dir: str | Path, *, now: float | None = None) -> ZipReport:
    """日付フォルダの中の zip を、そのフォルダに展開する（中のフォルダはならす）。"""
    folder = Path(raw_dir)
    return _run(folder, lambda z: (lambda parts: folder), now=now)


def _starts_like_date(name: str) -> bool:
    from stoppred.core.datefmt import normalize
    n = normalize(name).strip()
    return bool(n) and (n[0].isdigit() or n.startswith(("令和", "R", "r")))


def unpack_root(raw_root: str | Path, *, now: float | None = None) -> ZipReport:
    """data/raw の直下の zip を、日付フォルダに展開する。
    中に日付フォルダがあればそれぞれへ、無ければ zip の名前のフォルダへ（日付と読めなければ問題として残す）。"""
    from stoppred.core.datefmt import parse_folder
    root = Path(raw_root)
    if not root.is_dir():
        return ZipReport()
    rep_names: list[str] = []

    def place_for(z: Path):
        def place(parts: list[str]):
            dirs = parts[:-1]
            # 日付で始まるフォルダを上から探し、そこから日付と読めるいちばん深いところまでを使う
            # （例: まとめ/2026-12-08/… の「まとめ」は飛ばす。2026/12/08/… は入れ子のまま）
            for i in range(len(dirs)):
                if not _starts_like_date(dirs[i]):
                    continue
                for j in range(len(dirs), i, -1):
                    if parse_folder("/".join(dirs[i:j])):
                        return root.joinpath(*dirs[i:j])
            if parse_folder(z.stem):
                return root / z.stem
            if z.name not in rep_names:
                rep_names.append(z.name)
            return root / z.stem
        return place
    rep = _run(root, place_for, now=now)
    for n in rep_names:
        rep.problems.append(f"{n}: 名前にも中のフォルダにも日付が無いので、data/raw/{Path(n).stem}/ に出した"
                            "（予想する日の名前のフォルダに移す）")
    return rep
