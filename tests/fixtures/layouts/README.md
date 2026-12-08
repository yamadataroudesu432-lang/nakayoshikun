# レイアウトが崩れた見本（設計書 14.3）

test_layout.py が使う。jax 全銘柄_デイ と jpxquote の小さな見本（合成データ）。

| ファイル | 崩れ方 | 期待 |
|---|---|---|
| master_ok.csv | 正常 | 読める |
| master_swapped.csv | 列の並び替え | 読める（L1 名前で探す） |
| master_blank_rows.csv | 全列空の行が交互に入る | 読める（E18） |
| master_two_meta_rows.csv | 見出しの前にメタ情報2行 | 読める（L3） |
| master_cp932.csv | 文字コード cp932 | 読める（E07） |
| master_renamed.csv | base_px の列名が変わった | 止まる（L2） |
| master_code_is_price.csv | コード列に株価 | 止まる（L4） |
| master_max_min_swapped.csv | max_px と min_px が逆 | 止まる（L6） |
| master_no_header.csv | 見出し行なし | 止まる（L3） |
| master_numeric_header.csv | 見出しが 0〜6 の数字 | 止まる（L3、推測して読まない） |
| quote_ok.csv | 正常 | 読める |
| quote_prev_is_today.csv | 「前日終値」の中身が当日終値（E11） | 止まる（L6 検算） |
