# plugins（補助スコア）

設計書 3.3「補助スコア」・11.3。到達率見積りに**加点するだけ**で、単独では銘柄を選ばない。

- 1ファイル1スコア。`score(row, direction, params) -> float` を持つ（0〜1 を返すのが目安）。
  - `row`: 候補の1行（特徴量の列 `contracts.FEATURE_COLUMNS` ＋ r・conditions など）
  - `direction`: `"up"`（S高）か `"down"`（S安）
  - `params`: `strategies/stop_next_day.toml` の `[scorer_params.<名前>]`
- 有効にするには `strategies/stop_next_day.toml` の `[scorers]` に `<名前> = 加点幅` を書く。
  加点 = `score(...) × 加点幅`。初期値はすべて 0（無効）。加点幅は較正（calibrate）の結果を見て人が決める。
- プラグインが例外を出したら、その銘柄の加点は 0 になり警告に残る。予想は止まらない。

| ファイル | 設計書 | 内容 |
| --- | --- | --- |
| sector_strength.py | 新A 業種 | 33業種の前日比率の上位 top_n（S安は下位）に入る業種なら 1 |
| short_squeeze.py | 新C 取組比率 | 取組比率 ≥ ratio_min かつ 売残前日比 > short_change_min なら S高に 1 |
| lending_restricted.py | 新D 貸株枯渇 | 日証金の貸借申込制限があれば S高に 1 |
| prev_stop_follow.py | 新E 前日S高の翌日 | 前日終値S高 → S高に follow、ザラ場タッチだけ → S安に fade |
