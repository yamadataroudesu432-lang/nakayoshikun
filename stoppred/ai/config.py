"""ローカルAIの設定の読み書き。config/ai.toml（既定）に config/ai.local.toml（この PC だけ・画面で保存）を重ねる。"""
from __future__ import annotations

import copy
import tomllib
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "ai": {"enabled": False, "provider": "ollama", "endpoint": "", "model": "", "timeout_sec": 120,
           "max_items": 10, "temperature": 0.2, "keep_alive": "0", "num_thread": 0, "num_ctx": 4096},
    "scout": {"top_n": 15, "min_score": 3.0, "exclude_predicted": True, "low_priority": True, "weights": {}},
}
PROVIDERS = {"ollama": "Ollama", "openai": "LM Studio など（OpenAI 互換）"}
DEFAULT_ENDPOINTS = {"ollama": "http://127.0.0.1:11434", "openai": "http://127.0.0.1:1234/v1"}
# 画面から保存する [ai] のキー（ai.local.toml に書くもの）
SAVED_KEYS = ("enabled", "provider", "endpoint", "model", "timeout_sec", "max_items", "keep_alive", "num_thread")


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _read(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load_ai_config(root: str | Path) -> dict[str, Any]:
    cdir = Path(root) / "config"
    cfg = _merge(DEFAULTS, _read(cdir / "ai.toml"))
    cfg = _merge(cfg, _read(cdir / "ai.local.toml"))
    a = cfg["ai"]
    if a.get("provider") not in PROVIDERS:
        a["provider"] = "ollama"
    return cfg


def endpoint_of(ai: dict[str, Any]) -> str:
    ep = str(ai.get("endpoint") or "").strip() or DEFAULT_ENDPOINTS[ai.get("provider", "ollama")]
    return ep.rstrip("/")


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def save_ai_local(root: str | Path, values: dict[str, Any]) -> Path:
    """[ai] の値を config/ai.local.toml に保存する（他の節が書いてあれば残す）。"""
    path = Path(root) / "config" / "ai.local.toml"
    old = _read(path)
    ai = {**old.get("ai", {}), **{k: v for k, v in values.items() if k in SAVED_KEYS}}
    lines = ["# 画面（ツール → ローカルAIの設定）で保存した、この PC だけの設定。config/ai.toml の上に重ねて読む。",
             "[ai]"]
    lines += [f"{k} = {_toml_value(v)}" for k, v in ai.items()]
    for sec, body in old.items():
        if sec == "ai" or not isinstance(body, dict):
            continue
        lines += ["", f"[{sec}]"]
        lines += [f"{k} = {_toml_value(v)}" for k, v in body.items() if not isinstance(v, dict)]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".toml.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path
