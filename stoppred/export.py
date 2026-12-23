"""予想で使ったデータのダウンロード（項目別・一括、Excel / CSV）。

    python -m stoppred export --date 2026-12-08 --list                       # 選べる項目を見る
    python -m stoppred export --date 2026-12-08 --items prediction,features  # 項目別（既定は Excel）
    python -m stoppred export --date 2026-12-08 --all --format xlsx,csv      # 一括（Excel と CSV の両方）

出力先は out/<日付>/<パターン>/export/（--dest で変えられる）。
  Excel … 予想データ_<日付>_<パターン>_<時刻>.xlsx（1項目1シート）
  CSV   … 予想データ_<日付>_<パターン>_<時刻>/<番号>_<項目名>.csv（UTF-8 BOM つき。Excel でそのまま開いて文字化けしない）

軽さのために:
  - 押したときだけ動く（常駐しない。メイン画面からは別プロセスで流す）。
  - predict.json / judge.json だけで作れる項目は、入力を読み直さない。
  - 特徴量・入力の表・使った入力ファイル・ゲートは、選んだときだけ入力を1回だけ読み直す（予想と同じ読み方。
    レイアウトの記録 data/history/layouts.json は書き換えない）。
  - Excel は openpyxl の write_only（行を流し込むだけで、表を丸ごと抱えない）。CSV は行ごとに書く。
  - Excel の1シートの行の上限（1,048,576）を超える表は「名前_2」… のシートに分ける。
"""
from __future__ import annotations

import csv
import json
import math
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

ROOT = Path(__file__).resolve().parents[1]

XLSX_MAX_ROWS = 1_048_576
SHEET_BAD = set('[]:*?/\\')


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    source: str          # "json"（predict.json / judge.json から）/ "inputs"（入力を読み直す）
    desc: str


# 入力の表（loaders が束ねたキー）。並びは予想の読み順に近いもの
INPUT_TABLES: list[tuple[str, str]] = [
    ("quote_today", "当日の4本値（東証）"),
    ("limit_master", "値幅制限マスター"),
    ("pts_night", "夜間PTS"),
    ("pts_day", "昼間PTS"),
    ("short_sale", "空売り規制"),
    ("limit_hits", "制限値幅の該当銘柄"),
    ("disclosure", "適時開示"),
    ("jpx_events", "東証のお知らせ（停止・上場・権利落ちなど）"),
    ("sector_index", "業種指数"),
    ("margin", "信用残・貸借"),
]

ITEMS: list[Item] = [
    Item("prediction", "予想結果", "json", "predict.json の銘柄（S高・S安。全部の列）"),
    Item("judge", "答え合わせ", "json", "judge.json の銘柄（◎☆〇×・騰落率・100株損益）。答え合わせ前は空"),
    Item("overview", "予想の概要", "json", "予想日・相場日・作成時刻・終了コード・ルール版・信用度など"),
    Item("warnings", "警告", "json", "predict.json の warnings"),
    Item("data_quality", "データの集まり具合", "json", "入力ごとの有無・代用・取得元（predict.json の data_quality）"),
    Item("files", "使った入力ファイル", "inputs", "論理名・ファイル名・行数・md5"),
    Item("gates", "ゲート（日付照合など）", "inputs", "読み込み時の検査の結果"),
    Item("features", "特徴量（全銘柄）", "inputs", "予想の計算に使った1行1銘柄の表（対象外の銘柄と理由も）"),
    *[Item(f"input_{k}", f"入力_{label}", "inputs", f"入力データを読み込んだ表（{k}）") for k, label in INPUT_TABLES],
    # 予想タイプ（管理用。data/store/nakayoshi.sqlite の ptype_*。全期間・全タイプ。入力は読まない）
    Item("ptypes_summary", "予想タイプの集計", "db", "全タイプ×方向の集計（共通の項目と型ごとの項目を全部。30件未満は検証中）"),
    Item("ptypes_detail", "予想タイプの明細", "db", "全タイプの1予想1行（答え合わせ・持っている間の動き・窓・ストップ・途中経過まで全部の列）"),
    Item("ptypes_catalog", "予想タイプの一覧", "db", "予想タイプの一覧（ユーザーの表の文言のまま）と、オン／オフ・データの有無"),
]
ITEM_KEYS = [i.key for i in ITEMS]
BY_KEY = {i.key: i for i in ITEMS}
DAY_KEYS = [i.key for i in ITEMS if i.source != "db"]
FORMATS = ("xlsx", "csv")


