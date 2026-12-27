"""抽出ロイド君（extractor-droid-no1）とのつながり: PC の中から探す・出力を調べる・使うかどうかの設定。

  python -m stoppred extractor find [--deep] [--save]   PC の中から抽出ロイド君の output フォルダを探す
  python -m stoppred extractor inspect [--path DIR]     output の中身（取得記録・データフォルダ・予想に使う入力の揃い具合）を調べる
  python -m stoppred extractor on|off                   抽出ロイド君のデータを使う／使わない（設定に保存）
  python -m stoppred extractor set --path DIR           output フォルダの場所を設定に保存
  python -m stoppred extractor auto-on|auto-off         集めても必須が足りないとき、抽出ロイド君に足りない分を自動で取らせる
  python -m stoppred extractor release-on|release-off   答え合わせで☆の銘柄だけ1分足を取らせ、解除時刻を備考に入れる／入れない
  python -m stoppred extractor koyashi-auto|koyashi-only|koyashi-off   肥しの窓口から受け取る（使えなければファイル）／肥しだけ／受け取らない
  python -m stoppred extractor koyashi-check            肥しの窓口につながるか調べる
  python -m stoppred extractor show                     いまの設定

設定は config/collect.local.toml（この PC だけの設定。git に入れない）に保存する:

  use_extractor = true                       # false なら collect は何もしない（手でファイルを置く運用）
  extractor_out = "C:/Users/.../output"      # 抽出ロイド君の output フォルダ

データを引っ張ってくる本体は collect（stoppred/collect.py）。ここは探す・調べる・設定するだけで、
抽出ロイド君のフォルダには何も書かない（読むだけ）。
"""
from __future__ import annotations

import json
import os
import string
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

LOCAL_CONFIG = "collect.local.toml"
MANIFEST_SCHEMA = "extractor-manifest/1"
DEFAULT_NAMES = ["extractor-droid-no1", "extractor_droid_no1", "抽出ロイド君", "抽出roid君"]

# 深く探すときに入らないフォルダ（大きい・システム・抽出ロイド君が置かれることのない場所）
SKIP_DIRS = {
    "windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information",
    "appdata", "node_modules", ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", ".cache", ".npm", ".cargo",
    "site-packages", "library", "applications", "system", "proc", "sys", "dev", "usr", "bin", "sbin", "lib",
    "lib64", "boot", "snap", "var", "etc", "opt", "tmp", "recovery", "perflogs", "msocache", "$windows.~bt",
    "$windows.~ws", "windows.old", "intel", "amd", "nvidia",
}


# ---------------------------------------------------------------------------
# 設定（config/collect.local.toml）
# ---------------------------------------------------------------------------
@dataclass
class LinkSettings:
    use_extractor: bool = True
    extractor_out: str = ""          # 空なら config/collect.toml の既定（../extractor-droid-no1/output）
    auto_extract: bool = False       # 集めても必須が足りないとき、抽出ロイド君に足りない分を取らせる
    gapfill: bool = True             # 予想・答え合わせに足りないデータだけを取らせる（一括を丸ごとにしない。stoppred/gapfill.py）
    release_times: bool = True       # ☆（一時ストップ）の解除時刻のために、その銘柄だけ1分足を取らせる（stoppred/release_times.py）
    koyashi: str = "files"           # どこから受け取るか files / auto / koyashi（stoppred/koyashi.py）


def _local_path(root: Path) -> Path:
    return Path(root) / "config" / LOCAL_CONFIG


