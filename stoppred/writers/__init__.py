"""書き出し（B）。設計書 2.3・11.2。形式ごとに1ファイル（json / xlsx / status / log）。

各形式のモジュールは write(ctx) -> list[Path] を持つ。どれを書くかは config/outputs.toml。
status（_DONE / _JUDGED）の直後に notify（予想が出たらすぐ配信。[notify] が切なら何もしない）が動く。
config/outputs.local.toml があれば outputs.toml に重ねる（この PC だけの設定・配信先の URL など。git に入れない）。
"""
from __future__ import annotations

import importlib
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred.strategies.base import StrategyConfig

ROOT = Path(__file__).resolve().parents[2]


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_outputs(root: str | Path = ROOT) -> dict[str, Any]:
    with open(Path(root) / "config" / "outputs.toml", "rb") as f:
        d = tomllib.load(f)
    local = Path(root) / "config" / "outputs.local.toml"
    if local.exists():
        with open(local, "rb") as f:
            d = _merge(d, tomllib.load(f))
    return d


@dataclass
class WriteContext:
    """書き出しに要るものをまとめたもの。kind は "predict" か "judge"。"""
    kind: str
    strategy: StrategyConfig
    target_date: str
    out_dir: Path
    outputs: dict[str, Any]
    generated_at: str
    prediction: pd.DataFrame = field(default_factory=pd.DataFrame)
    labels: pd.DataFrame | None = None          # judge のときだけ
    trade_date: str | None = None
    warnings: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)   # FeatureSet.meta（files / gates / universe_count）
    exit_code: int = 0
    error: dict[str, Any] | None = None          # 止まったとき StopPredError.to_status()
    root: Path = ROOT
    written: list[Path] = field(default_factory=list)
    force: bool = False                          # 強制的に予想を出した（信頼度の基準で止めない）
    trial: bool = False                          # 出力先を out/ 以外にした（T_N_E に写さない。api.is_trial_out）
    features: pd.DataFrame | None = None         # 予想の対象銘柄（証拠の universe.csv）
    prediction_info: dict[str, Any] | None = None    # 答え合わせに使った予想の版（core/versions.for_judge）
    metrics: dict[str, Any] | None = None        # 9つの評価指標（evaluate/metrics.py）
    factcheck: dict[str, Any] | None = None      # 結果配信のファクトチェック（writers/factcheck.py が入れる）

    @property
    def files(self) -> dict[str, str]:
        return self.outputs["files"]

    def path(self, key: str) -> Path:
        return self.out_dir / self.files[key]

    @property
    def ok(self) -> bool:
        return self.error is None


def _evidence(ctx: WriteContext) -> list[Path]:
    """予想の証拠（core/versions.py）。書けなくても予想は止めない（警告に残す）。"""
    from stoppred.core.versions import write_evidence
    try:
        return write_evidence(ctx, ctx.features)
    except OSError as e:
        ctx.warnings.append(f"予想の証拠（evidence.json）を書けなかった: {type(e).__name__}: {e}")
        return []


def write_all(ctx: WriteContext, formats: list[str] | None = None) -> list[Path]:
    """formats を順に書く。status は必ず最後（_DONE / _JUDGED を置くため）、そのあと notify（配信）。"""
    fmts = list(formats if formats is not None else ctx.outputs[ctx.kind]["formats"])
    notify = "notify" in fmts or (formats is None and bool((ctx.outputs.get("notify") or {}).get("enabled")))
    fmts = [f for f in fmts if f != "notify"]
    if "status" in fmts:
        fmts = [f for f in fmts if f != "status"] + ["status"]
    if notify:
        fmts.append("notify")               # 配信は合図を置いた後（送れなくても予想は出ている）
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    for fmt in fmts:
        if fmt == "status" and ctx.kind == "predict" and ctx.ok:
            ctx.written.extend(_evidence(ctx))   # 予想のファイルを全部書いてから、合図の前に
        mod = importlib.import_module(f"stoppred.writers.{fmt}")
        ctx.written.extend(mod.write(ctx))
    return ctx.written
