"""予想パターンの登録（B）。設計書 13章。

strategies/<name>.toml を読んで StrategyConfig を作り、
stoppred/strategies/<name>/ の STRATEGY クラス（base.Strategy の子）と組にして返す。

    from stoppred.strategies.registry import load_strategy
    st = load_strategy("stop_next_day")
    pred = st.score(st.select(features, st.cfg), st.cfg)

パターンを足すときは strategies/<name>.toml と stoppred/strategies/<name>/__init__.py
（STRATEGY = クラス）を置くだけでよい。このファイルは触らない。
"""
from __future__ import annotations

import importlib
import tomllib
from pathlib import Path
from typing import Any

from stoppred.strategies.base import Strategy, StrategyConfig

ROOT = Path(__file__).resolve().parents[2]

# StrategyConfig の項目に直接入れる toml のキー（設計書 13.1）。それ以外は params に入る。
_FIELDS = ("name", "title", "horizon_days", "directions", "n", "universe", "features",
           "label", "rank", "entry", "exit", "output_sheets")
_REQUIRED = ("name", "title", "horizon_days", "directions", "n")


class StrategyNotFound(Exception):
    pass


def strategies_dir(root: str | Path = ROOT) -> Path:
    return Path(root) / "strategies"


def available(root: str | Path = ROOT) -> list[str]:
    """strategies/*.toml のうち実装（stoppred/strategies/<name>/）があるものの名前。"""
    out = []
    for p in sorted(strategies_dir(root).glob("*.toml")):
        if (Path(__file__).parent / p.stem / "__init__.py").exists():
            out.append(p.stem)
    return out


def load_config(name: str, root: str | Path = ROOT, *, overrides: dict[str, Any] | None = None
                ) -> StrategyConfig:
    path = strategies_dir(root) / f"{name}.toml"
    if not path.exists():
        raise StrategyNotFound(f"パターン定義がありません: {path}")
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    missing = [k for k in _REQUIRED if k not in raw]
    if missing:
        raise StrategyNotFound(f"{path.name}: 必須の項目がありません {missing}")
    if raw["name"] != name:
        raise StrategyNotFound(f"{path.name}: name が {raw['name']!r}（ファイル名と違う）")
    kw = {k: raw[k] for k in _FIELDS if k in raw}
    params = {k: v for k, v in raw.items() if k not in _FIELDS}
    if overrides:
        kw.update({k: v for k, v in overrides.items() if k in _FIELDS})
        params.update({k: v for k, v in overrides.items() if k not in _FIELDS})
    return StrategyConfig(**kw, params=params, raw=raw)


def load_strategy(name: str = "stop_next_day", root: str | Path = ROOT, *,
                  overrides: dict[str, Any] | None = None) -> Strategy:
    """パターンを読み込んで実体を返す。overrides は --n などコマンドからの上書き。"""
    cfg = load_config(name, root, overrides=overrides)
    try:
        mod = importlib.import_module(f"stoppred.strategies.{name}")
    except ModuleNotFoundError as e:
        raise StrategyNotFound(f"パターンの実装がありません: stoppred/strategies/{name}/") from e
    cls = getattr(mod, "STRATEGY", None)
    if cls is None or not (isinstance(cls, type) and issubclass(cls, Strategy)):
        raise StrategyNotFound(f"stoppred.strategies.{name} に STRATEGY（Strategy の子クラス）がありません")
    return cls(cfg)
