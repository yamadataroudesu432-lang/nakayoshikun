"""zip で届いた入力を展開して読む（stoppred/core/unzip.py）と、細部まで読む（タブ区切り・UTF-16・空のファイル）。"""
import io
import os
import time
import zipfile
from datetime import date
from pathlib import Path

import pytest

from stoppred.core.discover import discover
from stoppred.core.ready import ready_state
from stoppred.core.unzip import RECORD, pending_zips, unpack_dir, unpack_root

from conftest import ROOT


def _old(p: Path, sec: int = 600) -> Path:
    t = time.time() - sec
    os.utime(p, (t, t))
    return p


def _zip(path: Path, files: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(n, b)
    return _old(path)


def _cp932_zip(path: Path, name: str, data: bytes) -> Path:
    """Windows の「圧縮フォルダー」と同じ、UTF-8 の印が無い Shift_JIS の名前の zip。"""
    raw = name.encode("cp932")
    holder = "x" * len(raw)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(holder, data)
    path.write_bytes(buf.getvalue().replace(holder.encode(), raw))
    return _old(path)


def test_zip_in_date_folder_with_japanese_names(tmp_path):
    raw = tmp_path / "2026-12-08"
    raw.mkdir()
    _cp932_zip(raw / "届いた.zip", "jpx_日報_株式相場表.csv", b"a,b\n1,2\n")
    _zip(raw / "utf8.zip", {"中/フォルダ/pts_FSA四本値_夜.csv": b"x\n", "__MACOSX/._a": b"", ".DS_Store": b""})
    assert len(pending_zips(raw)) == 2
    assert not ready_state(raw)[0]                       # 展開する前は読まない
    rep = unpack_dir(raw)
    assert (raw / "jpx_日報_株式相場表.csv").read_bytes() == b"a,b\n1,2\n"
    assert (raw / "pts_FSA四本値_夜.csv").exists()          # 中のフォルダはならす
    assert not (raw / ".DS_Store").exists() and not rep.problems
    assert pending_zips(raw) == [] and (raw / RECORD).exists()
    assert not unpack_dir(raw)                             # 二度は展開しない
    assert (raw / "届いた.zip").exists()                    # 元の zip は消さない


def test_unsafe_names_and_collisions(tmp_path):
    raw = tmp_path / "d"
    raw.mkdir()
    (raw / "a.csv").write_bytes(b"old")
    _zip(raw / "z.zip", {"../../evil.csv": b"x", "a.csv": b"new", "b.csv": b"same"})
    (raw / "b.csv").write_bytes(b"same")
    rep = unpack_dir(raw)
    assert not (tmp_path / "evil.csv").exists() and not (tmp_path.parent / "evil.csv").exists()
    assert any("外を指す" in x for x in rep.problems)
    assert (raw / "a.csv").read_bytes() == b"old" and (raw / "a__z.csv").read_bytes() == b"new"
    assert any("同じ中身" in x for x in rep.skipped)


def test_zip_inside_zip_and_broken_zip(tmp_path):
    raw = tmp_path / "d"
    raw.mkdir()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("deep.csv", b"1")
    _zip(raw / "outer.zip", {"inner.zip": inner.getvalue()})
    (raw / "broken.zip").write_bytes(b"PK\x03\x04 not really")
    _old(raw / "broken.zip")
    rep = unpack_dir(raw)
    assert (raw / "deep.csv").read_bytes() == b"1" and not (raw / "inner.zip").exists()
    assert any("壊れていて" in x for x in rep.problems)
    assert not unpack_dir(raw)
    assert pending_zips(raw) == []                         # 壊れた zip でも何度も試さない（記録に残す）


def test_zip_being_copied_waits(tmp_path):
    raw = tmp_path / "d"
    raw.mkdir()
    z = _zip(raw / "new.zip", {"a.csv": b"1"})
    os.utime(z, None)                                    # たった今書かれた
    rep = unpack_dir(raw)
    assert rep.waiting and not (raw / "a.csv").exists()
    assert unpack_dir(raw, now=time.time() + 120).extracted


@pytest.mark.parametrize("zipname,inner,want", [
    ("2026-12-08.zip", "a.csv", "2026-12-08"),
    ("12月8日（火）.zip", "a.csv", "12月8日（火）"),
    ("まとめ.zip", "2026_12_08/a.csv", "2026_12_08"),
    ("まとめ.zip", "送るもの/２０２６年12月8日/a.csv", "２０２６年12月8日"),
    ("まとめ.zip", "2026/12/08/a.csv", "2026/12/08"),
])
def test_zip_at_raw_root_goes_to_date_folder(tmp_path, zipname, inner, want):
    _zip(tmp_path / zipname, {inner: b"1"})
    rep = unpack_root(tmp_path)
    assert (tmp_path / want / "a.csv").exists(), rep.lines()
    assert not rep.problems


def test_zip_at_root_without_date_is_reported(tmp_path):
    _zip(tmp_path / "なにか.zip", {"a.csv": b"1"})
    rep = unpack_root(tmp_path)
    assert any("日付が無い" in x for x in rep.problems)


def test_predict_from_zip_at_raw_root(tmp_path):
    """data/raw/2026-12-08.zip を置くだけで、予想まで読める。"""
    import shutil

    from synth import make_raw
    from stoppred.core.datefmt import default_raw
    src = make_raw(tmp_path / "src", ready=False, with_result_quote=True)
    root = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    buf = {p.name: p.read_bytes() for p in src.iterdir() if p.is_file()}
    _zip(root / "data" / "raw" / "2026年12月8日.zip", {f"2026年12月8日/{k}": v for k, v in buf.items()})
    raw = default_raw(root, date(2026, 12, 8))
    assert raw.name == "2026年12月8日" and raw.is_dir()
    inv = discover(raw, root / "config" / "sources.toml")
    assert inv.missing_required() == []


def test_discover_reports_every_file(tmp_path):
    from synth import make_raw
    raw = make_raw(tmp_path / "2026-12-08", ready=True)
    (raw / "空.csv").write_bytes(b"")
    (raw / "なにかのメモ.txt").write_text("x", encoding="utf-8")
    _zip(raw / "おまけ.zip", {"jindex_市場指数.csv": (raw / "jindex_市場指数.csv").read_bytes()})
    inv = discover(raw, require_ready=False)
    lines = "\n".join(inv.summary_lines())
    assert "空のファイル 空.csv" in lines and any("空のファイル" in w for w in inv.warnings)
    assert "未使用 なにかのメモ.txt" in lines
    assert "zip" in lines and "おまけ.zip" in lines
    assert any("無視リスト" in x for x in inv.summary_lines())


def test_tab_separated_and_utf16_csv(tmp_path):
    from stoppred.core.io_utils import read_csv_raw
    t = tmp_path / "t.csv"
    t.write_text("コード\t名前\t終値\n1301\t極洋\t1,234\n", encoding="cp932")
    df, enc = read_csv_raw(t)
    assert df.shape == (2, 3) and df.iloc[1, 2] == "1,234"
    u = tmp_path / "u.csv"
    u.write_bytes("コード\t名前\n7203\tトヨタ\n".encode("utf-16"))
    df, enc = read_csv_raw(u)
    assert enc == "utf-16" and df.iloc[1, 1] == "トヨタ"
    c = tmp_path / "c.csv"
    c.write_text("a,b\n\"1\t2\",3\n", encoding="utf-8")   # カンマ区切りの中のタブは区切りにしない
    df, _ = read_csv_raw(c)
    assert df.shape == (2, 2)


def test_cp932_name_with_backslash_byte_on_windows(tmp_path):
    """Windows の Python は名前の「\\」を「/」に置き換えて filename に入れる。「表」の2バイト目は 0x5C（\\）なので、
    置き換える前の orig_filename から読み直す（Windows の CI で見つかった。KI-19）。"""
    from stoppred.core.unzip import member_name
    p = _cp932_zip(tmp_path / "a.zip", "jpx_日報_株式相場表.csv", b"x")
    with zipfile.ZipFile(p) as z:
        info = z.infolist()[0]
    assert b"\\" in "表".encode("cp932")
    info.filename = info.filename.replace("\\", "/")              # Windows の zipfile がするのと同じ
    assert member_name(info) == "jpx_日報_株式相場表.csv"
