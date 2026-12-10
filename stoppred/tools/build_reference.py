"""config/stock_reference.csv を作り直す。

  python -m stoppred.tools.build_reference 抽出roid君1号_jquote_*.xlsx 抽出roid君1号_jpxquote_*.xlsx …
ファイルは名前順（＝取得日時順）に読み、後のファイルの値が勝つ。
"""
from __future__ import annotations

import sys
from pathlib import Path

from stoppred.core.reference import REF_NAME, build_reference
from stoppred.core.io_utils import write_csv
from stoppred.features import ROOT


def main(argv: list[str]) -> int:
    paths = sorted((Path(a) for a in argv), key=lambda p: p.name.split("_")[-2:])
    ref = build_reference(paths)
    out = ROOT / "config" / REF_NAME
    write_csv(ref, out)
    print(f"{out}: {len(ref)} 銘柄")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
