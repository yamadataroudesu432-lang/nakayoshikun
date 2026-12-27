"""ニュース（適時開示の表題）の要約。predict.json・judge.json の material と、画像の備考に入れる文。

    好材料: 通期連結業績予想の修正（上方修正）
    好材料: 増配（剰余金の配当（中間配当・…） / 悪材料: 特別損失の計上
    開示: 執行役員の異動                         ← キーワード辞書に当たらない開示（材料とはみなさない）

- 項目は増やさない（ファイルの形は変えない）。material の中身がキーワードだけだったのを、表題まで入れる。
- 表題が途中で切れてキーワードが見えなくなるときは、前と同じキーワードを先に書く（前より情報が減らない）。
- 長さは WIDTH まで。erume の備考は2行（1行は全角で約29文字）で、はみ出すと erume は画像を作らずに止まる。
  erume が前に足す「一時S高（1,300円）・一時S安（1,000円）・」の分もあけてある。
"""
from __future__ import annotations

import re
import unicodedata

WIDTH = 34.0            # 全角の文字数
ASCII_WIDTH = 0.75      # 太字の英数字は半角より広い（erume・提供スペースの字体）
_HEAD = re.compile(r"^\s*[(【\[]?(?:開示事項の(?:経過|変更|中止)(?:・変更)?|訂正|速報|再送)[)】\]]\s*")
_TAIL = re.compile(r"(?:に関する|についての|について|の)?(?:お知らせ|ご報告|お詫び)\s*(?:\([^()]*\))?\s*$")


def _w(ch: str) -> float:
    return 1.0 if unicodedata.east_asian_width(ch) in "WFA" else ASCII_WIDTH


def width(s: str) -> float:
    return sum(_w(c) for c in s)


def cut(s: str, limit: float) -> str:
    """limit（全角の文字数）に収める。切ったら末尾を … にする。"""
    if width(s) <= limit:
        return s
    out, w = "", _w("…")
    for ch in s:
        w += _w(ch)
        if w > limit:
            break
        out += ch
    return out.rstrip(" 、,・(") + "…"


def clean_title(title: str) -> str:
    """表題の決まり文句（「（開示事項の経過）」「…に関するお知らせ」）を外す。中身が無くなるなら元のまま。"""
    t = re.sub(r"\s+", " ", str(title)).strip()
    s = _TAIL.sub("", _HEAD.sub("", t)).strip()
    return s if len(s) >= 2 else t


def _part(label: str, keywords: list[str], titles: list[str], limit: float) -> str:
    room = limit - width(label)
    body = "・".join(titles)
    if not body:
        return label + cut("・".join(keywords), room)
    shown = cut(body, room)
    if all(k in shown for k in keywords):
        return label + shown
    kw = "・".join(keywords)
    rest = room - width(kw) - 2                 # 2 はかっこの分
    return label + (f"{kw}（{cut(body, rest)}）" if rest >= 6 else cut(kw, room))


def summarize(good: list[str], bad: list[str], good_titles: list[str], bad_titles: list[str],
              other_titles: list[str], limit: float = WIDTH) -> str:
    """good・bad はキーワード（と自己株式立会外買付などの出来事）。表題は新しい順。無ければ ""。"""
    seen: set[str] = set()

    def uniq(xs: list[str]) -> list[str]:
        out = []
        for x in map(clean_title, xs):
            if x and x not in seen:
                seen.add(x)
                out.append(x)
        return out

    parts = [(lb, kw, uniq(ts)) for lb, kw, ts in
             (("好材料: ", good, good_titles), ("悪材料: ", bad, bad_titles)) if kw]
    if not parts:
        others = uniq(other_titles)
        return _part("開示: ", [], others[:1], limit) if others else ""
    if len(parts) == 1:
        return _part(*parts[0], limit)
    # 好材料・悪材料の両方: 片方が長くても、もう片方が消えないように分け合う（短い方の余りは長い方へ）
    room = limit - width(" / ")
    first = _part(*parts[0], room / 2)
    second = _part(*parts[1], room - width(first))
    first = _part(*parts[0], room - width(second))
    return f"{first} / {second}"
