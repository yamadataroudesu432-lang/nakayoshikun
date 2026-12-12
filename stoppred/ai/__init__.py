"""ローカルAI（任意）。既定はオフ。config/ai.toml の [ai] と、画面で保存した config/ai.local.toml を読む。

    from stoppred.ai import load_ai_config, LocalAI
    cfg = load_ai_config(root)          # {"ai": {...}, "scout": {...}}
    ai = LocalAI(cfg["ai"])
    ai.models()                          # 入っているモデルの名前
    ai.chat(system, user)                # 返事の文字

追加のライブラリは使わない（標準の urllib）。PC の中の AI サーバー（Ollama・LM Studio など）に話しかけるだけ。
予想（predict）・答え合わせ（judge）はこれを使わない。
"""
from stoppred.ai.client import AIError, LocalAI
from stoppred.ai.config import load_ai_config, save_ai_local

__all__ = ["AIError", "LocalAI", "load_ai_config", "save_ai_local"]