def sheet_name(label: str, used: set[str]) -> str:
    s = "".join("_" if ch in SHEET_BAD else ch for ch in label).strip("'")[:31] or "sheet"
    base, n = s, 2
    while s in used:
        suffix = f"_{n}"
        s = base[:31 - len(suffix)] + suffix
        n += 1
    used.add(s)
    return s


def file_name(label: str) -> str:
    bad = set('<>:"/\\|?*')
    return "".join("_" if ch in bad else ch for ch in label).strip() or "data"


# ---------------------------------------------------------------------------
# 設定（config/export.toml。この PC で最後に選んだものは config/export.local.toml）
# ---------------------------------------------------------------------------
def load_settings(root: Path = ROOT) -> dict[str, Any]:
    d: dict[str, Any] = {"formats": ["xlsx"], "items": ["prediction", "overview", "features"], "dest": "",
                         "open_after": True}
    for name in ("export.toml", "export.local.toml"):
        p = Path(root) / "config" / name
        if p.exists():
            try:
                with open(p, "rb") as f:
                    d.update(tomllib.load(f))
            except (OSError, tomllib.TOMLDecodeError):
                pass
    d["formats"] = [f for f in d.get("formats", []) if f in FORMATS] or ["xlsx"]
    d["items"] = [k for k in d.get("items", []) if k in BY_KEY]
    return d


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)


def save_settings(root: Path, **kw: Any) -> Path:
    """メイン画面で選んだ項目・形式を config/export.local.toml に残す（git に入れない）。"""
    d = load_settings(root)
    d.update({k: v for k, v in kw.items() if v is not None})
    p = Path(root) / "config" / "export.local.toml"
    lines = ["# メイン画面の「予想データのダウンロード」で最後に選んだもの（自動で書き換わる。消すと config/export.toml の既定に戻る）"]
    for k in ("formats", "items", "dest", "open_after"):
        lines.append(f"{k} = {_toml_value(d.get(k))}")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# 表を作る（各項目は「見出し」と「行のイテレータ」）
# ---------------------------------------------------------------------------
Table = tuple[list[str], Iterable[list[Any]]]


def _cell(v: Any) -> Any:
    """Excel / CSV に書ける値に。NaN・NaT は空、日時は文字に、リスト・辞書は JSON に。"""
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (str, int, float, bool)):
        return v
    try:
        import pandas as pd
        if v is pd.NaT or (not isinstance(v, (list, dict, tuple)) and pd.isna(v)):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(v, "item") and not isinstance(v, (list, dict)):      # numpy の数
        try:
            return v.item()
        except (AttributeError, ValueError):
            pass
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (list, dict, tuple)):
        return json.dumps(v, ensure_ascii=False, default=str)
    return str(v)


def _df_table(df) -> Table:
    cols = [str(c) for c in df.columns]

    def rows() -> Iterator[list[Any]]:
        for tup in df.itertuples(index=False, name=None):
            yield [_cell(v) for v in tup]
    return cols, rows()


def _records_table(recs: list[dict[str, Any]], first: list[str] = ()) -> Table:
    cols: list[str] = list(first)
    for r in recs:
        for k in r:
            if k not in cols:
                cols.append(k)
    return cols, ([_cell(r.get(c)) for c in cols] for r in recs)


def _kv_table(pairs: list[tuple[str, Any]]) -> Table:
    return ["項目", "値"], ([k, _cell(v)] for k, v in pairs)