def _read_local(root: Path) -> dict[str, Any]:
    p = _local_path(root)
    if not p.exists():
        return {}
    try:
        with open(p, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load_settings(root: Path) -> LinkSettings:
    """いまの設定。use_extractor は collect.local.toml → collect.toml の順に見る（無ければ使う）。"""
    from stoppred import koyashi as K
    from stoppred.collect import load_collect_config
    try:
        cfg = load_collect_config(Path(root))
    except (OSError, tomllib.TOMLDecodeError):
        cfg = {}
    return LinkSettings(use_extractor=bool(cfg.get("use_extractor", True)),
                        extractor_out=str(cfg.get("extractor_out", "") or ""),
                        auto_extract=bool((cfg.get("auto_extract") or {}).get("enabled", False)),
                        gapfill=bool((cfg.get("gapfill") or {}).get("enabled", True)),
                        release_times=bool((cfg.get("release_times") or {}).get("enabled", True)),
                        koyashi=K.settings(cfg)["mode"])


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    s = str(v)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def save_settings(root: Path, *, use_extractor: bool | None = None, extractor_out: str | Path | None = None,
                  auto_extract: bool | None = None, folders: dict[str, Any] | None = None,
                  gapfill: bool | None = None, koyashi: str | None = None,
                  release_times: bool | None = None) -> Path:
    """config/collect.local.toml に書く。渡した項目だけ変え、ほかの項目（手で足した上書きなど）は残す。"""
    data = _read_local(root)
    if use_extractor is not None:
        data["use_extractor"] = bool(use_extractor)
    if extractor_out is not None:
        p = Path(extractor_out).expanduser() if str(extractor_out) else None
        if p is None:
            data.pop("extractor_out", None)
        else:
            data["extractor_out"] = p.as_posix()
    if auto_extract is not None:
        sec = data.get("auto_extract") if isinstance(data.get("auto_extract"), dict) else {}
        data["auto_extract"] = {**sec, "enabled": bool(auto_extract)}
    if gapfill is not None:
        sec = data.get("gapfill") if isinstance(data.get("gapfill"), dict) else {}
        data["gapfill"] = {**sec, "enabled": bool(gapfill)}
    if release_times is not None:
        sec = data.get("release_times") if isinstance(data.get("release_times"), dict) else {}
        data["release_times"] = {**sec, "enabled": bool(release_times)}
    if koyashi is not None:
        from stoppred.koyashi import MODES
        if koyashi not in MODES:
            raise ValueError(f"koyashi は {' / '.join(MODES)}（{koyashi}）")
        sec = data.get("koyashi") if isinstance(data.get("koyashi"), dict) else {}
        data["koyashi"] = {**sec, "mode": koyashi}
    if folders:
        sec = data.get("folders") if isinstance(data.get("folders"), dict) else {}
        data["folders"] = {**sec, **folders}
    head = ["# この PC だけの設定（メイン画面の「設定」・python -m stoppred extractor・setup が書く。git には入れない）。",
            "# config/collect.toml の同じ名前の項目を上書きする。",
            "#   use_extractor … 抽出ロイド君のデータを使うか（false なら collect は何もしない＝手でファイルを置く運用）",
            "#   extractor_out … 抽出ロイド君の output フォルダ",
            "#   [auto_extract] enabled … 集めても必須が足りないとき、抽出ロイド君に足りない分を自動で取らせるか",
            "#   [gapfill] enabled … 予想・答え合わせに足りないデータだけを抽出ロイド君に取らせるか（一括を丸ごと流さない）",
            "#   [release_times] enabled … 答え合わせで☆（一時ストップ）の銘柄だけ1分足を取らせ、解除時刻を備考に入れるか",
            "#   [koyashi] mode … 抽出ロイド君のファイルを files（今までどおり）・auto（肥しから。使えなければファイル）・koyashi（肥しだけ）のどれで受け取るか",
            "#   [folders] enabled … data・output の日付フォルダ（前日・当日）からも読むか / daycheck … 予想の前に前日・当日のファイルを確かめるか",
            ""]
    body: list[str] = []
    order = ["use_extractor", "extractor_out"]
    scalars = [k for k in order if k in data] + [k for k, v in data.items()
                                                  if k not in order and not isinstance(v, dict)]
    for k in scalars:
        body.append(f"{k} = {_toml_value(data[k])}")
    for k, v in data.items():
        if isinstance(v, dict):
            body.append("")
            body.append(f"[{k}]")
            for kk, vv in v.items():
                if not isinstance(vv, dict):
                    body.append(f"{kk} = {_toml_value(vv)}")
    path = _local_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(head + body) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def is_enabled(root: Path) -> bool:
    return load_settings(root).use_extractor


# ---------------------------------------------------------------------------
# PC の中から探す
# ---------------------------------------------------------------------------
@dataclass
class Candidate:
    out_dir: Path
    manifests: int = 0
    latest: str = ""                 # 一番新しい取得記録のファイル名（拡張子なし）
    latest_mtime: float = -1.0
    how: str = ""                    # 見つけ方（名前・中身）

    def line(self) -> str:
        last = f"、最新 {self.latest}" if self.latest else ""
        return f"{self.out_dir}（取得記録 {self.manifests} 件{last}）"


def normalize(p: Path) -> Path:
    """抽出ロイド君のフォルダ・output フォルダ・manifest フォルダのどれを渡されても output を返す。"""
    p = Path(p).expanduser()
    if p.name == "manifest" and p.parent.name == "output":
        return p.parent
    if (p / "manifest").is_dir() or p.name == "output":
        return p
    if (p / "output").is_dir():
        return p / "output"
    for up in list(p.parents)[:3]:                 # output/raw/<日付> など、output の中を選んだとき
        if up.name == "output" and ((up / "manifest").is_dir() or is_app(up.parent)):
            return up
    return p


def _is_manifest_file(p: Path) -> bool:
    try:
        with open(p, encoding="utf-8") as f:
            head = f.read(4096)
    except OSError:
        return False
    return MANIFEST_SCHEMA in head


def _candidate(out_dir: Path, how: str) -> Candidate | None:
    """out_dir が抽出ロイド君の output らしければ Candidate。名前で見つけたものは取得記録が無くても候補にする。"""
    m = out_dir / "manifest"
    files: list[Path] = []
    try:
        if m.is_dir():
            files = sorted(m.glob("*.json"))
    except OSError:
        files = []
    ok = [f for f in files[-5:] if _is_manifest_file(f)]
    if files and not ok and how == "中身":
        return None
    if not files and how == "中身":
        return None
    try:
        mt = max((f.stat().st_mtime for f in files), default=-1.0)
    except OSError:
        mt = -1.0
    return Candidate(out_dir.resolve(), len(files), files[-1].stem if files else "", mt, how)


def _name_hit(name: str, names: list[str]) -> bool:
    n = name.lower()
    return any(n.startswith(x.lower()) for x in names)


def default_bases(root: Path, cfg: dict | None = None) -> list[Path]:
    """浅く探す場所（config/setup.toml の [extractor].search）。"""
    e = (cfg or {}).get("extractor", {})
    out = []
    for base in e.get("search", ["..", "~", "~/Desktop", "~/Documents", "~/Downloads"]):
        out.append((Path(root) / base) if str(base).startswith("..") else Path(base).expanduser())
    return out


def drive_roots() -> list[Path]:
    """深く探す起点: Windows は使えるドライブ全部（C:\\ D:\\ …）、それ以外はホーム。"""
    if sys.platform.startswith("win"):
        return [Path(f"{d}:/") for d in string.ascii_uppercase if os.path.exists(f"{d}:/")]
    roots = [Path.home()]
    for extra in ("/mnt", "/media", "/Volumes"):
        if os.path.isdir(extra):
            roots.append(Path(extra))
    return roots


def search(root: Path, *, deep: bool = False, names: list[str] | None = None, bases: list[Path] | None = None,
           max_depth: int = 5, time_limit: float = 60.0, first_only: bool = True,
           progress: Callable[[str], None] | None = None) -> list[Candidate]:
    """抽出ロイド君の output フォルダを探す（取得記録が新しい順）。

    浅い探し方（既定）: config/setup.toml の [extractor].search の場所の直下で、名前が names で始まるフォルダ。
    深い探し方（deep）: それに加えて、ドライブ（Windows）かホームの下を max_depth 段まで降りて、
      名前が合うフォルダか、output/manifest/*.json に抽出ロイド君の取得記録が入っているフォルダを探す。
      time_limit 秒で打ち切る（見つかった分だけ返す）。first_only（既定）なら1つ見つけた所でやめる。
      浅い探し方か、いまの設定の場所で見つかっていれば、深くは探さない。
    動作を軽くするため、探すのは設定画面のボタンか find コマンドのときだけ（collect・毎日の自動実行では探さず、
    保存した場所を読むだけ）。
    """
    root = Path(root)
    from stoppred.tools.setup_env import load_setup_config
    try:
        cfg = load_setup_config(root)
    except Exception:  # noqa: BLE001
        cfg = {}
    names = names or list(cfg.get("extractor", {}).get("names", DEFAULT_NAMES))
    found: dict[Path, Candidate] = {}

    def add(out_dir: Path, how: str) -> None:
        try:
            key = out_dir.resolve()
        except OSError:
            return
        if key in found:
            return
        c = _candidate(out_dir, how)
        if c is not None:
            found[key] = c
            if progress:
                progress(f"見つけた: {c.line()}")

    # 1. いまの設定の場所
    try:
        from stoppred.collect import extractor_out_dir, load_collect_config
        cur = extractor_out_dir(load_collect_config(root), root, tne=False)
        if (cur / "manifest").is_dir():
            add(cur, "設定")
    except Exception:  # noqa: BLE001
        pass

    # 2. 浅く: 決まった場所の直下
    for b in (bases if bases is not None else default_bases(root, cfg)):
        try:
            children = list(b.iterdir()) if b.is_dir() else []
        except OSError:
            continue
        for c in children:
            try:
                if c.is_dir() and _name_hit(c.name, names):
                    o = normalize(c)
                    if o.is_dir():
                        add(o, "名前")
            except OSError:
                continue

    # 3. 深く: ドライブ／ホームの下を降りていく（もう見つかっていれば、first_only のときは降りない）
    if deep and not (first_only and found):
        t0 = time.monotonic()
        starts = bases if bases is not None else drive_roots()
        seen: set[str] = set()
        stack: list[tuple[Path, int]] = [(s, 0) for s in reversed(starts)]
        n = 0
        while stack:
            if time.monotonic() - t0 > time_limit:
                if progress:
                    progress(f"⚠ {time_limit:g} 秒たったので打ち切りました（見つかった分だけ出します）")
                break
            d, depth = stack.pop()
            try:
                key = str(d.resolve())
            except OSError:
                continue
            if key in seen:
                continue
            seen.add(key)
            n += 1
            if progress and n % 500 == 0:
                progress(f"… {n} フォルダ見た（{d}）")
            try:
                with os.scandir(d) as it:
                    subs = [Path(e.path) for e in it if e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
            if first_only and found:
                break
            for s in subs:
                low = s.name.lower()
                if _name_hit(s.name, names):
                    o = normalize(s)
                    if o.is_dir():
                        add(o, "名前")
                    continue
                if low == "output" and (s / "manifest").is_dir():
                    add(s, "中身")
                    continue
                if depth + 1 < max_depth and low not in SKIP_DIRS and not low.startswith("."):
                    stack.append((s, depth + 1))
    return sorted(found.values(), key=lambda c: (-c.latest_mtime, str(c.out_dir)))


# ---------------------------------------------------------------------------
# 出力を調べる
# ---------------------------------------------------------------------------
@dataclass
class Inspection:
    out_dir: Path
    exists: bool = False
    manifests: int = 0
    bad_manifests: int = 0
    modes: dict[str, int] = field(default_factory=dict)
    last_by_mode: dict[str, dict[str, Any]] = field(default_factory=dict)
    first_started: str = ""
    last_finished: str = ""
    folders: list[tuple[str, int, int]] = field(default_factory=list)      # (output からの相対, ファイル数, バイト)
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)       # 論理名 → {required, name, saved_at}
    recent_days: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def missing_required(self) -> list[str]:
        return [k for k, v in self.sources.items() if v["required"] and not v.get("name") and not v.get("fallback_ok")]

    def lines(self) -> list[str]:
        out = [f"抽出ロイド君の output: {self.out_dir}"]
        if not self.exists:
            out.append("✗ フォルダが無い")
            return out
        if not self.manifests:
            out.append("✗ 取得記録（output/manifest/*.json）が無い。抽出ロイド君を一度動かすか、取得記録つきの版に更新する")
        else:
            out.append(f"取得記録 {self.manifests} 件（{self.first_started} 〜 {self.last_finished}）"
                       + (f"・読めなかったもの {self.bad_manifests} 件" if self.bad_manifests else ""))
            for m, n in sorted(self.modes.items()):
                last = self.last_by_mode.get(m, {})
                mark = "✓" if last.get("state") == "done" else "⚠"
                out.append(f"  {mark} {m}: {n} 回・最新 {last.get('started_at', '')}〜{last.get('finished_at', '')}"
                           f"（{last.get('state', '?')}・ファイル {last.get('files', 0)} 本）")
        if self.folders:
            out.append("データのフォルダ:")
            for rel, n, size in self.folders:
                out.append(f"  {rel}  {n} ファイル・{size / 1_048_576:.1f} MB")
        if self.sources:
            out.append(f"予想に使う入力（直近 {self.recent_days} 日の取得記録にあるもの）:")
            for k, v in self.sources.items():
                if v.get("name"):
                    out.append(f"  ✓ {k:22s} {v['name']}（{v.get('saved_at', '')}）")
                elif v.get("fallback_ok"):
                    out.append(f"  ✓ {k:22s} （代わりの {v['fallback']} がある）")
                else:
                    out.append(f"  {'✗' if v['required'] else '－'} {k:22s} 無い{'（必須）' if v['required'] else ''}")
        for w in self.warnings:
            out.append(f"⚠ {w}")
        if self.manifests:
            out.append("→ 必須がそろっていれば「① 予想用のデータを取り込む」（collect）で data/raw/<日付>/ に取り込めます"
                       if not self.missing_required else
                       "→ 必須の一部が直近の取得に無い: " + "・".join(self.missing_required))
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"out_dir": str(self.out_dir), "exists": self.exists, "manifests": self.manifests,
                "bad_manifests": self.bad_manifests, "modes": self.modes, "last_by_mode": self.last_by_mode,
                "first_started": self.first_started, "last_finished": self.last_finished,
                "folders": [{"path": r, "files": n, "bytes": b} for r, n, b in self.folders],
                "sources": self.sources, "missing_required": self.missing_required,
                "recent_days": self.recent_days, "warnings": self.warnings}


