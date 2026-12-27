"""オリジナルの的中記号（ユーザーが記号と式を決める）。

答え合わせ（judge）のあと、決まった記号（◎☆〇×）とは別に、上から順に式を確かめ、最初に当てはまった記号を
「的中」列に出す（custom_mark 列。judge.json・records.csv に残る）。どれにも当てはまらなければ決まった記号のまま。
決まった記号（mark 列）は書き換えないので、到達率・較正・erume の受け渡しはこれまでどおり。

設定: config/marks.toml（見本。配布物）と、画面から保存した config/marks.local.toml（この PC だけ。あればこちら）。

  [[mark]]
  symbol = "△"
  name = "ほぼ変わらず"
  formula = "AND(ABS(騰落率) < 1, NOT(ストップ到達))"
  enabled = true

式は Excel の書き方でも Python の書き方でも書ける。
  - 先頭の = はあってもなくてもよい。= は「等しい」、<> は「等しくない」
  - 関数: AND OR NOT IF ABS MIN MAX ROUND（IF(条件, 真のとき, 偽のとき)）
  - 文字は "◎" のように " で囲む。全角の （ ）＜ ＞ ＝ ， なども使える
  - 使える項目は VARIABLES（値が無いときは比べると偽になる）
外部のコードは動かさない（四則演算・比較・上の関数・項目だけを許す小さな仕組みで計算する）。
"""
from __future__ import annotations

import ast
import math
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from stoppred.core.ticks import closed_at_stop

BUILTIN = (("◎", "終値がストップ値段（終値ストップ）"),
           ("☆", "ザラ場で一度ストップ値段に触れたが終値は届かず"),
           ("〇", "ストップには届かないが方向は当たり"),
           ("×", "方向が外れ（騰落率0も×）"))

# 式で使える項目（名前, 説明）。％の項目は 5 なら +5%
VARIABLES: tuple[tuple[str, str], ...] = (
    ("騰落率", "終値 ÷ 前日終値 − 1（％。+5 なら +5%）"),
    ("利益率", "予想した方向の騰落率（％。S安予想は下がれば +）"),
    ("始値率", "始値 ÷ 前日終値 − 1（％）"),
    ("高値率", "高値 ÷ 前日終値 − 1（％）"),
    ("安値率", "安値 ÷ 前日終値 − 1（％）"),
    ("前日終値", "円"), ("始値", "円"), ("高値", "円"), ("安値", "円"), ("終値", "円"),
    ("ストップ値段", "予想したストップ値段（円）"),
    ("終値ストップ", "終値がストップ値段（真か偽）"),
    ("ストップ到達", "場中に一度でもストップ値段に触れた（真か偽）"),
    ("S高", "ストップ高の予想（真か偽）"), ("S安", "ストップ安の予想（真か偽）"),
    ("順位", "1〜10"), ("確度", "\"◎\" \"○\" \"△\" \"参考\""),
    ("既定記号", "決まった記号 \"◎\" \"☆\" \"〇\" \"×\" \"－\""),
    ("損益", "100株の損益（円）"),
)

FUNCS: dict[str, Callable[..., Any]] = {}


class MarkFormulaError(ValueError):
    pass


def _num(v: Any) -> float:
    if v is None or isinstance(v, str):
        raise MarkFormulaError(f"数ではない: {v!r}")
    return float(v)


def _if(c, a, b=False):
    return a if c else b


FUNCS.update({
    "AND": lambda *a: all(bool(x) for x in a), "OR": lambda *a: any(bool(x) for x in a),
    "NOT": lambda a: not a, "IF": _if, "ABS": lambda a: abs(_num(a)),
    "MIN": lambda *a: min(_num(x) for x in a), "MAX": lambda *a: max(_num(x) for x in a),
    "ROUND": lambda a, n=0: round(_num(a), int(n)),
})
CONSTS = {"TRUE": True, "FALSE": False, "True": True, "False": False, "真": True, "偽": False}

