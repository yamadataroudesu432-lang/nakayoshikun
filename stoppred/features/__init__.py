"""A → B の入口。data/raw/<target_date>/ を読み、特徴量の表（contracts.FEATURE_COLUMNS）を作る。

    from stoppred.features import build
    fs = build("2026-12-08", raw_dir="data/raw/2026-12-08")
    fs.table     # 1行1銘柄。B は fs.table[fs.table.in_universe] を使う
    fs.warnings  # 出力の warnings にそのまま載せる
    fs.meta      # files / gates / universe_count / material_coverage / material_incomplete

止めるときは contracts の例外（exit_code つき）を投げる:
  MissingInputError(1) / DateGateError(2) / HolidayError(3) / LayoutError(5)

allow_missing=True（predict --allow-missing）なら、必須データが欠けても代用して続け、
fs.meta["data_quality"] にデータの集まり具合・信用度（目安）・代用した中身を入れる（core/readiness.py）。
"""
from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred.contracts import FEATURE_COLUMN_NAMES, FeatureSet, validate_features
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.datefmt import default_raw
from stoppred.core.discover import discover
from stoppred.core.layout import LayoutHistory
from stoppred.core.universe import apply_universe
from stoppred.features.material import build_material
from stoppred.features.price import build_price
from stoppred.features.sector import build_sector
from stoppred.features.supply import build_supply
from stoppred.loaders import CONFIG_DIR, load_all, load_toml

ROOT = Path(__file__).resolve().parents[2]


def _strategy_toml(strategy: str, root: Path) -> dict[str, Any]:
    with open(root / "strategies" / f"{strategy}.toml", "rb") as f:
        return tomllib.load(f)