def _dir_stats(d: Path) -> tuple[int, int]:
    """フォルダ直下のファイル数と大きさ（下の階層までは降りない。重くしないため）。"""
    n = size = 0
    try:
        with os.scandir(d) as it:
            for e in it:
                try:
                    if e.is_file(follow_symlinks=False):
                        n += 1
                        size += e.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
    except OSError:
        pass
    return n, size


def inspect(out_dir: Path, *, root: Path | None = None, recent_days: int = 3, max_folders: int = 12) -> Inspection:
    """output の中身を調べる（読むだけ）。recent_days は「予想に使う入力」を見る取得記録の範囲（最新の取得から何日前まで）。"""
    from datetime import timedelta

    from stoppred.collect import base_name, latest_files, read_manifests
    from stoppred.core.discover import _match, load_sources

    out_dir = normalize(Path(out_dir))
    ins = Inspection(out_dir, exists=out_dir.is_dir(), recent_days=recent_days)
    if not ins.exists:
        return ins
    mdir = out_dir / "manifest"
    all_files = sorted(mdir.glob("*.json")) if mdir.is_dir() else []
    recs = read_manifests(out_dir)
    ins.manifests = len(recs)
    ins.bad_manifests = len(all_files) - len(recs)
    for r in recs:
        m = str(r.get("mode") or "?")
        ins.modes[m] = ins.modes.get(m, 0) + 1
        ins.last_by_mode[m] = {"file": r["_file"], "started_at": r.get("started_at", ""),
                               "finished_at": r.get("finished_at", ""), "state": r.get("state", ""),
                               "files": len(r.get("files") or [])}
    if recs:
        ins.first_started = str(recs[0].get("started_at", ""))
        ins.last_finished = str(max(recs, key=lambda r: r["_finished"]).get("finished_at", ""))
        if any(r.get("state") != "done" for r in recs[-3:]):
            ins.warnings.append("最近の取得記録に、終わっていない・失敗したものがある（抽出ロイド君の画面かログを確かめる）")

    # データのフォルダ（raw/<日付>/ など）。新しいものから
    subs: list[Path] = []
    try:
        for c in sorted(out_dir.iterdir()):
            if not c.is_dir() or c.name == "manifest":
                continue
            inner = [x for x in c.iterdir() if x.is_dir()]
            subs.extend(sorted(inner, reverse=True)[:max_folders] if inner else [c])
    except OSError:
        pass
    for s in subs[:max_folders * 2]:
        n, size = _dir_stats(s)
        ins.folders.append((s.relative_to(out_dir).as_posix(), n, size))
    loose = [p for p in out_dir.glob("*") if p.is_file()]
    if loose:
        ins.folders.append((".（直下）", len(loose), sum(p.stat().st_size for p in loose)))

    # 予想に使う入力が直近の取得にあるか
    if recs and root is not None:
        try:
            sources, scfg = load_sources(Path(root) / "config" / "sources.toml")
        except Exception as e:  # noqa: BLE001
            ins.warnings.append(f"config/sources.toml が読めない: {e}")
            return ins
        ignore = list(scfg.get("ignore", {}).get("patterns", []))
        newest = max(r["_started"] for r in recs)
        recent = [r for r in recs if r["_started"] >= newest - timedelta(days=recent_days)]
        picked = latest_files(recent)
        for k, s in sources.items():
            hit = None
            for e in reversed(picked):
                name = base_name(Path(e["path"]).name)
                if any(_match(name, p) for p in ignore) and k != "limit_master_night":
                    continue
                if any(_match(name, p) for p in s.patterns):
                    hit = e
                    break
            ins.sources[k] = {"required": s.required, "name": Path(hit["path"]).name if hit else "",
                              "saved_at": str(hit.get("saved_at") or "") if hit else "",
                              "fallback": s.fallback or ""}
        for k, v in ins.sources.items():
            fb = v.get("fallback")
            v["fallback_ok"] = bool(not v["name"] and fb and ins.sources.get(fb, {}).get("name"))
    return ins