def _picks(d: dict[str, Any] | None, labels: dict[str, str]) -> list[dict[str, Any]]:
    """predict.json / judge.json の銘柄の並び（stop_high・stop_low など、辞書の並びのキー全部）を1つの表に。"""
    out: list[dict[str, Any]] = []
    for k, v in (d or {}).items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            side = {"stop_high": labels.get("up", "S高"), "stop_low": labels.get("down", "S安")}.get(k, k)
            out.extend({"区分": side, **r} for r in v)
    return out


def _rename(cols: list[str], names: dict[str, str]) -> list[str]:
    return [names.get(c, c) for c in cols]


@dataclass
class Source:
    """1回のダウンロードで読むもの。入力の読み直しは1回だけ（要る項目が選ばれたときだけ）。"""
    target: date
    strategy: str
    root: Path
    out_dir: Path
    raw_dir: Path
    allow_missing: bool = True
    _pred: dict[str, Any] | None = None
    _judge: dict[str, Any] | None = None
    _fs: Any = None
    _tables: dict[str, Any] = field(default_factory=dict)
    _err: str | None = None
    _loaded: bool = False

    def _json(self, name: str) -> dict[str, Any] | None:
        p = self.out_dir / name
        if not p.exists():
            return None
        with open(p, encoding="utf-8") as f:
            return json.load(f)

    @property
    def pred(self) -> dict[str, Any] | None:
        if self._pred is None:
            self._pred = self._json("predict.json") or {}
        return self._pred or None

    @property
    def judge(self) -> dict[str, Any] | None:
        if self._judge is None:
            self._judge = self._json("judge.json") or {}
        return self._judge or None

    def load_inputs(self) -> str | None:
        """入力を予想と同じ読み方で1回だけ読む。読めなければ理由の文を返す。"""
        if self._loaded:
            return self._err
        self._loaded = True
        from stoppred.contracts import StopPredError
        from stoppred.features import build
        try:
            fs = build(self.target, self.raw_dir, strategy=self.strategy, root=self.root,
                       require_ready=False, allow_missing=self.allow_missing,
                       save_history=False, tables_out=self._tables)
            table = fs.table
            from stoppred.strategies.registry import load_strategy
            st = load_strategy(self.strategy, self.root)
            prepare = getattr(st, "prepare", None)
            if callable(prepare):
                table = prepare(fs, self.raw_dir, history_dir=self.root / "data" / "history",
                                backfill_root=self.raw_dir.parent)
            fs.table = table
            self._fs = fs
        except StopPredError as e:
            self._err = f"入力を読めませんでした（終了コード {e.exit_code}）: {e}"
        except FileNotFoundError as e:
            self._err = f"入力のフォルダかファイルがありません: {e}"
        return self._err

    @property
    def fs(self):
        self.load_inputs()
        return self._fs


def _outputs(root: Path) -> dict[str, Any]:
    try:
        from stoppred.writers import load_outputs
        return load_outputs(root)
    except (OSError, tomllib.TOMLDecodeError):
        return {"columns": {}, "judge_columns": {}, "labels": {}}


