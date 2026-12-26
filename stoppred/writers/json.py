"""predict.json / judge.json（B）。設計書 11.2。

predict.json はスキーマ（schemas/predict.schema.json）の検証に通ってから書く。
外部ライブラリを増やさないため、スキーマで使っている範囲（type・required・const・enum・pattern・
minimum・maximum・items・$ref）だけを検証する小さな仕組みを持つ。
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred.strategies.base import LABEL_COLUMNS, PREDICTION_COLUMNS


class SchemaError(ValueError):
    pass


# ---------------------------------------------------------------------------
# 小さなスキーマ検証
# ---------------------------------------------------------------------------
_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def validate(value: Any, schema: dict[str, Any], root: dict[str, Any] | None = None,
             path: str = "$") -> None:
    root = root or schema
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/"):
            raise SchemaError(f"{path}: 外部参照は使えない {ref}")
        node: Any = root
        for part in ref[2:].split("/"):
            node = node[part]
        return validate(value, node, root, path)
    t = schema.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_TYPES[x](value) for x in ts):
            raise SchemaError(f"{path}: 型が {t} でない（{value!r}）")
    if "const" in schema and value != schema["const"]:
        raise SchemaError(f"{path}: {schema['const']!r} でない（{value!r}）")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: {schema['enum']} のどれでもない（{value!r}）")
    if isinstance(value, str) and "pattern" in schema and not re.search(schema["pattern"], value):
        raise SchemaError(f"{path}: 形が {schema['pattern']} でない（{value!r}）")
    if _TYPES["number"](value):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(f"{path}: {schema['minimum']} 未満")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(f"{path}: {schema['maximum']} 超")
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                raise SchemaError(f"{path}: {k} がない")
        for k, sub in schema.get("properties", {}).items():
            if k in value:
                validate(value[k], sub, root, f"{path}.{k}")
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(schema.get("properties", {}))
            if extra:
                raise SchemaError(f"{path}: 知らない項目 {sorted(extra)}")
    if isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            validate(v, schema["items"], root, f"{path}[{i}]")


def load_schema(ctx) -> dict[str, Any]:
    with open(Path(ctx.root) / ctx.outputs["json"]["schema"], encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# 中身
# ---------------------------------------------------------------------------
def _clean(v: Any) -> Any:
    """pandas / numpy の値を JSON に書ける値へ。NaN は null。"""
    if v is None:
        return None
    if isinstance(v, (bool,)):
        return v
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


# predict.json の1行に載せる列（PREDICTION_COLUMNS から direction を除き、内訳を少し足す）
PICK_EXTRA = ("function", "pts_session")
# judge.json に足す正解の値段（ある列だけ）
PRICE_DETAIL = ("prev_close", "open", "high", "low", "close")


def confidence_pct(hit_rate: Any) -> float | None:
    """到達率見積り（0〜1）→ 予想信頼度（%、小数1桁）。"""
    try:
        f = float(hit_rate)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else round(f * 100, 1)


def picks(pred: pd.DataFrame, direction: str, extra: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    cols = [c for c in PREDICTION_COLUMNS if c != "direction"] + \
        [c for c in PICK_EXTRA + extra if c in pred.columns]
    rows = pred.loc[pred["direction"] == direction].sort_values("rank")
    out = []
    for rec in rows[cols].to_dict("records"):
        d = {k: _clean(v) for k, v in rec.items()}
        d["rank"] = int(d["rank"])
        d["reference"] = bool(d["reference"])
        for k in ("name", "conditions", "confidence", "material", "sector", "reason"):
            d[k] = "" if d[k] is None else str(d[k])
        # 予想信頼度（%）: 到達率見積り hit_rate を % にしたもの（確度の記号 ◎○△ はそのまま。ユーザー要望 2026-12-13）
        d["confidence_pct"] = confidence_pct(d.get("hit_rate"))
        out.append(d)
    return out


def payload(ctx) -> dict[str, Any]:
    """predict.json（judge のときは judge.json）の中身。"""
    pred = ctx.prediction
    if ctx.kind == "judge" and ctx.labels is not None and len(pred):
        # 正解の4本値（prev_close・open・high・low・close）も載せる。erume が「一時S高（○円）」や
        # 逆方向の一時ストップ、100株売買の損益表を作るのに使う（項目の追加は契約上自由）。
        lab = ctx.labels.drop(columns=[c for c in ctx.labels.columns
                                       if c in pred.columns and c not in ("direction", "code")])
        pred = pred.merge(lab, on=["direction", "code"], how="left")
        extra = tuple(c for c in LABEL_COLUMNS if c not in ("direction", "code")) + \
            tuple(c for c in PRICE_DETAIL if c in pred.columns) + \
            (("custom_mark",) if "custom_mark" in pred.columns else ())
    else:
        extra = ()
    st = ctx.strategy
    d: dict[str, Any] = {
        "schema_version": ctx.outputs["json"]["schema_version"],
        "strategy": st.name,
        "target_date": ctx.target_date,
        "generated_at": ctx.generated_at,
        "rule_version": str(st.params.get("rule_version", "")),
        "warnings": list(ctx.warnings),
        "stop_high": picks(pred, "up", extra) if len(pred) else [],
        "stop_low": picks(pred, "down", extra) if len(pred) else [],
    }
    if ctx.trade_date:
        d["trade_date"] = ctx.trade_date
    d["exit_code"] = ctx.exit_code
    if ctx.kind == "predict" and (ctx.meta or {}).get("data_quality"):
        # データの集まり具合・信用度（目安）・代用した入力（core/readiness.py）。項目の追加は契約上自由
        d["data_quality"] = ctx.meta["data_quality"]
    if ctx.kind == "judge":
        d["summary"] = summary(pred) if len(pred) and "mark" in pred.columns else {}
        if ctx.prediction_info:
            d["prediction"] = ctx.prediction_info       # どの版の予想の答え合わせか
        if ctx.metrics:
            d["metrics"] = ctx.metrics                  # 9つの評価指標（summary とは数え方が違う。evaluate/metrics.py）
    img = image_columns(ctx)
    if img:
        d["image"] = img
    return d


def image_columns(ctx) -> dict[str, Any] | None:
    """画像（提供スペース）に出す列（config/control.toml の [image]・メイン画面の「設定」→「画像の列」）。
    erume が画像を作るときに読む。split は出し方（both 1枚 / separate 上昇・下落を別々 / up / down）。項目の追加は契約上自由。"""
    try:
        from stoppred.control import image_spec, load_control, pick_counts
        cfg = load_control(ctx.root)
        counts = pick_counts(cfg)
        spec = image_spec(cfg, ctx.kind == "judge")
        split = str(cfg["image"].get("split", "both"))
        from stoppred.imaging import norm_style
        style = norm_style(cfg.get("image_style"))
    except Exception:  # noqa: BLE001
        return None
    # style: 見た目（「設定」→「画像の文字と色」）。フォントはファイル名だけ（空 = 仕様どおり）。色は #RRGGBB、
    # 大きさは画像の画素（body_size 0 = 列ごとの仕様の大きさ）
    style = {k: (Path(v).name if k.endswith("_font") and v else v) for k, v in style.items()}
    # counts: 予想する銘柄数（「設定」→「銘柄数」）。画像の行数（0 の方向は描かない）
    return {"columns": [{"key": k, "label": label} for k, label, _, _ in spec], "split": split, "style": style,
            "counts": counts}


def summary(pred: pd.DataFrame) -> dict[str, Any]:
    """方向別の到達率（◎＋☆）と方向的中率（◎☆〇）。結果なし（－）は数えない。"""
    out = {}
    for d, key in (("up", "stop_high"), ("down", "stop_low")):
        g = pred.loc[(pred["direction"] == d) & (pred["mark"].isin(["◎", "☆", "〇", "×"]))]
        n = len(g)
        out[key] = {
            "n": n,
            "marks": {m: int((g["mark"] == m).sum()) for m in ("◎", "☆", "〇", "×")},
            "reach_rate": round(float(g["mark"].isin(["◎", "☆"]).mean()), 6) if n else None,
            "direction_rate": round(float(g["mark"].isin(["◎", "☆", "〇"]).mean()), 6) if n else None,
        }
    return out


def write(ctx) -> list[Path]:
    if not ctx.ok:
        return []
    d = payload(ctx)
    validate(d, load_schema(ctx))
    key = "predict_json" if ctx.kind == "predict" else "judge_json"
    p = ctx.path(key)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    return [p]


def read_prediction(path: str | Path) -> tuple[dict[str, Any], pd.DataFrame]:
    """predict.json を読み、予想の表（direction 列つき）に戻す。judge が使う。"""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    rows = []
    for key, direction in (("stop_high", "up"), ("stop_low", "down")):
        for r in d.get(key, []):
            rows.append({"direction": direction, **r})
    df = pd.DataFrame(rows)
    if len(df):
        df["code"] = df["code"].astype(str)
        for c in ("base", "stop", "pts", "pts_value", "r", "hit_rate"):
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return d, df
