"""鍵・トークン・Webhook の URL を伏せる（画面のログと、共通の受け渡し情報で使う）。"""
from __future__ import annotations

import re

_SECRET = re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[=:：＝]\s*\S+")
_SECRET_BEARER = re.compile(r"(?i)\b(bearer)\s+\S+")
_SECRET_URL = re.compile(r"(?i)((?:discord(?:app)?\.com/api/webhooks|hooks\.slack\.com/services)/)\S+")   # URL 自体が鍵


def mask_secrets(s: str) -> str:
    """ログに出す前に、鍵・トークン・Webhook の URL を伏せる。"""
    s = _SECRET.sub(lambda x: f"{x.group(1)}=＊＊＊", s)
    s = _SECRET_BEARER.sub(lambda x: f"{x.group(1)} ＊＊＊", s)
    return _SECRET_URL.sub(lambda x: f"{x.group(1)}＊＊＊", s)
