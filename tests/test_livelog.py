"""「実行中ログ」の画面（stoppred/gui/livelog.py）: 右の縦のボタンで切り替え・日本語の行・ファイルに残す。"""
import pytest

from conftest import ROOT

pytest.importorskip("tkinter")                       # stoppred.gui.livelog は tkinter を読む。無い Python では飛ばす（KI-01）
from stoppred.gui.livelog import Translator, tag_of  # noqa: E402


def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


def test_translator_keeps_japanese_and_folds_tracebacks():
    tr = Translator()
    assert tr("✓ pts.csv  ← 抽出ロイド君") == "✓ pts.csv  ← 抽出ロイド君"
    assert tr("") is None and tr("python -m stoppred collect --date 2026-12-08") is None
    assert tr("Traceback (most recent call last):") is None
    assert tr('  File "x.py", line 1, in <module>') is None
    out = tr("FileNotFoundError: [Errno 2] No such file")
    assert out.startswith("✗ エラーで止まりました") and "実行ログ" in out
    assert tr("api_key=abcdef") == "api_key=＊＊＊"                     # 秘密は出さない
    assert tag_of("✗ だめ") == "ng" and tag_of("⚠ 注意") == "warn" and tag_of("▶ 手順") == "head"


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "strategies").mkdir()
    for name in ("holidays.csv", "setup.toml", "sources.toml", "source_info.toml"):
        (root / "config" / name).write_bytes((ROOT / "config" / name).read_bytes())
    for p in (ROOT / "strategies").glob("*.toml"):
        (root / "strategies" / p.name).write_bytes(p.read_bytes())
    return root


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_live_page_switch_and_job_lines(repo):
    from stoppred.gui.app import App
    app = App(repo, "2026-12-10")
    try:
        app.tk.update()
        lv = app.live
        assert lv.side.winfo_ismapped() and app.body.winfo_ismapped() and not lv.page.winfo_ismapped()
        lv.job_start("予想用のデータを取り込む（2026-12-10）", ["予想用のデータを取り込む"])
        lv.step(1, 1, "予想用のデータを取り込む")
        for line in ["抽出ロイド君の日付フォルダ（data・output）: C:/x", "Traceback (most recent call last):",
                     "  File \"a.py\"", "ValueError: 日付が変"]:
            lv.add_output(line)
        lv.step_done("予想用のデータを取り込む", 1)
        lv.job_done("予想用のデータを取り込む（2026-12-10）", 1, False, 3.0)
        assert lv.unread > 0 and "実行中ログ" in lv.btn_live.cget("text")
        lv.btn_live.invoke()                                            # 右の縦のボタンで切り替え
        app.tk.update()
        assert lv.page.winfo_ismapped() and not app.body.winfo_ismapped() and lv.unread == 0
        text = lv.text.get("1.0", "end")
        assert "「予想用のデータを取り込む（2026-12-10）」を始めました" in text
        assert "手順 1/1" in text and "エラーで止まりました: 日付が変" in text and "File" not in text
        app.tk.focus_force()                                            # キーは入力の焦点がある窓に届く（Windows の CI）
        app.tk.update()
        app.tk.event_generate("<F9>")                                   # F9 でも戻る
        app.tk.update()
        assert app.body.winfo_ismapped() and not lv.page.winfo_ismapped()
        log = (repo / "logs" / "実行中ログ.log").read_text(encoding="utf-8")
        assert "を始めました" in log and "メイン画面を開きました" in log
        app.live_btn_var.set(False)                                     # ボタンを隠す（設定に残る）
        app._live_button_toggled()
        app.tk.update()
        assert not lv.side.winfo_ismapped()
        assert "live_button = false" in (repo / "config" / "gui.local.toml").read_text(encoding="utf-8")
    finally:
        app.tk.destroy()


def test_rotation_keeps_three(tmp_path, monkeypatch):
    import stoppred.gui.livelog as L
    lv = L.LiveLog.__new__(L.LiveLog)
    lv.log_path = tmp_path / "logs" / L.LOG_NAME
    lv.log_size = 0
    monkeypatch.setattr(L, "LOG_MAX", 50)
    for i in range(40):
        lv._write(f"line {i:03d} 実行中")
    names = sorted(p.name for p in lv.log_path.parent.iterdir())
    assert names == [L.LOG_NAME, L.LOG_NAME + ".1", L.LOG_NAME + ".2", L.LOG_NAME + ".3"]
