"""抽出ロイド君のフォルダの中の日付フォルダ（data・output）から、予想用のデータを読む・確かめる。

抽出ロイド君の取得記録（output/manifest/*.json。collect.py）に加えて、抽出ロイド君のフォルダの中の
config/collect.toml [folders].dirs（既定 data・output）の下にある「日付の名前のフォルダ」も見る。
フォルダ名の日付はどんな書き方でも読む（2026-12-13・20261213・2026年12月13日・令和8年12月13日・
2026/12/13 の入れ子など。core/datefmt.py）。日付の名前の zip（2026-12-13.zip）も同じに扱う。

予想日 T のために使うのは、前営業日 D と T の日付のフォルダだけ:
  - D のフォルダ … D の [predict].from（15:30）以降に保存したものを先に使う。無い入力だけ、それより前の分も使う
  - T のフォルダ … T の [predict].until（08:30）までに保存したものだけ（それより後は答えが混ざるので使わない）
  - 同じ入力（論理名）を取得記録でもう集めていれば、そちらを使う（ここでは足さない）

軽さ: 見るのはフォルダの一覧（日付と読めたフォルダの中にはもう潜らない）と、D・T のフォルダの中だけ。
中身は読まない。コピーは大きさと更新時刻が同じなら飛ばす（md5 を毎回取らない）。
抽出ロイド君のフォルダには何も書かない（読むだけ）。

予想の前の確認（check_days）: D と T の日付のフォルダ・ファイルがあるか、data/raw/T/ に入力がそろっているかを見て、
足りないものはファイル名（config/source_info.toml の file）を出す。
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from stoppred.core.datefmt import find_date, parse_folder, scan_date_dirs

DEFAULT_DIRS = ["data", "output"]
MAX_FILES = 20000                       # 1つの日付フォルダで見るファイルの上限（暴走よけ）
SKIP_NAMES = ("_READY", "collect.json", "collect_judge.json", ".zips.json")
PARTIAL = (".tmp", ".part", ".crdownload", ".partial", ".download")


def folders_config(cfg: dict[str, Any]) -> dict[str, Any]:
    f = dict(cfg.get("folders") or {})
    return {"enabled": bool(f.get("enabled", True)),
            "dirs": [str(x) for x in (f.get("dirs") or DEFAULT_DIRS)],
            "max_depth": max(1, int(f.get("max_depth", 4) or 4)),
            "daycheck": bool(f.get("daycheck", True))}


def extractor_home(cfg: dict[str, Any], root: Path, extractor_out: str | Path | None = None) -> Path | None:
    """抽出ロイド君の本体のフォルダ（data・output が入っている所）。決まらなければ None。"""
    from stoppred.collect import extractor_out_dir
    from stoppred.extractor import extractor_app_dir
    try:
        out = extractor_out_dir(cfg, Path(root), extractor_out)
    except Exception:  # noqa: BLE001
        return None
    return extractor_app_dir(out, cfg, Path(root))


@dataclass
class DatedEntry:
    day: date
    path: Path
    base: str                 # date / output など、どの下で見つけたか
    is_zip: bool = False


def scan(home: Path | None, dirs: list[str], *, max_depth: int = 4, ref: date | None = None) -> dict[date, list[DatedEntry]]:
    """home/<dirs>/ の下の日付フォルダと日付名の zip（日付 → 見つけた場所）。"""
    out: dict[date, list[DatedEntry]] = {}
    for name in dirs:
        if Path(name).is_absolute():           # T_N_E（抽出ロイド君out/Raw・仲良し君in）は絶対パスで来る
            base = Path(name)
            name = label_of(base)
        elif home is None:
            continue
        else:
            base = Path(home) / name
        if not base.is_dir():
            continue
        # base 自体が日付の名前（date フォルダの中身がそのまま1日分）のときはそれも
        for d, paths in scan_date_dirs(base, max_depth=max_depth, ref=ref).items():
            for p in paths:
                out.setdefault(d, []).append(DatedEntry(d, p, name))
        try:
            kids = list(base.iterdir())
        except OSError:
            kids = []
        for z in kids:
            if z.is_file() and z.suffix.lower() == ".zip":
                d = parse_folder(z.stem, ref=ref)
                if d:
                    out.setdefault(d, []).append(DatedEntry(d, z, name, True))
    return out


def label_of(p: Path) -> str:
    """絶対パスの見る場所の短い名前（T_N_E/抽出ロイド君out/Raw → T_N_E:抽出ロイド君out/Raw）。"""
    parts = Path(p).parts
    if "T_N_E" in parts:
        i = len(parts) - 1 - parts[::-1].index("T_N_E")
        return "T_N_E:" + "/".join(parts[i + 1:])
    return str(p)


def dirs_with_tne(root: str | Path, dirs: list[str]) -> list[str]:
    """[folders].dirs に T_N_E の取りに行く場所（あるときだけ）を足す。"""
    try:
        from stoppred.tne import read_dirs
        extra = [str(p) for p in read_dirs(root)]
    except Exception:  # noqa: BLE001
        extra = []
    return list(dirs) + [x for x in extra if x not in dirs]


def _files_in(folder: Path) -> list[Path]:
    """日付フォルダの中のファイル（入れ子も。印・書きかけ・隠しファイルは除く）。"""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [x for x in dirnames if not x.startswith((".", "__"))]
        for n in filenames:
            if n.startswith(".") or n in SKIP_NAMES or n.lower().endswith(PARTIAL):
                continue
            out.append(Path(dirpath) / n)
            if len(out) >= MAX_FILES:
                return out
    return out


def _logical_of(name: str, sources: dict, ignore: list[str]) -> str | None:
    from stoppred.collect import base_name
    from stoppred.core.discover import _match
    names = {name, base_name(name)}
    for k, s in sources.items():
        if s.is_given(name):
            return k
    if any(_match(n, p) for n in names for p in ignore):
        return None
    for k, s in sources.items():
        if any(_match(n, p) for n in names for p in s.patterns):
            return k
    return None


@dataclass
class Pick:
    src: Path
    name: str
    logical: str              # zip のときは "(zip)"
    day: date
    base: str
    mtime: float
    early: bool = False       # D の from より前に保存（ほかに無いので使う）


@dataclass
class FolderPlan:
    home: Path | None
    trade_date: date
    target_date: date
    found: dict[date, list[DatedEntry]] = field(default_factory=dict)
    picks: list[Pick] = field(default_factory=list)
    late: list[str] = field(default_factory=list)       # T の until より後に保存したので使わない
    unmatched: int = 0
    notes: list[str] = field(default_factory=list)

    def day_entries(self, d: date) -> list[DatedEntry]:
        return self.found.get(d, [])


def plan(home: Path | None, target: date, trade: date, *, sources: dict, ignore: list[str],
         dirs: list[str], max_depth: int = 4, start: datetime | None = None, end: datetime | None = None,
         skip_logicals: set[str] | None = None) -> FolderPlan:
    """D・T の日付フォルダから、data/raw/T/ に入れるファイルを選ぶ（まだコピーしない）。"""
    fp = FolderPlan(home, trade, target)
    absdirs = [x for x in dirs if Path(x).is_absolute()]
    if home is None or not Path(home).is_dir():
        fp.notes.append(f"抽出ロイド君のフォルダが見つからない: {home}" if home else "抽出ロイド君のフォルダが決まっていない")
        if not absdirs:
            return fp
        home = None
    fp.found = scan(Path(home) if home else None, dirs, max_depth=max_depth, ref=target)
    skip = skip_logicals or set()
    s_ts = start.timestamp() if start else None
    e_ts = end.timestamp() if end else None
    best: dict[str, Pick] = {}                     # 版違い（同じ元の名前）は新しい方
    early: dict[str, list[Pick]] = {}
    for d in (trade, target):
        for ent in fp.day_entries(d):
            files = [ent.path] if ent.is_zip else _files_in(ent.path)
            for f in files:
                try:
                    mt = f.stat().st_mtime
                except OSError:
                    continue
                if f.suffix.lower() == ".zip":
                    lg = "(zip)"
                else:
                    lg = _logical_of(f.name, sources, ignore)
                    if lg is None:
                        fp.unmatched += 1
                        continue
                    if lg in skip:
                        continue
                if e_ts is not None and mt > e_ts:
                    fp.late.append(f.name)
                    continue
                from stoppred.collect import base_name
                p = Pick(f, f.name, lg, d, ent.base, mt)
                key = f"{lg}:{base_name(f.name)}"
                if s_ts is not None and mt < s_ts:
                    p.early = True
                    early.setdefault(lg, []).append(p)
                    continue
                if key not in best or mt >= best[key].mtime:
                    best[key] = p
    have = {p.logical for p in best.values()}
    for lg, ps in early.items():
        if lg in have:
            continue                               # 範囲内の分があれば、前日の昼までの分は使わない
        for p in ps:
            key = f"{lg}:{p.name}"
            if key not in best or p.mtime >= best[key].mtime:
                best[key] = p
    # 同じ名前は1つだけ（新しい方）
    by_name: dict[str, Pick] = {}
    for p in best.values():
        if p.name not in by_name or p.mtime >= by_name[p.name].mtime:
            by_name[p.name] = p
    fp.picks = sorted(by_name.values(), key=lambda p: (p.mtime, p.name))
    return fp


def copy_fast(src: Path, dst: Path) -> bool:
    """コピーする。大きさと更新時刻が同じならもう入っているとみて何もしない（False）。"""
    try:
        s = src.stat()
        if dst.exists():
            t = dst.stat()
            if t.st_size == s.st_size and abs(t.st_mtime - s.st_mtime) < 2:
                return False
    except OSError:
        pass
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return True


# ---------------------------------------------------------------------------
# 予想の前の確認（前日＝前営業日と当日の日付のファイル）
# ---------------------------------------------------------------------------
@dataclass
class DayCheck:
    target_date: date
    trade_date: date | None
    home: Path | None
    raw_dir: Path
    days: list[dict[str, Any]] = field(default_factory=list)      # D・T それぞれのフォルダの有無
    missing: list[dict[str, Any]] = field(default_factory=list)   # 足りない入力（ファイル名つき）
    other_days: list[str] = field(default_factory=list)           # 名前の日付が D・T 以外のファイル
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(x["found"] for x in self.days) and not any(m["required"] for m in self.missing)

    def lines(self) -> list[str]:
        t = self.target_date
        d = self.trade_date
        head = f"■ 予想の前の確認: 前日（前営業日）{d:%Y-%m-%d}" if d else "■ 予想の前の確認: 前日（前営業日）不明"
        out = [head + f" と当日 {t:%Y-%m-%d} のファイル"]
        for x in self.days:
            if x["found"]:
                where = "・".join(x["where"][:3]) + (f" ほか {len(x['where']) - 3} か所" if len(x["where"]) > 3 else "")
                out.append(f"  ✓ {x['title']} {x['day']} の日付のフォルダ: {where}（ファイル {x['files']} 本）")
            else:
                out.append(f"  ✗ {x['title']} {x['day']} の日付のフォルダ・zip が抽出ロイド君の "
                           f"{'・'.join(x['dirs'])} に無い")
        for n in self.notes:
            out.append(f"  ⚠ {n}")
        if self.missing:
            if not any(m["required"] for m in self.missing):
                out.append("  ✓ 必須の入力はそろっている（推奨の一部が無い）")
            out.append(f"  足りないデータ（{self.raw_dir}）:")
            for m in self.missing:
                mark = m.get("mark") or ("✗" if m["required"] else "⚠")     # 別のデータで代わりを作れる必須は ⚠
                kind = "必須" if m["required"] else "推奨"
                out.append(f"    {mark} {m['label']}（{kind}・{m['status']}）")
                out.append(f"        ファイル名: {m['file'] or '（config/source_info.toml に記載なし）'}")
                if m.get("note"):
                    out.append(f"        {m['note']}")
        else:
            out.append("  ✓ 予想に使う入力はそろっている")
        if self.other_days:
            out.append("  ⚠ 名前の日付が前日・当日と違うファイル: " + "、".join(self.other_days[:8])
                       + (f" ほか {len(self.other_days) - 8} 本" if len(self.other_days) > 8 else ""))
        return out


def check_days(root: str | Path, target: date, *, cal=None, raw_dir: str | Path | None = None) -> DayCheck:
    """予想日 T の前営業日 D と T の日付のフォルダ・ファイルがあるか、足りない入力のファイル名を調べる。"""
    from stoppred.collect import load_collect_config
    from stoppred.core.calendar import Calendar
    from stoppred.core.datefmt import default_raw
    from stoppred.core.readiness import assess
    root = Path(root)
    if cal is None:
        cal = Calendar.load(root / "config" / "holidays.csv")
    try:
        trade = cal.prev_business_day(target)
    except Exception:  # noqa: BLE001
        trade = None
    raw = Path(raw_dir) if raw_dir else default_raw(root, target)
    try:
        cfg = load_collect_config(root)
    except Exception:  # noqa: BLE001
        cfg = {}
    fc = folders_config(cfg)
    home = extractor_home(cfg, root) if cfg.get("use_extractor", True) else None
    dc = DayCheck(target, trade, home, raw)
    found: dict[date, list[DatedEntry]] = {}
    tne_dirs = dirs_with_tne(root, [])                 # T_N_E の 抽出ロイド君out/Raw・仲良し君in（あるときだけ）
    home_ok = home is not None and Path(home).is_dir()
    look = fc["dirs"] if home_ok else []
    if look or tne_dirs:
        found = scan(Path(home) if home_ok else None, look + tne_dirs, max_depth=fc["max_depth"], ref=target)
    if not home_ok and cfg.get("use_extractor", True):
        dc.notes.append(f"抽出ロイド君のフォルダが見つからない（{home}）。設定 → 抽出ロイド君 で場所を確かめる")
    elif not home_ok:
        dc.notes.append("設定で抽出ロイド君のデータを使わないことになっている（入力フォルダだけ確かめる）")
    raw_files = []
    try:
        raw_files = [p.name for p in raw.iterdir() if p.is_file()] if raw.is_dir() else []
    except OSError:
        pass
    for title, d in (("前日（前営業日）", trade), ("当日", target)):
        if d is None:
            continue
        ents = found.get(d, [])
        n = 0
        for e in ents:
            n += 1 if e.is_zip else len(_files_in(e.path))
        rel = []
        for e in ents:
            try:
                rel.append(str(e.path.relative_to(home)))
            except (ValueError, TypeError):
                rel.append(str(e.path) if not str(e.base).startswith("T_N_E:") else f"{e.base}/{e.path.name}")
        # 抽出ロイド君の日付フォルダが無くても、入力フォルダに名前の日付がその日のファイルがあれば「ある」
        named = [f for f in raw_files if find_date(f, ref=target, allow_no_year=False) == d]
        if not ents and named:
            rel = [f"入力フォルダの {named[0]}" + (f" ほか {len(named) - 1} 本" if len(named) > 1 else "")]
            n = len(named)
        dc.days.append({"title": title, "day": d.isoformat(), "found": bool(rel), "where": rel, "files": n,
                        "dirs": fc["dirs"] + [label_of(Path(x)) for x in tne_dirs]})
    r = assess(raw, target, root, cal=cal)
    for x in r.rows:
        if x.status == "ok":
            continue
        f = str(x.info.get("file") or "")
        if trade is not None:                       # 取得元の書き方の日付（<相場日>・YYYYMMDD・MMDD）を前営業日に
            f = (f.replace("<相場日>", trade.isoformat()).replace("YYYYMMDD", f"{trade:%Y%m%d}")
                 .replace("MMDD", f"{trade:%m%d}"))
        dc.missing.append({"logical": x.logical, "label": x.label, "required": x.required,
                           "status": x.status_text, "file": f, "note": x.note, "mark": x.mark})
    if r.note and r.exists:
        dc.notes.append(r.note)
    ok_days = {d for d in (trade, target) if d is not None}
    for f in sorted(raw_files):
        dd = find_date(f, ref=target, allow_no_year=False)
        if dd is not None and dd not in ok_days and not f.startswith(("collect", "_")):
            dc.other_days.append(f"{f}（{dd:%m/%d}）")
    return dc


__all__ = ["DayCheck", "DatedEntry", "FolderPlan", "Pick", "check_days", "copy_fast", "dirs_with_tne", "extractor_home", "label_of",
           "folders_config", "plan", "scan"]