_ZEN = str.maketrans({"（": "(", "）": ")", "＜": "<", "＞": ">", "＝": "=", "，": ",", "、": ",",
                      "＋": "+", "－": "-", "−": "-", "＊": "*", "×": "*", "／": "/", "÷": "/", "　": " ",
                      "≦": "<=", "≧": ">=", "≠": "!=", "！": "!", "”": '"', "“": '"', "％": "%",
                      **{chr(0xFF10 + i): str(i) for i in range(10)}, "．": "."})


def normalize(text: str) -> str:
    """Excel 風の式を Python の式へ（" の中はそのまま）。"""
    s = (text or "").strip()
    if s.startswith(("=", "＝")):
        s = s[1:]
    parts = re.split(r'("[^"]*"|“[^”]*”|”[^”]*”)', s)
    out = []
    for i, p in enumerate(parts):
        if i % 2:                                       # 文字（" の中）
            out.append('"' + p[1:-1] + '"')
            continue
        p = p.translate(_ZEN)
        p = p.replace("<>", "!=")
        p = re.sub(r"(?<![<>!=])=(?!=)", "==", p)
        p = re.sub(r"\bAND\b(?!\s*\()", " and ", p)
        p = re.sub(r"\bOR\b(?!\s*\()", " or ", p)
        p = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1)", p)  # 5% は 5（％の項目と同じ単位）
        out.append(p)
    return "".join(out)


_ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.UAdd,
            ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow, ast.Compare, ast.Eq, ast.NotEq,
            ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Call, ast.Name, ast.Load, ast.Constant, ast.IfExp)
VAR_NAMES = {n for n, _ in VARIABLES}


def compile_formula(text: str):
    """式を確かめて、計算できる形にする。だめなら MarkFormulaError（日本語の理由つき）。"""
    src = normalize(text)
    if not src:
        raise MarkFormulaError("式が空です")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as e:
        raise MarkFormulaError(f"式の書き方が読めません（{e.msg}）: {text}") from None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise MarkFormulaError(f"この式では使えない書き方があります: {type(node).__name__}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id.upper() not in FUNCS or node.keywords:
                name = getattr(node.func, "id", "?")
                raise MarkFormulaError(f"知らない関数: {name}（使えるのは {' '.join(FUNCS)}）")
            node.func.id = node.func.id.upper()
        if isinstance(node, ast.Name) and node.id not in VAR_NAMES and node.id.upper() not in FUNCS \
                and node.id not in CONSTS:
            raise MarkFormulaError(f"知らない項目: {node.id}（使える項目は {'・'.join(sorted(VAR_NAMES))}）")
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow) and not (
                    isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float))
                    and abs(node.right.value) <= 10 and not any(isinstance(x, ast.Pow) for x in ast.walk(node.left))):
                raise MarkFormulaError("べき乗（**）の右は 10 までの数だけです（重ねて書けません）")   # 9**9**9 で画面が固まる
            if isinstance(node.op, ast.Mult) and any(isinstance(x, ast.Constant) and isinstance(x.value, str)
                                                     for x in (node.left, node.right)):
                raise MarkFormulaError("文字に掛け算はできません")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, str, bool)):
            raise MarkFormulaError("使えない値があります")
    return compile(tree, "<式>", "eval")


def evaluate(code, values: dict[str, Any]) -> bool:
    env = {"__builtins__": {}, **FUNCS, **CONSTS, **values}
    try:
        return bool(eval(code, env))  # noqa: S307 （compile_formula で許した形だけ）
    except (TypeError, ValueError, ZeroDivisionError, MarkFormulaError, OverflowError):
        return False                                     # 値が無い（NaN・None）などは当てはまらない扱い


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
@dataclass
class Rule:
    symbol: str
    formula: str
    name: str = ""
    enabled: bool = True


def config_paths(root: Path) -> tuple[Path, Path]:
    return Path(root) / "config" / "marks.toml", Path(root) / "config" / "marks.local.toml"