# ---------------------------------------------------------------------------
# 足りない分を抽出ロイド君に取らせる（自動抽出）
# ---------------------------------------------------------------------------
@dataclass
class ExtractRun:
    mode: str
    command: list[str]
    cwd: str
    exit_code: int | None = None      # None = 動かせなかった
    seconds: float = 0.0
    message: str = ""

    def line(self) -> str:
        if self.exit_code is None:
            return f"✗ 抽出ロイド君 {self.mode}: 動かせなかった（{self.message}）"
        mark = "✓" if self.exit_code == 0 else "✗"
        return f"{mark} 抽出ロイド君 {self.mode}: 終了コード {self.exit_code}（{self.seconds:.0f} 秒）{self.message}"


APP_ENTRIES = (("start_all.bat",), ("起動.bat",), ("tools", "launcher.py"))
_FIND_EVERY = 600.0
_found_app: dict[tuple[str, ...], tuple[float, str]] = {}


def is_app(d: str | Path) -> bool:
    """抽出ロイド君の本体のフォルダか（cli.py と起動の入口がある）。T_N_E や output はここで外れる。"""
    d = Path(d)
    return (d / "cli.py").is_file() and any(d.joinpath(*e).is_file() for e in APP_ENTRIES)


def find_app(root: str | Path, wrong: str | Path) -> Path | None:
    """wrong（本体ではないフォルダ）の代わりに、抽出ロイド君の本体を探す。
    「設定 → つながり」のフォルダ → wrong の上のフォルダ → 仲良し君・wrong の隣（1段だけ。PC 全体は探さない）。
    隣に何個もあれば、取得記録が一番新しいもの。結果は 10 分覚えておく（軽くするため）。"""
    root, wrong = Path(root), Path(wrong)
    try:
        from stoppred.links import links_config
        given = links_config(root)["extractor_dir"]
    except Exception:  # noqa: BLE001
        given = ""
    key = (str(root), str(wrong), given)
    hit = _found_app.get(key)
    now = time.monotonic()
    if hit and (is_app(hit[1]) if hit[1] else now - hit[0] < _FIND_EVERY):
        return Path(hit[1]) if hit[1] else None
    ups = list(wrong.parents)[:4]
    near = [p for p in (Path(given) if given else None, *ups) if p is not None and is_app(p)]
    if not near:
        kids: set[Path] = set()
        for par in {root.parent, *ups[:2]}:
            try:
                kids |= {k for k in par.iterdir() if not k.name.startswith(".") and is_app(k)}
            except OSError:
                continue

        def newest(d: Path) -> tuple[float, str]:
            try:
                return (d / "output" / "manifest").stat().st_mtime, str(d)
            except OSError:
                return 0.0, str(d)
        near = sorted(kids, key=newest, reverse=True)
    _found_app[key] = (now, str(near[0]) if near else "")
    return near[0] if near else None


