"""ローカルAIサーバーへの問い合わせ（標準の urllib だけ）。

- provider = "ollama": GET /api/tags（モデル一覧）・POST /api/chat
- provider = "openai": GET /models・POST /chat/completions（LM Studio・llama.cpp server・vLLM など）

PC の中のサーバーに話すので、社内プロキシ（HTTP_PROXY）は通さない。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

from stoppred.ai.config import endpoint_of


class AIError(Exception):
    """AI サーバーにつながらない・返事が読めない。呼ぶ側は AI なしで続ける。"""


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LocalAI:
    def __init__(self, ai: dict[str, Any], opener: Any = None):
        self.cfg = ai
        self.provider = ai.get("provider", "ollama")
        self.base = endpoint_of(ai)
        self.timeout = float(ai.get("timeout_sec") or 120)
        self.opener = opener or _OPENER
        self._model = str(ai.get("model") or "").strip()

    # ---- 通信 ----------------------------------------------------------------
    def _request(self, path: str, body: dict[str, Any] | None = None, timeout: float | None = None) -> Any:
        url = self.base + path
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(req, timeout=timeout or self.timeout) as r:
                text = r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", errors="replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            raise AIError(f"AI サーバーがエラーを返した（HTTP {e.code}）: {url} {detail}".strip()) from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise AIError(f"AI サーバーにつながらない（{url}）: {reason}。"
                          f"{'Ollama' if self.provider == 'ollama' else 'LM Studio などのサーバー'}が起動しているか確かめてください") from e
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise AIError(f"AI サーバーの返事が JSON ではない: {text[:200]}") from e

    # ---- モデル ----------------------------------------------------------------
    def models(self, timeout: float = 5) -> list[str]:
        if self.provider == "ollama":
            d = self._request("/api/tags", timeout=timeout)
            return [m.get("name") or m.get("model") for m in d.get("models", []) if m.get("name") or m.get("model")]
        d = self._request("/models", timeout=timeout)
        return [m.get("id") for m in d.get("data", []) if m.get("id")]

    @property
    def model(self) -> str:
        if not self._model:
            names = self.models()
            if not names:
                raise AIError("AI サーバーにモデルが1つも入っていない（例: ollama pull <モデル名>）")
            self._model = names[0]
        return self._model

    # ---- 会話 ----------------------------------------------------------------
    def chat(self, system: str, user: str, *, json_mode: bool = True) -> str:
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        temp = float(self.cfg.get("temperature", 0.2))
        if self.provider == "ollama":
            opts: dict[str, Any] = {"temperature": temp}
            if int(self.cfg.get("num_thread") or 0) > 0:
                opts["num_thread"] = int(self.cfg["num_thread"])
            if int(self.cfg.get("num_ctx") or 0) > 0:
                opts["num_ctx"] = int(self.cfg["num_ctx"])
            body: dict[str, Any] = {"model": self.model, "messages": msgs, "stream": False, "options": opts}
            if str(self.cfg.get("keep_alive", "")) != "":
                ka = str(self.cfg["keep_alive"])
                body["keep_alive"] = int(ka) if ka.lstrip("-").isdigit() else ka
            if json_mode:
                body["format"] = "json"
            d = self._request("/api/chat", body)
            text = (d.get("message") or {}).get("content", "")
        else:
            body = {"model": self.model, "messages": msgs, "temperature": temp, "stream": False}
            d = self._request("/chat/completions", body)
            try:
                text = d["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as e:
                raise AIError(f"AI サーバーの返事の形が違う: {str(d)[:200]}") from e
        return strip_thinking(text)

    def check(self) -> list[str]:
        """接続確認の結果（画面・CLI 用の行）。つながらなければ AIError。"""
        names = self.models()
        lines = [f"✓ {self.base} につながった（{'Ollama' if self.provider == 'ollama' else 'OpenAI 互換'}）",
                 f"  入っているモデル: {', '.join(names) if names else '（無し）'}"]
        if not names:
            lines.append("⚠ モデルが入っていない（例: ollama pull <モデル名>）")
        elif self._model and self._model not in names:
            lines.append(f"⚠ 設定のモデル {self._model} が見つからない（上の一覧から選んでください）")
        else:
            lines.append(f"  使うモデル: {self.model}")
        return lines


def strip_thinking(text: str) -> str:
    """考え中の部分（<think>…</think>）を落とす。"""
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def parse_json(text: str) -> Any:
    """返事から JSON を取り出す（```json … ``` で囲まれていても、前後に文があってもよい）。"""
    t = strip_thinking(text)
    m = re.search(r"```(?:json)?\s*(.*?)```", t, flags=re.S)
    if m:
        t = m.group(1)
    for opener, closer in (("{", "}"), ("[", "]")):
        i, j = t.find(opener), t.rfind(closer)
        if i != -1 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except json.JSONDecodeError:
                continue
    raise AIError(f"AI の返事から JSON を読めなかった: {t[:200]}")