def load_rules(root: Path) -> list[Rule]:
    base, local = config_paths(root)
    for p in (local, base):
        if p.exists():
            try:
                with open(p, "rb") as f:
                    d = tomllib.load(f)
            except (OSError, tomllib.TOMLDecodeError):
                continue
            out = []
            for m in d.get("mark", []) or []:
                sym = str(m.get("symbol", "")).strip()
                if sym:
                    out.append(Rule(sym, str(m.get("formula", "")), str(m.get("name", "")),
                                    bool(m.get("enabled", True))))
            return out
    return []


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def save_rules(root: Path, rules: list[Rule]) -> Path:
    """config/marks.local.toml に書く（この PC だけ）。式は保存の前に確かめる。"""
    for r in rules:
        if r.enabled:
            compile_formula(r.formula)
    lines = ["# オリジナルの的中記号（メイン画面の「表示 → 的中記号の設定」から保存）。上から順に確かめ、最初に当てはまったものを出す。"]
    for r in rules:
        lines += ["", "[[mark]]", f"symbol = {_q(r.symbol)}", f"name = {_q(r.name)}",
                  f"formula = {_q(r.formula)}", f"enabled = {'true' if r.enabled else 'false'}"]
    p = config_paths(root)[1]
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".toml.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def symbols(root: Path) -> list[str]:
    """表示に使う記号の並び（決まった記号 → オリジナルの記号、重なりは1回）。"""
    out = [s for s, _ in BUILTIN]
    for r in load_rules(root):
        if r.enabled and r.symbol not in out:
            out.append(r.symbol)
    return out


# ---------------------------------------------------------------------------
# 当てはめ
# ---------------------------------------------------------------------------
def _f(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or not b else (a / b - 1) * 100


def row_values(r: dict[str, Any], tol: float = 1e-6) -> dict[str, Any]:
    prev, opn, high, low, close = (_f(r.get(k)) for k in ("prev_close", "open", "high", "low", "close"))
    stop = _f(r.get("stop"))
    up = r.get("direction") == "up"
    ret = _f(r.get("return"))
    ret = ret * 100 if ret is not None else _pct(close, prev)
    touch = None
    if stop is not None:
        touch = (high is not None and high >= stop - tol) if up else (low is not None and low <= stop + tol)
    return {
        "騰落率": ret, "利益率": None if ret is None else (ret if up else -ret),
        "始値率": _pct(opn, prev), "高値率": _pct(high, prev), "安値率": _pct(low, prev),
        "前日終値": prev, "始値": opn, "高値": high, "安値": low, "終値": close, "ストップ値段": stop,
        "終値ストップ": closed_at_stop(close, stop, up, tol),
        "ストップ到達": bool(touch), "S高": up, "S安": not up,
        "順位": _f(r.get("rank")), "確度": str(r.get("confidence") or ""), "既定記号": str(r.get("mark") or ""),
        "損益": _f(r.get("pnl_100")),
    }


def compiled(rules: list[Rule]) -> list[tuple[str, Any]]:
    out = []
    for r in rules:
        if not r.enabled:
            continue
        try:
            out.append((r.symbol, compile_formula(r.formula)))
        except MarkFormulaError:
            continue                                     # 壊れた式は飛ばす（保存のときに確かめている）
    return out


def mark_for(values: dict[str, Any], rules_c: list[tuple[str, Any]]) -> str:
    for sym, code in rules_c:
        if evaluate(code, values):
            return sym
    return ""


def apply(rows: list[dict[str, Any]], rules: list[Rule]) -> list[str]:
    """行ごとのオリジナル記号（当てはまらなければ ""）。結果なし（－）の行は付けない。"""
    rc = compiled(rules)
    if not rc:
        return [""] * len(rows)
    return ["" if str(r.get("mark") or "") in ("", "－") else mark_for(row_values(r), rc) for r in rows]