def extractor_app_dir(out_dir: Path, cfg: dict[str, Any] | None = None, root: Path | None = None) -> Path:
    """抽出ロイド君の本体のフォルダ（cli.py がある所）。[auto_extract].app_dir が無ければ output の1つ上。
    そこが本体でなければ（設定に T_N_E の受け渡しフォルダや output の中の日付フォルダが入っている）本体を探す。"""
    d = _configured_app_dir(out_dir, cfg, root)
    if root is None or (d / "cli.py").is_file():
        return d
    return find_app(root, d) or d


def _configured_app_dir(out_dir: Path, cfg: dict[str, Any] | None, root: Path | None) -> Path:
    raw = str(((cfg or {}).get("auto_extract") or {}).get("app_dir", "") or "")
    if raw:
        p = Path(raw).expanduser()
        return p if p.is_absolute() or root is None else (Path(root) / p).resolve()
    from stoppred.tne import is_extractor_out
    if root is not None and is_extractor_out(out_dir):
        # T_N_E/抽出ロイド君out から読んでいるときは、本体の場所は設定の output の1つ上（T_N_E の1つ上ではない）
        try:
            from stoppred.collect import extractor_out_dir
            return extractor_out_dir(cfg or {}, Path(root), tne=False).parent
        except Exception:  # noqa: BLE001
            pass
    return Path(out_dir).parent