def build_table(key: str, src: Source) -> tuple[Table | None, str]:
    """項目1つ分の表。作れないときは (None, 理由)。"""
    outs = _outputs(src.root)
    names = {**outs.get("columns", {}), **outs.get("judge_columns", {})}
    labels = outs.get("labels", {})
    if key == "prediction":
        if not src.pred:
            return None, "predict.json がありません（まだ予想していない）"
        cols, rows = _records_table(_picks(src.pred, labels), ["区分"])
        return (_rename(cols, names), rows), ""
    if key == "judge":
        if not src.judge:
            return None, "judge.json がありません（まだ答え合わせしていない）"
        cols, rows = _records_table(_picks(src.judge, labels), ["区分"])
        return (_rename(cols, names), rows), ""
    if key == "overview":
        p = src.pred
        if not p:
            return None, "predict.json がありません（まだ予想していない）"
        dq = p.get("data_quality") or {}
        pairs: list[tuple[str, Any]] = [
            ("予想パターン", p.get("strategy")), ("予想する日", p.get("target_date")),
            ("相場日（特徴量に使った日）", p.get("trade_date")), ("作成時刻", p.get("generated_at")),
            ("ルール版", p.get("rule_version")), ("終了コード", p.get("exit_code")),
            ("警告の数", len(p.get("warnings") or [])),
            ("データの集まり具合（レベル）", f"{dq.get('level')}/{dq.get('level_max')}" if dq else None),
            ("集まり具合の説明", dq.get("level_text")), ("信用度（目安）", dq.get("confidence")),
            ("入力の充足率", dq.get("coverage")), ("入力を集め終わっていた", dq.get("ready")),
        ]
        for k, v in (p.get("summary") or {}).items():
            pairs.append((f"集計: {k}", v))
        if src.judge:
            for k, v in (src.judge.get("summary") or {}).items():
                pairs.append((f"答え合わせ: {k}", v))
        return _kv_table(pairs), ""
    if key == "warnings":
        if not src.pred:
            return None, "predict.json がありません（まだ予想していない）"
        ws = list(src.pred.get("warnings") or [])
        return (["番号", "警告"], ([i, w] for i, w in enumerate(ws, 1))), ""
    if key == "data_quality":
        dq = (src.pred or {}).get("data_quality") or {}
        items = dq.get("items") or []
        if not items:
            return None, "predict.json に data_quality がありません"
        ja = {"logical": "論理名", "label": "入力", "required": "必須", "status": "状態", "reason": "理由",
              "how": "無いときの扱い", "site": "取得元", "url": "URL", "file": "ファイル名"}
        cols, rows = _records_table(items)
        return (_rename(cols, ja), rows), ""

    if key.startswith("ptypes_"):
        return _ptypes_table(key, src.root)

    err = src.load_inputs()
    if err:
        return None, err
    fs = src.fs
    if key == "files":
        recs = [{k: v for k, v in f.items() if k != "fingerprint"} for f in fs.meta.get("files", [])]
        ja = {"logical": "論理名", "path": "場所", "name": "ファイル名", "md5": "md5", "rows": "行数",
              "header_row": "見出しの行"}
        cols, rows = _records_table(recs)
        return (_rename(cols, ja), rows), ""
    if key == "gates":
        ja = {"name": "ゲート", "status": "結果", "detail": "中身"}
        cols, rows = _records_table(list(fs.meta.get("gates", [])))
        return (_rename(cols, ja), rows), ""
    if key == "features":
        return _df_table(fs.table), ""
    if key.startswith("input_"):
        t = src._tables.get(key[len("input_"):])
        if t is None:
            return None, "この日の入力にありません"
        return _df_table(t), ""
    return None, f"知らない項目: {key}"


def _ptypes_table(key: str, root: Path) -> tuple[Table | None, str]:
    from stoppred.ptypes import report as R
    if key == "ptypes_catalog":
        return _df_table(catalog_frame(root)), ""
    df = R.summary(root) if key == "ptypes_summary" else R.detail(root)
    if key == "ptypes_detail" and df.empty:
        return None, "予想タイプの記録がまだありません（予想のあとに流れる・python -m stoppred types run）"
    hd = R.SUMMARY_HEADERS if key == "ptypes_summary" else R.DETAIL_HEADERS
    return _df_table(R.to_japanese(df, hd)), ""


def _has_ptypes(root: Path) -> bool:
    from stoppred.core.store import db_path
    p = db_path(root)
    if not p.exists():
        return False
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            return bool(con.execute("SELECT 1 FROM ptype_picks LIMIT 1").fetchone())
        finally:
            con.close()
    except sqlite3.Error:
        return False


