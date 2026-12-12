"""操作ガイド（docs/guide/index.html）がメニューから開けて、章の形がそろっていること。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "guide" / "index.html"


def test_guide_sections_are_well_formed():
    html = GUIDE.read_text(encoding="utf-8")
    secs = re.findall(r'<section id="([^"]+)" data-title="([^"]+)"', html)
    assert len(secs) >= 10
    ids = [s[0] for s in secs]
    assert len(ids) == len(set(ids)), "章の id が重なっている"
    for target in re.findall(r'href="#([^"]+)"', html):
        assert target in ids, f"#{target} の章が無い"
    assert "https://" not in html.split("<body>", 1)[1], "外部のファイルを読まない（オフラインで開ける）"


def test_menu_opens_guide():
    app = (ROOT / "stoppred" / "gui" / "app.py").read_text(encoding="utf-8")
    assert '"docs" / "guide" / "index.html"' in app