def extractor_python(app_dir: Path) -> str:
    """抽出ロイド君を動かす Python。抽出ロイド君の .venv があればそれ、無ければこの Python。"""
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python", "venv/Scripts/python.exe", "venv/bin/python"):
        p = Path(app_dir) / rel
        if p.exists():
            return str(p)
    return sys.executable


def modes_for(missing: list[str], lacking_modes: list[str], purpose: str, cfg: dict[str, Any]) -> list[str]:
    """足りない論理名・取得記録の無いモードから、抽出ロイド君に流すモードの並びを決める（重複なし・設定の順）。"""
    ae = cfg.get("auto_extract") or {}
    default = str(ae.get(f"{purpose}_mode", "batch_stop_pre" if purpose == "predict" else "batch_stop"))
    table = dict(ae.get("modes") or {})
    out: list[str] = []
    for m in [*lacking_modes, *[str(table.get(k, default)) for k in missing]]:
        if m and m not in out:
            out.append(m)
    return out


def run_extraction(out_dir: Path, modes: list[str], *, cfg: dict[str, Any], root: Path | None = None,
                   runner: Callable[..., Any] | None = None,
                   progress: Callable[[str], None] | None = None) -> list[ExtractRun]:
    """抽出ロイド君を [auto_extract].command で1モードずつ流す（既定 python cli.py run --mode <モード>）。"""
    import subprocess

    ae = cfg.get("auto_extract") or {}
    app = extractor_app_dir(out_dir, cfg, root)
    tmpl = list(ae.get("command") or ["{python}", "cli.py", "run", "--mode", "{mode}"])
    timeout = float(ae.get("timeout_min", 240)) * 60
    run = runner or subprocess.run
    py = extractor_python(app)
    done: list[ExtractRun] = []
    for mode in modes:
        cmd = [str(x).replace("{python}", py).replace("{mode}", mode).replace("{out}", str(out_dir))
               for x in tmpl]
        r = ExtractRun(mode, cmd, str(app))
        if not app.is_dir():
            r.message = f"抽出ロイド君のフォルダが無い: {app}（[auto_extract].app_dir で指定できる）"
            done.append(r)
            continue
        if progress:
            progress(f"抽出ロイド君に {mode} を取らせます: {' '.join(cmd)}（{app}）")
        t0 = time.monotonic()
        try:
            cp = run(cmd, cwd=str(app), timeout=timeout)
            r.exit_code = int(getattr(cp, "returncode", 0) or 0)
        except FileNotFoundError as e:
            r.message = str(e)
        except subprocess.TimeoutExpired:
            r.exit_code = 124
            r.message = f"（{timeout / 60:g} 分で打ち切り）"
        except OSError as e:
            r.message = str(e)
        r.seconds = time.monotonic() - t0
        if progress:
            progress(r.line())
        done.append(r)
    return done