def catalog_frame(root: Path):
    """予想タイプの一覧（ユーザーの表の文言のまま）＋オン／オフ・データの有無。"""
    import pandas as pd

    from stoppred import ptypes as P
    cat = P.load_catalog(root)
    on = P.enabled_map(root, cat)
    probe = P.DataProbe(root)
    rows = []
    for x in cat["types"] + cat["genres"]:
        state, missing = P.readiness(probe, x)
        rows.append({"区分": P.GROUP_TEXT.get(x.group, ""), "番号": x.id, "予想タイプ・ジャンル": x.title,
                     "期間": x.get("period"), "狙う動き・考え方・できる分析": x.get("aim") or x.get("idea") or x.get("analysis"),
                     "主に使うデータ": x.get("data"), "浮かぶ銘柄の型": x.get("stocks"),
                     "実装": x.get("status"), "足りないデータ（表）": x.get("missing"),
                     "オン": "" if x.group == "genre" else ("オン" if on.get(x.id, True) else "オフ"),
                     "データの判定": {"ok": "そろっている", "partial": "使える（足りないものあり）",
                                  "missing": "データ不足"}[state],
                     "いま足りないもの": "・".join(missing), "答え合わせの期間（営業日）": x.raw.get("horizon"),
                     "アプリがしていること": x.get("how")})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 書く
# ---------------------------------------------------------------------------
@dataclass
class ExportResult:
    written: list[Path] = field(default_factory=list)
    done: list[tuple[str, int]] = field(default_factory=list)       # (項目名, 行数)
    skipped: list[tuple[str, str]] = field(default_factory=list)    # (項目名, 理由)


def _write_csv(path: Path, cols: list[str], rows: Iterable[list[Any]]) -> int:
    from stoppred.core.io_utils import CSV_WRITE_ENCODING          # UTF-8 BOM つき（write_csv と同じ）
    n = 0
    with open(path, "w", encoding=CSV_WRITE_ENCODING, newline="") as f:   # 行ごとに書く（表を丸ごと抱えない）
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
            n += 1
    return n


def _text_cell(ws, v: str):
    """「=」で始まる文字を Excel の式にしないで、文字のまま置くセル。"""
    from openpyxl.cell import WriteOnlyCell
    c = WriteOnlyCell(ws, value=v)
    c.data_type = "s"
    return c


def _xlsx_sheets(wb, label: str, cols: list[str], rows: Iterable[list[Any]], used: set[str],
                 max_rows: int = XLSX_MAX_ROWS) -> int:
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    bold, fill = Font(bold=True), PatternFill("solid", fgColor="DDEBF7")

    def new_sheet(i: int):
        ws = wb.create_sheet(sheet_name(label if i == 1 else f"{label}_{i}", used))
        ws.freeze_panes = "A2"
        head = []
        for c in cols:
            cell = WriteOnlyCell(ws, value=c)
            cell.font, cell.fill = bold, fill
            head.append(cell)
        ws.append(head)
        return ws

    part, ws, in_sheet, n = 1, new_sheet(1), 1, 0
    for r in rows:
        if in_sheet >= max_rows:
            part += 1
            ws, in_sheet = new_sheet(part), 1
        ws.append([_text_cell(ws, v) if isinstance(v, str) and v.startswith("=") else v for v in r])
        in_sheet += 1
        n += 1
    return n


