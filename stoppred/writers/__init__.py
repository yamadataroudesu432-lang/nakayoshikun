"""書き出し（B）。設計書 2.3・11.2。形式ごとに1ファイル（json / xlsx / status / log）。

各形式のモジュールは write(ctx) -> list[Path] を持つ。どれを書くかは config/outputs.toml。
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


def load_outputs(root: str | Path = ROOT) -> dict[str, Any]:
    with open(Path(root) / "config" / "outputs.toml", "rb") as f:
        return tomllib.load(f)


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

    @property
    def files(self) -> dict[str, str]:
        return self.outputs["files"]

    def path(self, key: str) -> Path:
        return self.out_dir / self.files[key]

    @property
    def ok(self) -> bool:
        return self.error is None


def write_all(ctx: WriteContext, formats: list[str] | None = None) -> list[Path]:
    """formats を順に書く。status は必ず最後（_DONE / _JUDGED を置くため）。"""
    fmts = list(formats if formats is not None else ctx.outputs[ctx.kind]["formats"])
    if "status" in fmts:
        fmts = [f for f in fmts if f != "status"] + ["status"]
    ctx.out_dir.mkdir(parents=True, exist_ok=True)
    for fmt in fmts:
        mod = importlib.import_module(f"stoppred.writers.{fmt}")
        ctx.written.extend(mod.write(ctx))
    return ctx.written