# ---------------------------------------------------------------------------
# コマンド（python -m stoppred extractor …）
# ---------------------------------------------------------------------------
def cli(args, root: Path) -> int:
    from stoppred import koyashi as K
    action = args.action
    if action in ("koyashi-auto", "koyashi-only", "koyashi-off"):
        m = {"koyashi-auto": "auto", "koyashi-only": "koyashi", "koyashi-off": "files"}[action]
        p = save_settings(root, koyashi=m)
        print(f"受け取り方を「{K.MODE_TEXT[m]}」にしました → {p}")
        return 0
    if action == "koyashi-check":
        lines = K.check()
        print("\n".join(lines))
        return 1 if any(s.startswith("✗") for s in lines) else 0
    if action == "show":
        st = load_settings(root)
        from stoppred.collect import extractor_out_dir, load_collect_config
        try:
            p = extractor_out_dir(load_collect_config(root), root)
            where = f"{p}{'' if p.is_dir() else '（フォルダが無い）'}"
        except Exception as e:  # noqa: BLE001
            where = f"決まっていない（{e}）"
        print(f"抽出ロイド君のデータを使う: {'はい' if st.use_extractor else 'いいえ（collect は何もしない）'}")
        print(f"足りない分を自動で抽出させる: {'はい' if st.auto_extract else 'いいえ'}")
        print(f"足りないデータだけを取らせる: {'はい' if st.gapfill else 'いいえ'}")
        print(f"☆の解除時刻のために1分足を取らせる: {'はい' if st.release_times else 'いいえ'}")
        print(f"受け取り方: {K.MODE_TEXT[st.koyashi]}")
        print(f"output フォルダ: {where}")
        print(f"設定ファイル: {_local_path(root)}")
        return 0
    if action in ("on", "off"):
        p = save_settings(root, use_extractor=(action == "on"))
        print(f"抽出ロイド君のデータを{'使う' if action == 'on' else '使わない'}ように保存しました → {p}")
        return 0
    if action in ("auto-on", "auto-off"):
        p = save_settings(root, auto_extract=(action == "auto-on"))
        print(f"足りない分の自動抽出を{'する' if action == 'auto-on' else 'しない'}ように保存しました → {p}")
        return 0
    if action in ("gap-on", "gap-off"):
        p = save_settings(root, gapfill=(action == "gap-on"))
        print(f"予想・答え合わせに足りないデータだけを抽出ロイド君に取らせるのを"
              f"{'する' if action == 'gap-on' else 'しない'}ように保存しました → {p}")
        return 0
    if action in ("release-on", "release-off"):
        p = save_settings(root, release_times=(action == "release-on"))
        print(f"答え合わせで☆の銘柄だけ1分足を抽出ロイド君に取らせ、解除時刻を備考に入れるのを"
              f"{'する' if action == 'release-on' else 'しない'}ように保存しました → {p}")
        return 0
    if action == "set":
        if not args.path:
            print("--path で output フォルダ（か抽出ロイド君のフォルダ）を渡してください")
            return 1
        o = normalize(Path(args.path))
        if not o.is_dir():
            print(f"フォルダが無い: {o}")
            return 1
        p = save_settings(root, extractor_out=o)
        print(f"output フォルダを {o} にしました → {p}")
        return 0
    if action == "find":
        print("抽出ロイド君を探しています" + ("（ドライブ全体。少し時間がかかります）" if args.deep else "") + " …")
        cands = search(root, deep=args.deep, time_limit=args.time_limit, first_only=not args.all, progress=print)
        if not cands:
            print("見つかりませんでした。" + ("" if args.deep else "--deep を付けるとドライブ全体を探します。"))
            return 1
        print("候補（取得記録が新しい順）:")
        for i, c in enumerate(cands, 1):
            print(f"  {i}. {c.line()}  [{c.how}]")
        if args.save:
            p = save_settings(root, extractor_out=cands[0].out_dir, use_extractor=True)
            print(f"1 番目を使うように保存しました → {p}")
        return 0
    if action == "inspect":
        if args.path:
            o = normalize(Path(args.path))
        else:
            from stoppred.collect import extractor_out_dir, load_collect_config
            o = extractor_out_dir(load_collect_config(root), root)
        ins = inspect(o, root=root, recent_days=args.days)
        if args.json:
            print(json.dumps(ins.to_dict(), ensure_ascii=False, indent=1))
        else:
            print("\n".join(ins.lines()))
        return 0 if ins.manifests else 1
    raise ValueError(action)


__all__ = ["Candidate", "ExtractRun", "Inspection", "LinkSettings", "cli", "drive_roots", "extractor_app_dir",
           "inspect", "is_enabled", "load_settings", "modes_for", "normalize", "run_extraction", "save_settings",
           "search"]