def export(target: date | str, items: list[str] | None = None, formats: Iterable[str] = ("xlsx",), *,
           strategy: str = "stop_next_day", root: str | Path = ROOT, out_root: str | Path | None = None,
           raw_dir: str | Path | None = None, dest: str | Path | None = None, allow_missing: bool = True,
           now: datetime | None = None, log: Callable[[str], None] = print,
           max_rows: int = XLSX_MAX_ROWS) -> ExportResult:
    """items=None なら一括（全部）。formats は "xlsx" と "csv" の組み合わせ。"""
    from stoppred.core.calendar import to_date
    root = Path(root)
    t = to_date(target)
    # 一括（items=None）はこの日の予想のデータだけ。予想タイプ（全期間の管理用）は選んだときだけ
    keys = list(DAY_KEYS) if not items else [k for k in ITEM_KEYS if k in set(items)]
    unknown = [k for k in (items or []) if k not in BY_KEY]
    if unknown:
        raise ValueError("知らない項目: " + ", ".join(unknown) + "（--list で一覧）")
    fmts = [f for f in FORMATS if f in set(formats)]
    if not fmts:
        raise ValueError("形式は xlsx か csv（両方なら xlsx,csv）")
    out_dir = Path(out_root or root / "out") / t.isoformat() / strategy
    src = Source(t, strategy, root, out_dir, Path(raw_dir) if raw_dir else root / "data" / "raw" / t.isoformat(),
                 allow_missing=allow_missing)
    stamp = (now or datetime.now()).strftime("%H%M%S")
    base = f"予想データ_{t.isoformat()}_{strategy}_{stamp}"
    dest_dir = Path(dest) if dest else out_dir / "export"
    dest_dir.mkdir(parents=True, exist_ok=True)
    res = ExportResult()

    wb = None
    used: set[str] = set()
    csv_dir = dest_dir / base
    for i, key in enumerate(keys, 1):
        item = BY_KEY[key]
        table, why = build_table(key, src)
        if table is None:
            res.skipped.append((item.label, why))
            log(f"  - {item.label}: とばした（{why}）")
            continue
        cols, rows = table
        if len(fmts) == 2:                     # 両方なら行を1回だけ作り、両方に書く
            rows = list(rows)
        n = 0
        if "xlsx" in fmts:
            if wb is None:                     # 書ける項目が1つでもあるときだけ作る
                from openpyxl import Workbook
                wb = Workbook(write_only=True)
            n = _xlsx_sheets(wb, item.label, cols, rows, used, max_rows)
        if "csv" in fmts:
            csv_dir.mkdir(parents=True, exist_ok=True)
            p = csv_dir / f"{i:02d}_{file_name(item.label)}.csv"
            n = _write_csv(p, cols, rows)
            res.written.append(p)
        res.done.append((item.label, n))
        log(f"  ✓ {item.label}: {n:,} 行")
    if wb is not None:
        ws = wb.create_sheet(sheet_name("説明", used))
        ws.append(["項目", "行数", "中身"])
        for label, n in res.done:
            desc = next((it.desc for it in ITEMS if it.label == label), "")
            ws.append([label, n, desc])
        for label, why in res.skipped:
            ws.append([label, "とばした", why])
        p = dest_dir / f"{base}.xlsx"
        wb.save(p)
        res.written.insert(0, p)
    if "csv" in fmts and res.skipped and csv_dir.exists():
        _write_csv(csv_dir / "00_とばした項目.csv", ["項目", "理由"], ([a, b] for a, b in res.skipped))
    return res


def available(target: date | str, *, strategy: str = "stop_next_day", root: str | Path = ROOT,
              out_root: str | Path | None = None, raw_dir: str | Path | None = None) -> list[tuple[Item, bool, str]]:
    """選べる項目と、いま作れそうか（ファイルの有無だけを見る。入力は読まない）。"""
    from stoppred.core.calendar import to_date
    root = Path(root)
    t = to_date(target)
    out_dir = Path(out_root or root / "out") / t.isoformat() / strategy
    raw = Path(raw_dir) if raw_dir else root / "data" / "raw" / t.isoformat()
    has_pred = (out_dir / "predict.json").exists()
    has_judge = (out_dir / "judge.json").exists()
    has_raw = raw.is_dir() and any(raw.iterdir())
    out = []
    for it in ITEMS:
        if it.source == "db":
            ok = it.key == "ptypes_catalog" and (root / "config" / "predict_types.toml").exists() or \
                it.key != "ptypes_catalog" and _has_ptypes(root)
            why = "" if ok else "予想タイプの記録がまだない"
        elif it.key == "judge":
            ok, why = has_judge, "" if has_judge else "答え合わせ前"
        elif it.source == "json":
            ok, why = has_pred, "" if has_pred else "予想前"
        else:
            ok, why = has_raw, "" if has_raw else "入力フォルダなし"
        out.append((it, ok, why))
    return out