def build(target_date: date | str, raw_dir: str | Path | None = None, *,
          strategy: str = "stop_next_day", root: str | Path = ROOT,
          history_dir: str | Path | None = None, require_ready: bool = True,
          strict: bool = False, allow_missing: bool = False,
          save_history: bool = True, tables_out: dict[str, pd.DataFrame] | None = None) -> FeatureSet:
    """save_history=False なら入力レイアウトの記録（data/history/layouts.json）を書かない（export が使う）。
    tables_out に dict を渡すと、読み込んだ入力の表（loaders の束ねたキーごと）を入れて返す。"""
    root = Path(root)
    config_dir = root / "config"
    t = to_date(target_date)
    cal = Calendar.load(config_dir / "holidays.csv")
    cal.require_business_day(t)                         # 休場日なら終了コード3
    raw = Path(raw_dir) if raw_dir else default_raw(root, t)

    no_ready = False
    if allow_missing and require_ready:
        from stoppred.core.discover import is_ready
        no_ready = raw.is_dir() and not is_ready(raw, sources_path=config_dir / "sources.toml")
    inv = discover(raw, config_dir / "sources.toml", require_ready=require_ready and not allow_missing)
    hist = LayoutHistory(Path(history_dir or root / "data" / "history") / "layouts.json")
    tables, ctx = load_all(inv, t, calendar=cal, history=hist, config_dir=config_dir,
                           layout_dir=config_dir / "layouts", allow_missing=allow_missing)
    if tables_out is not None:
        tables_out.update(tables)
    if no_ready:
        ctx.warnings.append("データを集め終わったか確かめられないまま、今あるファイルで予想した")
        ctx.gate("ready", "warn", "集め終わっていない・書き込み中（代用して予想）")
    cfg = ctx.cfg
    kw = load_toml("material_keywords.toml", config_dir)
    st = _strategy_toml(strategy, root)

    feat = build_price(tables["quote_today"], tables["limit_master"], tables["pts_night"],
                       tables["pts_day"], tables["limit_hits"], cfg, ctx.trade_date,
                       night_value_min_yen=st["pts"]["night_value_min_yen"])
    if ctx.extra.get("limit_calculated"):
        # JAX の値幅表が無く計算した日（loaders/limit_calc.py）。基準値段を計算できない銘柄は空にして対象から外す
        feat["limit_source"] = "table"
        feat.loc[feat["code"].isin(ctx.extra["limit_unknown"]),
                 ["base_px", "stop_high", "stop_low", "r_up", "r_down"]] = [float("nan")] * 3 + [0.0, 0.0]
    mat, mat_meta = build_material(feat["code"], tables["disclosure"], tables["jpx_events"], kw,
                                   cfg, trade_date=ctx.trade_date, target_date=t, calendar=cal)
    sup = build_supply(feat["code"], tables["short_sale"], tables["margin"],
                       trade_date=ctx.trade_date, target_date=t)
    sec, sec_warn = build_sector(feat, tables["sector_index"])
    for part in (mat, sup, sec):
        feat = feat.merge(part, on="code", how="left")
    ctx.warnings.extend(sec_warn)

    feat = apply_universe(feat, st.get("universe", {}), events=tables["jpx_events"],
                          calendar=cal, target_date=t, pts_night=tables["pts_night"])
    feat = feat[list(FEATURE_COLUMN_NAMES)].sort_values("code").reset_index(drop=True)
    validate_features(feat)

    # TDnet の一覧はその日に出た開示が全部載っている。相場日の分があれば「銘柄カバー率」
    # （jpxdetail を1社ずつ取ったときの指標）が低くても材料判定は欠けていない
    tdnet_days = ctx.extra.get("tdnet_days") or []
    if mat_meta["material_incomplete"] and ctx.trade_date in tdnet_days:
        mat_meta["material_incomplete"] = False
        mat_meta["material_full_list"] = "tdnet"
    if mat_meta["material_incomplete"]:
        ctx.warnings.append(f"適時開示のカバー率 {mat_meta['material_coverage']:.1%}（材料判定不完全）")
        ctx.gate("material_coverage", "warn", f"{mat_meta['material_coverage']:.1%}")
    elif mat_meta.get("material_full_list"):
        ctx.gate("material_coverage", "ok", "TDnet の一覧（" + "・".join(f"{x:%m/%d}" for x in tdnet_days)
                 + f"）で全開示を見た（jpxdetail の銘柄カバー率 {mat_meta['material_coverage']:.1%}）")
    else:
        ctx.gate("material_coverage", "ok", f"{mat_meta['material_coverage']:.1%}")

    if strict and any(g["status"] == "warn" for g in ctx.gates):
        from stoppred.contracts import DateGateError
        raise DateGateError("--strict: 警告のあるゲートがあるので止める "
                            + "; ".join(g["detail"] for g in ctx.gates if g["status"] == "warn"))

    if save_history:
        hist.save()
    from stoppred.core.readiness import data_quality
    dq = data_quality(inv, ctx.extra.get("substitutes", []), ctx.extra.get("dropped", []), root,
                      ready=not no_ready, dropped_why=ctx.extra.get("dropped_why"))
    from stoppred.core.freshness import data_notes
    from stoppred.core.readiness import load_info
    notes = data_notes(ctx, inv, dq, load_info(root))       # 古い・無いデータ。予想の警告の先頭に書く
    meta = {
        "files": ctx.files,
        "inventory": inv.summary_lines(),
        "gates": ctx.gates,
        "universe_count": int(feat["in_universe"].sum()),
        "layout_diffs": ctx.layout_diffs,
        "data_quality": dq,
        # 何を何で代用したか（全部。信用度に数えない入力も入る）。api.run_predict が out/substitute/代用の記録.csv に残す
        "substitutes": [{k: v for k, v in x.items() if k in ("logical", "reason", "how", "keep", "source_file", "rows", "auto")}
                        for x in ctx.extra.get("substitutes", [])],
        **mat_meta,
    }
    return FeatureSet(target_date=t.isoformat(), trade_date=ctx.trade_date.isoformat(),
                      table=feat, warnings=list(dict.fromkeys(notes + ctx.warnings)), meta=meta)


def load_labels(target_date: date | str, raw_dir: str | Path | None = None, *,
                root: str | Path = ROOT, require_ready: bool = False) -> pd.DataFrame:
    """答え合わせ用の4本値（contracts.LOADER_TABLES['labels']）。B の judge が使う。

    data/raw/<target_date>/ に置かれた答え側の jpxquote（前日終値＝この日の基準値段）を優先し、
    無ければ jpx 日報（ファイル名の日付が target_date のもの）を使う。
    """
    root = Path(root)
    config_dir = root / "config"
    t = to_date(target_date)
    cal = Calendar.load(config_dir / "holidays.csv")
    raw = Path(raw_dir) if raw_dir else default_raw(root, t)
    inv = discover(raw, config_dir / "sources.toml", require_ready=require_ready)
    tables, _ctx = load_all(inv, t, calendar=cal, config_dir=config_dir,
                            layout_dir=config_dir / "layouts",
                            only=["limit_master", "quote_today", "labels_daily"],
                            labels_only=True)
    lab = tables["labels"]
    lab = lab.loc[lab["trade_date"].dt.normalize() == pd.Timestamp(t)]
    return lab.drop_duplicates("code", keep="first").reset_index(drop=True)
