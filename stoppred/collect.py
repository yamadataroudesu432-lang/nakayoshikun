"""抽出ロイド君の取得記録から予想日のフォルダを作る（python -m stoppred collect）。

抽出ロイド君（extractor-droid-no1）は、実行ごとに保存したファイルの一覧を
output/manifest/<開始日時>_<モード>.json に残す（schema "extractor-manifest/1"）。
原本は output/raw/<保存した瞬間の日付>/ に入るので、フォルダ名は「何日の相場向けか」を表さず、
夜の取得が0時をまたぐと1回分が2つのフォルダに分かれる。ここでは取得記録だけを頼りに:

  1. 予想日 T の前営業日 D の [predict].from（既定 15:30）以降に始まり、T の [predict].until
     （既定 08:30）までに終わった取得を集める（それより後の取得は答えが混ざるので使わない）
  2. 同じファイル（版の印 __HHMMSS_xxxxxxxx を除いた名前）は一番新しく保存したものだけ、
     表（抽出roid君1号_<モード>_<日時>.xlsx）は全部
  3. config/sources.toml のどれかの論理名に当たるものだけを data/raw/T/ にコピーする
  4. JAX 全銘柄_ナイト を D の夜間（[limit_master].night_from 以降）に取っていれば、
     それを T のマスター（limit_master）に固定する（collect.json の pins。discover が読む）
  5. 集め始めに collect.json の state を collecting にし、終わったら done（必要な取得記録がまだ無ければ waiting）にする。
     予想・見張り役は done になるまで読まない（core/ready.py）

答え合わせ（--for judge）は、T の [judge].from 以降に始まった取得から quote_today・labels_daily に
当たるもの（当日の jpxquote・日報）だけを同じフォルダに足す。予想に使ったファイルは上書きしない。

ここでは中身を読まない。日付が合っているかは predict の日付照合（E01・E10）が確かめる。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from stoppred.core.datefmt import default_raw
from typing import Any

from stoppred.contracts import EXIT_MISSING_INPUT, EXIT_OK, MissingInputError
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.discover import COLLECT_FILE, COLLECT_JUDGE_FILE, _match, discover, load_sources
from stoppred.core.io_utils import md5_of
from stoppred.core.ready import COLLECTING, DONE, OLD_MARKER, WAITING, input_files

MANIFEST_SCHEMA = "extractor-manifest/1"
COLLECT_SCHEMA = "stoppred-collect/1"
ENV_EXTRACTOR_OUT = "STOPPRED_EXTRACTOR_OUT"
_VERSION_MARK = re.compile(r"^(?P<stem>.*)__\d{6}_[0-9a-f]{8}(?P<ext>\.[^.]+)$")
_NIGHT_MASTER = ("jax_JAX_全銘柄_ナイト*.csv", "jax_全銘柄_ナイト*.csv")


@dataclass
class CollectResult:
    exit_code: int
    raw_dir: Path
    copied: list[dict[str, Any]] = field(default_factory=list)
    pins: dict[str, str] = field(default_factory=dict)
    manifests: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    ready: bool = False
    lacking_modes: list[str] = field(default_factory=list)   # 範囲内に取得記録が無かったモード
    skipped: bool = False                                     # 設定（use_extractor = false）で何もしなかった
    extract_runs: list[str] = field(default_factory=list)     # 足りない分を抽出ロイド君に取らせた記録
    folder_lines: list[str] = field(default_factory=list)     # 抽出ロイド君の data・output の日付フォルダから読んだ記録
    source: str = "ファイル"                                   # どこから読んだか（ファイル／肥し。stoppred/koyashi.py）
    given_missing: dict[str, str] = field(default_factory=dict)  # 人が指定したのに無いファイル（入力 → それを作る取得モード。不明なら空）
    failed: bool = False                                      # 肥しだけの設定で、肥しから受け取れなかった（何も書いていない）

    def lines(self) -> list[str]:
        out = [f"フォルダ: {self.raw_dir}"]
        if self.skipped:
            return out + [f"－ {w}" for w in self.warnings]
        out.append(f"読んだ所: {self.source}")
        out += self.extract_runs
        out += self.folder_lines
        for m in self.manifests:
            out.append(f"取得記録 {m['file']}  {m['mode']}  {m['started_at']}〜{m['finished_at']}  {m['state']}")
            for w in m.get("warnings") or []:
                out.append(f"  ⚠ {w}")
        for c in self.copied:
            out.append(f"✓ {c['name']}  ← {c['src']}（{c['saved_at']}・{c['mode']}）")
        for k, v in self.pins.items():
            out.append(f"📌 {k} は {v} を使う")
        for w in self.warnings:
            out.append(f"⚠ {w}")
        for k in self.missing:
            out.append(f"✗ 必須の {k} に当たるファイルが無い")
        out.append("集め終わった（予想に使える）" if self.ready else "まだ集め終わっていない（予想には読ませない）")
        return out


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
LOCAL_CONFIG = "collect.local.toml"   # この PC だけの上書き（setup が書く。git には入れない）


def load_collect_config(root: Path) -> dict[str, Any]:
    """config/collect.toml を読み、config/collect.local.toml があれば上から重ねる（表は1段だけ混ぜる）。"""
    path = root / "config" / "collect.toml"
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    local = root / "config" / LOCAL_CONFIG
    if local.exists():
        with open(local, "rb") as f:
            for k, v in tomllib.load(f).items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k] = {**cfg[k], **v}
                else:
                    cfg[k] = v
    return cfg


def extractor_out_dir(cfg: dict[str, Any], root: Path, given: str | Path | None = None, *, tne: bool = True) -> Path:
    """抽出ロイド君の output（取得記録 manifest/ がある所）。tne=False なら T_N_E を見ず、設定の場所だけ
    （設定画面に出す・保存する場所、抽出ロイド君の本体の場所を決めるとき）。"""
    if tne and not given and not os.environ.get(ENV_EXTRACTOR_OUT):
        # T_N_E/抽出ロイド君out に取得記録があればそこを読む（「取りに行くときはツール名out」。stoppred/tne.py）
        from stoppred.tne import extractor_out
        t = extractor_out(root)
        if t is not None:
            return t
    raw = given or os.environ.get(ENV_EXTRACTOR_OUT) or cfg.get("extractor_out") or ""
    if not raw:
        raise MissingInputError("抽出ロイド君の output フォルダが決まっていない"
                                f"（--extractor-out・環境変数 {ENV_EXTRACTOR_OUT}・config/{LOCAL_CONFIG}・config/collect.toml の extractor_out）")
    p = Path(raw).expanduser()
    p = p if p.is_absolute() else (root / p).resolve()
    if not given and p.is_dir() and not (p / "manifest").is_dir():
        from stoppred.extractor import normalize           # 設定に output/raw/<日付> などが入っていても output を読む
        return normalize(p)
    return p


def _at(d: date, hhmm: str) -> datetime:
    h, m = str(hhmm).split(":")
    return datetime(d.year, d.month, d.day, int(h), int(m))


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        t = datetime.fromisoformat(str(s))
    except ValueError:
        return None
    return t.replace(tzinfo=None) if t.tzinfo else t


# ---------------------------------------------------------------------------
# 取得記録を読む
# ---------------------------------------------------------------------------
def read_manifests(out_dir: Path) -> list[dict[str, Any]]:
    """output/manifest/*.json を読む。形が違うもの・書きかけ（.tmp）は飛ばす。"""
    d = out_dir / "manifest"
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict) or rec.get("schema") != MANIFEST_SCHEMA:
            continue
        rec["_file"] = p.name
        rec["_started"] = _ts(rec.get("started_at"))
        rec["_finished"] = _ts(rec.get("finished_at"))
        if rec["_started"] is None or rec["_finished"] is None:
            continue
        out.append(rec)
    out.sort(key=lambda r: (r["_started"], r["_file"]))
    return out


def in_window(recs: list[dict[str, Any]], start: datetime, end: datetime | None) -> list[dict[str, Any]]:
    return [r for r in recs if r["_started"] >= start and (end is None or r["_finished"] <= end)]


def file_key(entry: dict[str, Any]) -> str:
    """同じファイルかどうかの鍵。原本は版の印（__HHMMSS_ハッシュ8桁）を除いた名前、表は名前そのもの。"""
    name = Path(entry["path"]).name
    if entry.get("kind") == "export":
        return f"export:{name}"
    m = _VERSION_MARK.match(name)
    return f"file:{m.group('stem')}{m.group('ext')}" if m else f"file:{name}"


def base_name(name: str) -> str:
    m = _VERSION_MARK.match(name)
    return f"{m.group('stem')}{m.group('ext')}" if m else name


def latest_files(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """鍵ごとに一番新しく保存したものを1本（同じ時刻なら後の取得記録）。"""
    best: dict[str, dict[str, Any]] = {}
    for r in recs:
        for f in r.get("files") or []:
            if not f.get("path"):
                continue
            e = dict(f, _manifest=r["_file"], _saved=_ts(f.get("saved_at")) or r["_finished"])
            k = file_key(e)
            if k not in best or e["_saved"] >= best[k]["_saved"]:
                best[k] = e
    return sorted(best.values(), key=lambda e: (e["_saved"], e["path"]))


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------
def _wanted(name: str, sources: dict, ignore: list[str], logicals: list[str] | None) -> bool:
    if any(s.is_given(name) for k, s in sources.items() if logicals is None or k in logicals):
        return True                                        # 人が指定したファイルは、無視リストより優先
    if any(_match(name, p) for p in ignore):
        return False
    for k, s in sources.items():
        if logicals is not None and k not in logicals:
            continue
        if any(_match(name, p) for p in s.patterns):
            return True
    return False


def _copy(src: Path, dst: Path) -> bool:
    """コピーする。同じ中身がもうあれば何もしない（False）。mtime は元のまま（discover が新しさに使う）。"""
    if dst.exists() and dst.stat().st_size == src.stat().st_size and md5_of(dst) == md5_of(src):
        return False
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return True


def _resolve(out_dir: Path, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else out_dir / rel


class _Limit:
    """予想の取り込みにかけてよい時間の残り（--wait-min の合計。KI-39）。待った分と、取らせるのにかかった分を引く。

    min が 0 以下のとき・答え合わせのときは None（決めない。前と同じ）を返す。
    """

    def __init__(self, minutes: float, purpose: str, sleep):
        self.minutes = minutes if purpose == "predict" and minutes > 0 else None
        self._sleep, self._slept, self._t0 = sleep, 0.0, time.monotonic()

    def sleep(self, sec: float) -> None:
        self._sleep(sec)
        self._slept += sec

    def left(self) -> float | None:
        if self.minutes is None:
            return None
        return max(0.0, self.minutes - max(self._slept, time.monotonic() - self._t0) / 60)


def _fetch(run, items: list, cfg: dict[str, Any], limit: _Limit) -> tuple[list, list[str]]:
    """items を1つずつ run([item], cfg) で取らせる。残り時間があるときだけ始め、残り時間で打ち切る。(記録, 始めなかったもの)"""
    if limit.minutes is None:
        return run(items, cfg), []
    done, skipped = [], []
    for x in items:
        left = limit.left()
        if left < 1:
            skipped.append(x if isinstance(x, str) else x.label())
            continue
        ae = dict(cfg.get("auto_extract") or {})
        ae["timeout_min"] = min(float(ae.get("timeout_min", 240)), left)
        done += run([x], {**cfg, "auto_extract": ae})
    return done, skipped


def run_collect(target_date: date | str, *, purpose: str = "predict", root: str | Path | None = None,
                extractor_out: str | Path | None = None, raw_dir: str | Path | None = None,
                now: datetime | None = None, wait_min: float = 0, write: bool = True,
                force: bool = False, poll_sec: float = 60, sleep=time.sleep,
                auto_extract: bool | None = None, extract_runner=None, fetch_given: bool = False) -> CollectResult:
    """抽出ロイド君の取得記録から集める。

    設定 use_extractor = false（メイン画面の「設定」・python -m stoppred extractor off）なら何もしない
    （--extractor-out を渡したときは使う）。
    集めても必須が足りない・必要な取得記録が無いとき、auto_extract（None なら設定 [auto_extract].enabled）が
    真なら、抽出ロイド君に足りない分のモードを流させて（python cli.py run --mode …）もう一度集める。
    予想の範囲（T の [predict].until）を過ぎていたら答えが混ざるので流さない。
    fetch_given=True なら、人が指定したファイル（config/inputs.local.toml）が無いときも、足りないものとして取らせる
    （自動の取り込みでは使わない。名前のまちがいで毎回長い取得をくり返さないため）。
    予想のときの wait_min は、待つ・取らせる・集め直すの合計（過ぎたら、その時点のデータで終わる。KI-39）。
    """
    from stoppred.api import ROOT

    root = Path(root) if root else ROOT
    cfg = load_collect_config(root)
    t = to_date(target_date)
    if not cfg.get("use_extractor", True) and extractor_out is None and not os.environ.get(ENV_EXTRACTOR_OUT):
        raw = Path(raw_dir) if raw_dir else root / "data" / "raw" / t.isoformat()
        return CollectResult(EXIT_OK, raw, skipped=True,
                             warnings=["設定で抽出ロイド君のデータを使わないことになっているので、何もしない"
                                       f"（使うときはメイン画面の「設定」か python -m stoppred extractor on。config/{LOCAL_CONFIG}）"])
    auto = bool((cfg.get("auto_extract") or {}).get("enabled", False)) if auto_extract is None else auto_extract
    limit = _Limit(wait_min, purpose, sleep)
    first = wait_min
    if auto and write and limit.minutes is not None:
        # 足りない分を取らせる時間を残して、いったん集める（最後まで待つと、取らせる時間が無くなる）
        first = wait_min - min(float((cfg.get("auto_extract") or {}).get("reserve_min", 10)), wait_min / 3)
    kw = dict(purpose=purpose, root=root, extractor_out=extractor_out, raw_dir=raw_dir, now=now, wait_min=first,
              write=write, force=force, poll_sec=poll_sec, sleep=limit.sleep)
    res = _collect_and_fetch(target_date, t, cfg, auto, limit, extract_runner, kw, fetch_given)
    left = limit.left()
    if first < wait_min and res.lacking_modes and not res.failed and left > 0:
        # 取らせても（取らせられなくても）取得記録がまだ無い。残りの時間だけ待つ
        again = _collect_from(target_date, **{**kw, "wait_min": left})
        again.extract_runs = res.extract_runs
        if again.lacking_modes:
            again.warnings += [w for w in res.warnings if w not in again.warnings]
        return again
    return res


def _collect_and_fetch(target_date: date | str, t: date, cfg: dict[str, Any], auto: bool, limit: _Limit,
                       extract_runner, kw: dict[str, Any], fetch_given: bool = False) -> CollectResult:
    """1回集め、足りなければ抽出ロイド君に取らせて集め直す（run_collect の中身）。"""
    purpose, root, extractor_out, now, write = (kw[k] for k in ("purpose", "root", "extractor_out", "now", "write"))
    res = _collect_from(target_date, **kw)
    from stoppred import gapfill as G
    gap = G.is_enabled(cfg)
    given = [k for k in res.given_missing if k not in res.missing] if fetch_given else []
    if not write or res.failed or (res.ready and not res.missing and not res.lacking_modes and not given):
        return res
    if not auto:
        if gap and (res.missing or res.lacking_modes):
            # 取りに行かない。何が足りないか・何を取ればよいかだけを残す（軽い。表を引くだけ）
            _gap_note(res, list(res.missing), purpose, cfg,
                      "抽出ロイド君の自動抽出が切なので取りに行かない"
                      "（取りに行くならメイン画面の「設定」→「抽出ロイド君」か python -m stoppred extractor auto-on）")
        return res
    short = list(res.missing) + given
    if purpose == "judge" and not res.copied:
        short = list((cfg.get("judge") or {}).get("logicals", ["quote_today", "labels_daily"]))
    if not short and not res.lacking_modes:
        return res
    if any("手で置いたフォルダ" in w for w in res.warnings):
        return res
    from stoppred import extractor as X
    clock = now or datetime.now()
    if purpose == "predict":
        end = _at(t, (cfg.get("predict") or {}).get("until", "08:30"))
        if clock > end:
            res.warnings.append(f"足りない分の自動抽出はしない（{end:%m/%d %H:%M} を過ぎて取ると答えが混ざるため）")
            return res
    elif clock < _at(t, (cfg.get("judge") or {}).get("from", "15:30")):
        res.warnings.append("足りない分の自動抽出はしない（答え合わせの取得は当日の大引け後から）")
        return res
    out_dir = extractor_out_dir(cfg, root, extractor_out)
    if limit.minutes is not None:
        kw = {**kw, "wait_min": 0}                          # 取らせた後の集め直しでは、もう一度は待たない（残りは run_collect が待つ）
    if not gap:
        named = {k: m for k, m in res.given_missing.items() if m and k in short}
        rest = [k for k in short if k not in named]
        modes = X.modes_for(rest, res.lacking_modes, purpose, cfg) if rest or not named else []
        modes += [m for m in dict.fromkeys(named.values()) if m not in modes]
        runs, skipped = _fetch(lambda m, c: X.run_extraction(out_dir, m, cfg=c, root=root, runner=extract_runner),
                               modes, cfg, limit)
        lines = [f"足りない（{'・'.join(short + res.lacking_modes)}）ので抽出ロイド君に取らせた:"] + \
                ["  " + r.line() for r in runs] + _skipped_lines(skipped)
        if not any(r.exit_code == 0 for r in runs):
            res.extract_runs = lines
            return res
        again = _collect_from(target_date, **kw)
        again.extract_runs = lines
        return again
    return _gapfill(res, target_date, short, purpose, cfg, root, out_dir, extract_runner, limit, kw)


def _skipped_lines(skipped: list[str]) -> list[str]:
    return [f"  － {x}: 待ち時間の上限になったので取らせなかった（今あるデータで進む）" for x in skipped]


def _gap_note(res: CollectResult, short: list[str], purpose: str, cfg: dict[str, Any], why: str) -> None:
    """取りに行かないときに、何が足りないか・何を取ればよいかだけを表示と .gapfill.json に残す。"""
    from stoppred import gapfill as G

    if any("手で置いたフォルダ" in w for w in res.warnings):
        return
    parts = G.plan(short, res.lacking_modes, purpose, cfg, given=res.given_missing)
    if not parts:
        return
    res.warnings.append(f"足りない: {'・'.join(short + res.lacking_modes)}。取ればよいのは "
                        f"{'、'.join(p.label() for p in parts)}。{why}")
    G.record(res.raw_dir, purpose, parts, [], note=why)


def _gapfill(res: CollectResult, target_date, short: list[str], purpose: str, cfg: dict[str, Any], root: Path,
             out_dir: Path, extract_runner, limit: _Limit, kw: dict[str, Any]) -> CollectResult:
    """足りないデータだけを抽出ロイド君に取らせて集め直す（stoppred/gapfill.py、[gapfill]）。"""
    from stoppred import extractor as X
    from stoppred import gapfill as G

    st = G.settings(cfg)
    app = X.extractor_app_dir(out_dir, cfg, root)
    lines: list[str] = []
    waited = ""
    if extract_runner is None and not (app / "cli.py").is_file():
        _gap_note(res, short, purpose, cfg, f"抽出ロイド君の本体 cli.py が無いので取りに行かない: {app}"
                                            "（[auto_extract].app_dir で場所を指定できる）")
        return res
    if st["wait_running"] and extract_runner is None:
        # 抽出ロイド君がいま取得中なら、終わってから集め直す（同じものを2回取らせない）
        left = limit.left()
        max_min = st["wait_max_min"] if left is None else min(st["wait_max_min"], left)
        did, waited = G.wait_idle(app, max_sec=max_min * 60, sleep=limit.sleep)
        if did:
            lines.append(f"抽出ロイド君が {waited} を取得中だったので、終わるのを待って集め直した")
            res = _collect_from(target_date, **kw)
            short = list(res.missing) + [k for k in short if k in res.given_missing and k not in res.missing]
            if purpose == "judge" and not res.copied:
                short = list((cfg.get("judge") or {}).get("logicals", ["quote_today", "labels_daily"]))
            if not short and not res.lacking_modes:
                res.extract_runs = lines
                return res
    parts = G.plan(short, res.lacking_modes, purpose, cfg, given=res.given_missing)
    if not parts:
        res.extract_runs = lines
        return res
    runs, skipped = _fetch(lambda p, c: G.run_parts(out_dir, p, cfg=c, root=root, runner=extract_runner),
                           parts, cfg, limit)
    lines += [f"足りないデータだけを抽出ロイド君に取らせた（足りない: {'・'.join(short + res.lacking_modes)}）:"] + \
             [f"  → {p.label()}" for p in parts] + ["  " + r.line() for r in runs] + _skipped_lines(skipped)
    G.record(res.raw_dir, purpose, parts, runs, waited)
    if not any(r.exit_code == 0 for r in runs):
        res.extract_runs = lines
        return res
    again = _collect_from(target_date, **kw)
    if again.missing:
        lines.append(f"  まだ足りない: {'・'.join(again.missing)}（代用できるものは予想のときに代用する）")
    again.extract_runs = lines
    return again


def _lack(r: CollectResult) -> tuple[bool, int, int]:
    """足りなさ（1つも集まらない → 必須の入力 → 必要な取得記録 の順に比べる）。足りていれば (False, 0, 0)。"""
    return not r.copied and not r.ready, len(r.missing), len(r.lacking_modes)


def _collect_from(target_date: date | str, **kw) -> CollectResult:
    """設定 [koyashi].mode に従って、肥しの窓口かファイルから集める。

    1回の集めでは、取得記録の分を肥しとファイルで混ぜない。肥しが使えない・足りないときは、ファイルから全部集め直す。
    --extractor-out・環境変数で場所を渡されたときは、その場所を読む（肥しは使わない）。
    """
    from stoppred import koyashi as K

    root = kw["root"]
    mode = K.settings(load_collect_config(root))["mode"]
    if mode == "files" or kw.get("extractor_out") or os.environ.get(ENV_EXTRACTOR_OUT):
        return _collect_once(target_date, **kw)
    t0 = time.monotonic()
    try:
        res, why = _collect_once(target_date, koyashi=True, **kw), ""
    except K.KoyashiError as e:
        res, why = None, str(e)
    if mode == "koyashi":
        if res is None:
            raw = Path(kw["raw_dir"]) if kw.get("raw_dir") else default_raw(root, to_date(target_date))
            res = CollectResult(EXIT_MISSING_INPUT, raw, source=K.KoyashiSource.name, failed=True,
                                warnings=[f"{why}。設定が「肥しだけ」なので集めていない"])
        return res
    if res is not None and not any(_lack(res)):
        return res
    if res is None:
        # 肥しを待った分は、待ち時間から引く
        left = max(0.0, kw["wait_min"] - (time.monotonic() - t0) / 60)
        alt = _collect_once(target_date, **{**kw, "wait_min": left})
        alt.warnings.insert(0, f"{why}。今までどおりファイルから集めた")
        return alt
    short = "・".join(res.missing + res.lacking_modes) or "使うファイルが無い"
    alt = _collect_once(target_date, **{**kw, "wait_min": 0})
    if _lack(res) > _lack(alt):
        alt.warnings.insert(0, f"肥しでは足りなかった（{short}）ので、ファイルから集め直した")
    elif _lack(alt) > _lack(res):
        try:
            res = _collect_once(target_date, koyashi=True, **{**kw, "wait_min": 0})
        except K.KoyashiError as e:
            alt.warnings.insert(0, f"{e}。今までどおりファイルから集めた")
            return alt
        return res
    return alt


def _collect_once(target_date: date | str, *, purpose: str = "predict", root: str | Path | None = None,
                  extractor_out: str | Path | None = None, raw_dir: str | Path | None = None,
                  now: datetime | None = None, wait_min: float = 0, write: bool = True,
                  force: bool = False, poll_sec: float = 60, sleep=time.sleep, koyashi: bool = False) -> CollectResult:
    from stoppred import koyashi as K
    from stoppred.api import ROOT

    root = Path(root) if root else ROOT
    t = to_date(target_date)
    cal = Calendar.load(root / "config" / "holidays.csv")
    cal.require_business_day(t)
    d = cal.prev_business_day(t)
    cfg = load_collect_config(root)
    out_dir = extractor_out_dir(cfg, root, extractor_out)
    raw = Path(raw_dir) if raw_dir else default_raw(root, t)
    res = CollectResult(EXIT_OK, raw)
    if not koyashi and not (out_dir / "manifest").is_dir():
        # 抽出ロイド君とつないでいない（手でファイルを置く運用）。待っても来ないので待たない
        res.warnings.append(f"抽出ロイド君の取得記録のフォルダが無い: {out_dir / 'manifest'}"
                            "（抽出ロイド君を取得記録つきの版に更新したか、output の場所が合っているか確かめる）")
        wait_min = 0
    if purpose not in ("predict", "judge"):
        raise ValueError(f"--for は predict か judge（{purpose}）")
    sec = cfg.get(purpose, {})
    if purpose == "predict":
        start = _at(d, sec.get("from", "15:30"))
        end = _at(t, sec.get("until", "08:30"))
        logicals = None
    else:
        start = _at(t, sec.get("from", "15:30"))
        end = None
        logicals = list(sec.get("logicals", ["quote_today", "labels_daily"]))
    require = list(sec.get("require_modes", []))
    clock = (lambda: now) if now else datetime.now
    source = K.open_source(cfg, root, t, start, end, purpose) if koyashi else K.FileSource(out_dir)
    res.source = source.name

    # 必要な一括が終わるまで待つ（--wait-min）
    waited = 0.0
    while True:
        recs = in_window(source.manifests(), start, end)
        lacking = [m for m in require if not any(r.get("mode") == m for r in recs)]
        if not lacking or waited >= wait_min * 60 or (end is not None and clock() > end):
            break
        sleep(poll_sec)
        waited += poll_sec
    res.manifests = [{"file": r["_file"], "mode": r.get("mode"), "state": r.get("state"),
                      "started_at": r.get("started_at"), "finished_at": r.get("finished_at"),
                      "warnings": list(r.get("warnings") or [])} for r in recs]
    for r in recs:
        if r.get("state") not in ("done",):
            res.warnings.append(f"取得記録 {r['_file']}（{r.get('mode')}）の状態は {r.get('state')}"
                                f"{'：' + r['note'] if r.get('note') else ''}")
    if lacking:
        res.warnings.append(f"{start:%m/%d %H:%M}〜{'' if end is None else f'{end:%m/%d %H:%M}'} に終わった "
                            f"{'・'.join(lacking)} の取得記録が無い（{source.where()}）")
        res.exit_code = EXIT_MISSING_INPUT
        res.lacking_modes = lacking

    sources, scfg = load_sources(root / "config" / "sources.toml")
    ignore = list(scfg.get("ignore", {}).get("patterns", []))
    picked = latest_files(recs)

    # 翌営業日のマスター: D の夜間に取った JAX 全銘柄_ナイト（基準値段＝D の終値）
    if purpose == "predict":
        lm = cfg.get("limit_master", {})
        n_from, n_until = _at(d, lm.get("night_from", "16:30")), _at(t, lm.get("night_until", "16:00"))
        nights = [e for e in picked if any(_match(base_name(Path(e["path"]).name), p) for p in _NIGHT_MASTER)
                  and n_from <= e["_saved"] < n_until]
        if nights:
            res.pins["limit_master"] = Path(nights[-1]["path"]).name
        else:
            res.warnings.append(f"{d:%m/%d} {lm.get('night_from', '16:30')} 以降に取った JAX 全銘柄_ナイト が無い"
                                "（マスターは全銘柄_デイ を使う。予想日向けの値幅表かは日付照合で確かめる）")

    chosen = []
    pinned = set(res.pins.values())
    if purpose == "predict":
        # 夜間PTS（FSA四本値_夜）がまだ出ていない朝の代わり。どの入力（論理名）でもないので、名前を決めて足す
        from stoppred.loaders.day_ref import find_board
        pinned.add(find_board([Path(e["path"]).name for e in picked], d, t))
    use = [e for e in picked if Path(e["path"]).name in pinned
           or _wanted(Path(e["path"]).name, sources, ignore, logicals)]
    if write:
        source.prepare(use)
    for e in use:
        src = source.path(e)
        if not src.exists() and (write or not koyashi):    # 肥しは、見るだけ（write=False）のとき受け取らない
            res.warnings.append(f"取得記録にあるファイルが見つからない: {src}")
            continue
        chosen.append((e, src))

    given = [] if koyashi and K.settings(cfg)["mode"] == "koyashi" else \
        _given_files(root, extractor_out, sources, logicals, chosen, start, end, res)
    chosen += given

    # 抽出ロイド君の data・output の日付フォルダ（D と T）からも読む（core/dayfolders.py）。
    # 取得記録で集めた入力（論理名）は取得記録の方を使い、ここでは足さない
    fplan = None
    if purpose == "predict":
        fplan = _folder_plan(cfg, root, extractor_out, t, d, sources, ignore, start, end, chosen, res)

    if not write:
        res.copied = [_entry(e, src, Path(e["path"]).name) for e, src in chosen]
        if fplan is not None:
            res.copied += [_folder_entry(p, p.name) for p in fplan.picks]
        return res
    if not recs and not given and not (fplan and fplan.picks):
        # 取得記録が1つも無い（抽出ロイド君が古い版・output の場所違い・まだ取っていない）。
        # 手で置いたフォルダを壊さないよう、何も書かずに終わる
        res.warnings.append("集める取得記録が無いのでフォルダには何もしない")
        res.exit_code = EXIT_MISSING_INPUT
        return res
    if purpose == "predict" and not force and _hand_made(raw, root):
        res.warnings.append(f"{raw} は手で置いたフォルダ（必須がそろっていて collect.json が無い）なので触らない"
                            "（作り直すときは --force）")
        res.ready = True
        return res

    raw.mkdir(parents=True, exist_ok=True)
    rec_name = COLLECT_FILE if purpose == "predict" else COLLECT_JUDGE_FILE
    old = _read_json(raw / rec_name)
    if purpose == "predict":
        # 書き終わるまで予想に読ませない。前の記録（names など）は、途中で止まっても次の回が片付けに使えるよう残す
        _write_record(raw / rec_name, {**old, "state": COLLECTING})
        (raw / OLD_MARKER).unlink(missing_ok=True)         # 前の版が置いたもの。もう使わない
    predict_names = set(_read_json(raw / COLLECT_FILE).get("names", [])) if purpose == "judge" else set()
    new_names = []
    for e, src in chosen:
        name = Path(e["path"]).name
        dst = raw / name
        if purpose == "judge" and name in predict_names:
            # 予想に使ったファイル（同じ名前の日報など）は上書きしない。別名で足す
            dst = raw / f"{Path(name).stem}__judge{Path(name).suffix}"
        _copy(src, dst)
        new_names.append(dst.name)
        res.copied.append(_entry(e, src, dst.name))
    if fplan is not None and fplan.picks:
        from stoppred.core.dayfolders import copy_fast
        taken = set(new_names)
        zips = False
        for p in fplan.picks:
            if p.name in taken:
                continue
            copy_fast(p.src, raw / p.name)
            new_names.append(p.name)
            taken.add(p.name)
            res.copied.append(_folder_entry(p, p.name))
            zips = zips or p.logical == "(zip)"
        if zips:
            from stoppred.core.unzip import unpack_dir
            rep = unpack_dir(raw, now=time.time() + 3600)        # コピー済みなので書きかけの待ちは飛ばす
            for line in rep.lines() if hasattr(rep, "lines") else []:
                res.folder_lines.append(f"  {line}")
    # 前回この collect が置いて、今回は選ばなかったファイルを片付ける（古い版が残って紛れないように）
    for stale in set(old.get("names", [])) - set(new_names):
        p = raw / stale
        if p.is_file():
            p.unlink()

    if purpose == "predict":
        inv = discover(raw, root / "config" / "sources.toml", require_ready=False, pins=res.pins)
        res.missing = inv.missing_required()
        old_day = _old_short_sale(inv, d)
        if old_day and "short_sale_jpx" not in res.missing:
            res.missing.append("short_sale_jpx")            # あるのは別の日の分だけ＝無いのと同じ（取りに行く対象にする）
            res.warnings.append(old_day)
        if lacking and fplan is not None and fplan.picks and not res.missing:
            # 取得記録は無いが、日付フォルダから必須がそろった
            res.warnings.append(f"{'・'.join(lacking)} の取得記録は無いが、日付フォルダから必須の入力がそろったので使う")
            lacking = []
            res.lacking_modes = []
            res.exit_code = EXIT_OK
        if res.missing:
            res.exit_code = EXIT_MISSING_INPUT
    body = {
        "schema": COLLECT_SCHEMA,
        "purpose": purpose,
        "target_date": t.isoformat(),
        "trade_date": d.isoformat(),
        "collected_at": clock().isoformat(timespec="seconds"),
        "extractor_out": str(out_dir),
        "source": res.source,
        "window": {"from": start.isoformat(timespec="minutes"),
                   "until": end.isoformat(timespec="minutes") if end else None},
        "manifests": res.manifests,
        "pins": res.pins,
        "names": new_names,
        "files": res.copied,
        "warnings": res.warnings,
        "missing_required": res.missing,
        "folders": None if fplan is None else {
            "home": str(fplan.home) if fplan.home else "",
            "days": {dd.isoformat(): [str(e.path) for e in fplan.day_entries(dd)] for dd in (d, t)},
            "late": fplan.late[:50]},
    }
    if purpose == "predict":
        res.ready = not lacking                            # 必須が欠けていても集め終わり（predict に理由を書かせる）
        body["state"] = DONE if res.ready else WAITING
        if not res.ready:
            body["seen"] = [p.name for p in input_files(raw)]     # このあと人が足したファイルを見分けるため
    _write_record(raw / rec_name, body)
    if koyashi:
        K.prune(root)
    return res


def _given_files(root: Path, extractor_out, sources: dict, logicals: list[str] | None, chosen: list,
                 start: datetime, end: datetime | None, res: CollectResult) -> list[tuple[dict[str, Any], Path]]:
    """人が指定したファイル（config/inputs.local.toml）のうち、取得記録に無かったものを抽出ロイド君のフォルダから名前で探す。

    「選んで抽出」で作った表のように、取得記録に載らないファイルもあるため。使ってよい時間の範囲は取得記録と同じ
    （それより後のものは答えが混ざり、前のものは古いので使わない）。"""
    from stoppred.core import inputspec as S
    want = {k: s for k, s in sources.items() if s.given and (logicals is None or k in logicals)
            and not any(s.is_given(Path(e["path"]).name) for e, _src in chosen)}
    if not want:
        return []
    files = S.walk(S.places(root, extractor_out))
    s_ts, e_ts = start.timestamp(), end.timestamp() if end else None
    out: dict[str, tuple[dict[str, Any], Path]] = {}
    for k, s in want.items():
        fit: dict[str, tuple[float, Path]] = {}
        late: list[tuple[float, Path]] = []
        for p in files:
            if not s.is_given(p.name):
                continue
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if mt < s_ts or (e_ts is not None and mt > e_ts):
                late.append((mt, p))
            elif base_name(p.name) not in fit or mt > fit[base_name(p.name)][0]:
                fit[base_name(p.name)] = (mt, p)
        for mt, p in sorted(fit.values()) if s.multi else sorted(fit.values())[-1:]:
            at = datetime.fromtimestamp(mt)
            out[p.name] = ({"path": str(p), "kind": "given", "mode": "指定したファイル", "_saved": at,
                            "saved_at": at.isoformat(timespec="seconds"), "_manifest": ""}, p)
        if fit:
            continue
        name = "・".join(s.given)
        if late:
            mt, p = max(late)
            until = f"〜{end:%m/%d %H:%M}" if end else " 以降"
            res.warnings.append(f"{k}: 指定したファイル {p.name} はあるが、保存が {datetime.fromtimestamp(mt):%m/%d %H:%M} で、"
                                f"使ってよい時間（{start:%m/%d %H:%M}{until}）の外なので使わない")
        else:
            res.warnings.append(f"{k}: 指定したファイル（{name}）が抽出ロイド君に無い")
        if not all(S.dated(x) for x in s.given):       # 日付入りの名前は、取り直しても同じ名前では出てこない
            res.given_missing[k] = next((m for m in map(S.mode_of, s.given) if m), "")
    return list(out.values())


def _old_short_sale(inv, trade: date) -> str:
    """東証の空売り規制の冊に相場日のシート（MMDD）が1つも無ければ、その説明。予想は必ず日付照合で止まる（E10）ので、
    「そろった」とせずに取り直しに回す。読めない冊があるときは判断しない（予想の側が知らせる）。"""
    from stoppred.core.io_utils import list_sheets
    files = inv.candidates.get("short_sale_jpx") or inv.get("short_sale_jpx")
    want, seen = f"{trade:%m%d}", []
    for f in files:
        try:
            names = list_sheets(f.path)
        except Exception:  # noqa: BLE001
            return ""
        if want in names:
            return ""
        seen += names
    return (f"東証の空売り規制が別の日の分しか無い（相場日は {want}、あるのは {'・'.join(map(str, seen))}）。"
            "足りないものとして数える") if files else ""


def _write_record(path: Path, body: dict[str, Any]) -> None:
    """collect.json を一度に置き換える。state は先頭に書く（ready.collect_state が先頭だけ読む）。"""
    if "state" in body:
        body = {"state": body["state"], **body}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for i in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:                            # Windows: 画面や見張り役がちょうど読んでいる瞬間
            if i == 9:
                raise
            time.sleep(0.1)


def _hand_made(raw: Path, root: Path) -> bool:
    """人が手でそろえたフォルダか（collect.json が無く、必須の入力が全部ある）。
    足りないものがあるフォルダは、今までどおり collect が足りない分を足す。"""
    if (raw / COLLECT_FILE).exists() or not input_files(raw):
        return False
    return not discover(raw, root / "config" / "sources.toml", require_ready=False).missing_required()


def _folder_plan(cfg, root, extractor_out, t, d, sources, ignore, start, end, chosen, res):
    """抽出ロイド君の日付フォルダ（D・T）から読む分を選ぶ。設定 [folders].enabled = false なら None。"""
    from stoppred.core import dayfolders as F
    fc = F.folders_config(cfg)
    if not fc["enabled"]:
        return None
    home = F.extractor_home(cfg, root, extractor_out)
    have = {F._logical_of(Path(e["path"]).name, sources, ignore) for e, _src in chosen}
    have.discard(None)
    dirs = F.dirs_with_tne(root, fc["dirs"])
    fp = F.plan(home, t, d, sources=sources, ignore=ignore, dirs=dirs, max_depth=fc["max_depth"],
                start=start, end=end, skip_logicals=have)
    L = res.folder_lines
    L.append(f"抽出ロイド君の日付フォルダ（{'・'.join(fc['dirs'])}）: {home}")
    for x in dirs[len(fc["dirs"]):]:
        L.append(f"T_N_E の日付フォルダ: {x}")
    for n in fp.notes:
        L.append(f"  ⚠ {n}")
    for title, dd in (("前日（前営業日）", d), ("当日", t)):
        ents = fp.day_entries(dd)
        if ents:
            for e in ents:
                try:
                    rel = e.path.relative_to(home)
                except (ValueError, TypeError):
                    rel = e.path
                L.append(f"  ✓ {title} {dd.isoformat()} → {rel}")
        elif (home is not None and Path(home).is_dir()) or len(dirs) > len(fc["dirs"]):
            L.append(f"  － {title} {dd.isoformat()} の日付のフォルダは無い")
    if fp.picks:
        L.append(f"  日付フォルダから {len(fp.picks)} 本を読む（下の ✓ の行。取得記録で集めた入力はそちらを使う）")
    for p in fp.picks:
        if p.early:
            L.append(f"  ⚠ {p.name} は前日 {start:%H:%M} より前の保存だが、ほかに無いので使う")
    if fp.late:
        L.append(f"  － 当日 {end:%H:%M} より後に保存した {len(fp.late)} 本は使わない（答えが混ざるため）: "
                 + "、".join(fp.late[:5]) + (" …" if len(fp.late) > 5 else ""))
    if not fp.picks and ((home is not None and Path(home).is_dir()) or len(dirs) > len(fc["dirs"])):
        L.append("  （日付フォルダから足すファイルは無い）")
    return fp


def _folder_entry(p, name: str) -> dict[str, Any]:
    return {"name": name, "src": str(p.src), "kind": "folder", "mode": f"フォルダ:{p.base}",
            "saved_at": datetime.fromtimestamp(p.mtime).isoformat(timespec="seconds"), "manifest": "",
            "sha256": "", "logical": p.logical}


def _entry(e: dict[str, Any], src: Path, name: str) -> dict[str, Any]:
    return {"name": name, "src": str(src), "kind": e.get("kind"), "mode": e.get("mode"),
            "saved_at": e.get("saved_at"), "manifest": e.get("_manifest"), "sha256": e.get("sha256", "")}


def _read_json(p: Path) -> dict[str, Any]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def read_pins(raw_dir: Path) -> dict[str, str]:
    """collect.json の pins（論理名 → ファイル名）。無ければ空。"""
    from stoppred.core.discover import read_pins as _rp
    return _rp(Path(raw_dir))


__all__ = ["CollectResult", "run_collect", "read_manifests", "latest_files", "read_pins",
           "extractor_out_dir", "load_collect_config"]
