"""一括セットアップ（python -m stoppred setup）。タスク スケジューラ・crontab はコマンドを横取りして確かめる。"""
import shutil
from datetime import date
from pathlib import Path, PurePosixPath

import pytest

from conftest import ROOT
from stoppred.collect import extractor_out_dir, load_collect_config
from stoppred.tools.setup_env import (CRON_BEGIN, CRON_END, cron_block, find_extractor, normalize_extractor,
                                      replace_cron_block, run_setup, task_xml, TASKS)


def _no_net():
    raise OSError("ネットなし")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "nakayoshikun"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures", ".venv",
                                                              "__pycache__", "*.egg-info", "collect.local.toml"))
    return root


@pytest.fixture
def extractor(tmp_path):
    out = tmp_path / "extractor-droid-no1-main" / "output"
    (out / "manifest").mkdir(parents=True)
    (out / "manifest" / "20261209_053000_batch_stop_pre.json").write_text("{}", encoding="utf-8")
    return out


class FakeRunner:
    def __init__(self, fail_xml=False, crontab="", no_crontab=False):
        self.calls, self.fail_xml, self.crontab, self.no_crontab = [], fail_xml, crontab, no_crontab
        self.xml = {}

    def __call__(self, cmd, input_text=None):
        self.calls.append(cmd)
        if cmd[0] == "schtasks" and "/XML" in cmd:
            self.xml[cmd[cmd.index("/TN") + 1]] = Path(cmd[cmd.index("/XML") + 1]).read_text(encoding="utf-16")
            return (1, "エラー") if self.fail_xml else (0, "成功")
        if cmd[0] == "schtasks":
            return 0, "成功"
        if cmd[0] == "crontab":
            if self.no_crontab:
                return 127, ""
            if cmd[1] == "-l":
                return (0, self.crontab) if self.crontab else (1, "no crontab for user")
            self.crontab = input_text
            return 0, ""
        return 127, ""


def test_setup_windows_registers_tasks_and_writes_local_config(repo, extractor):
    run = FakeRunner()
    rc = run_setup(repo, extractor_out=str(extractor.parent), system="Windows", run=run,
                   today=date(2026, 12, 10), fetch=_no_net, echo=False)
    assert rc == 0
    for d in ("data/raw", "data/history", "out"):
        assert (repo / d).is_dir()
    # 抽出ロイド君のフォルダ（output の親）を渡しても output を使い、この PC だけの設定に書く
    cfg = load_collect_config(repo)
    assert extractor_out_dir(cfg, repo) == extractor
    assert "collect.local.toml" in (repo / ".gitignore").read_text(encoding="utf-8")
    # タスク スケジューラ: 3つを XML で登録し、登録できたか確かめる（＋ログオン時の自動読み込み）
    assert set(run.xml) == {"仲良し君 予想", "仲良し君 答え合わせ", "仲良し君 較正", "仲良し君 自動読み込み"}
    w = run.xml["仲良し君 自動読み込み"]
    assert "<LogonTrigger>" in w and "-m stoppred watch" in w and "<ExecutionTimeLimit>PT0S" in w
    assert "<Priority>7</Priority>" in w                      # 低い優先度で動かす（重くしない）
    assert ["schtasks", "/Run", "/TN", "仲良し君 自動読み込み"] in run.calls
    x = run.xml["仲良し君 予想"]
    assert "T06:00:00</StartBoundary>" in x and "<Monday/>" in x and "<Saturday/>" not in x
    assert "<WakeToRun>true</WakeToRun>" in x and "<StartWhenAvailable>true</StartWhenAvailable>" in x
    assert f'"{repo / "scripts" / "daily_predict.bat"}"' in x
    assert "T19:00:00" in run.xml["仲良し君 答え合わせ"]
    assert "<Saturday/>" in run.xml["仲良し君 較正"]
    assert ["schtasks", "/Query", "/TN", "仲良し君 予想"] in run.calls
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8")
    assert "合成データで予想を1回作れました" in log
    assert "セットアップ完了" in log


def test_setup_windows_falls_back_to_simple_schtasks(repo, extractor):
    run = FakeRunner(fail_xml=True)
    rc = run_setup(repo, extractor_out=str(extractor), system="Windows", run=run, fetch=_no_net, echo=False)
    assert rc == 0
    simple = [c for c in run.calls if c[:2] == ["schtasks", "/Create"] and "/TR" in c]
    assert len(simple) == 4 and "ONLOGON" in simple[-1]
    c = simple[0]
    assert c[c.index("/TR") + 1] == f'"{repo / "scripts" / "daily_predict.bat"}"'
    assert c[c.index("/D") + 1] == "MON,TUE,WED,THU,FRI" and c[c.index("/ST") + 1] == "06:00"


def test_setup_unix_installs_cron_block_idempotently(repo, extractor):
    run = FakeRunner(crontab="MAILTO=me\n0 1 * * * echo other\n")
    assert run_setup(repo, extractor_out=str(extractor), system="Linux", run=run, fetch=_no_net, echo=False) == 0
    first = run.crontab
    assert first.startswith("MAILTO=me\n0 1 * * * echo other\n")
    assert first.count(CRON_BEGIN) == 1 and "daily_predict.sh" in first and "weekly_calibrate.sh" in first
    run_setup(repo, extractor_out=str(extractor), system="Linux", run=run, fetch=_no_net, echo=False)
    assert run.crontab == first                                  # 何度やっても同じ
    run_setup(repo, system="Linux", run=run, unschedule=True, echo=False)
    assert CRON_BEGIN not in run.crontab and "echo other" in run.crontab


def test_setup_without_crontab_or_extractor_is_only_a_warning(repo, tmp_path, monkeypatch):
    # 抽出ロイド君はホームフォルダ（~・~/Desktop など）からも探すので、本物が入っている PC でも「無い」状態にする
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    run = FakeRunner(no_crontab=True)
    rc = run_setup(repo, system="Linux", run=run, fetch=_no_net, echo=False)
    assert rc == 0                                               # ⚠ だけ（手でファイルを置く運用もある）
    assert not (repo / "config" / "collect.local.toml").exists()


def test_setup_dry_run_changes_nothing(repo, extractor):
    run = FakeRunner()
    before = (repo / "config" / "holidays.csv").read_bytes()
    assert run_setup(repo, extractor_out=str(extractor), system="Windows", run=run, dry_run=True,
                     fetch=_no_net, echo=False) == 0
    assert run.calls == [] and not (repo / "out").exists()
    assert not (repo / "config" / "collect.local.toml").exists()
    assert (repo / "config" / "holidays.csv").read_bytes() == before


def test_setup_adds_missing_calendar_year(repo, extractor):
    run_setup(repo, extractor_out=str(extractor), schedule=False, today=date(2027, 1, 4), fetch=_no_net,
              echo=False, system="Linux", run=FakeRunner())
    from stoppred.core.jp_calendar import read_holidays_csv
    years = {d.year for d in read_holidays_csv(repo / "config" / "holidays.csv")}
    assert {2026, 2027, 2028} <= years


def test_find_extractor_and_normalize(tmp_path, extractor):
    root = tmp_path / "nakayoshikun"
    root.mkdir()
    cfg = {"extractor": {"names": ["extractor-droid-no1"], "search": [".."]}}
    assert find_extractor(root, cfg) == [extractor.resolve()]
    assert normalize_extractor(extractor.parent) == extractor
    assert normalize_extractor(extractor) == extractor


def test_task_xml_escapes_paths():
    x = task_xml(TASKS[0], Path("C:/a & b/scripts/daily_predict.bat"), Path("C:/a & b"), "06:00",
                 user="PC\\r", wake=False, start_when_available=True, start=date(2026, 12, 10))
    assert "a &amp; b" in x and "<UserId>PC\\r</UserId>" in x and "<WakeToRun>false</WakeToRun>" in x
    assert "<StartBoundary>2026-12-10T06:00:00</StartBoundary>" in x


def test_cron_block_and_replace():
    cfg = {"schedule": {"predict": "6:05", "judge": "19:00", "calibrate": "09:00"}}
    b = cron_block(PurePosixPath("/x/naka yoshi"), cfg, jst=False)  # crontab は macOS / Linux だけ
    assert "CRON_TZ=Asia/Tokyo" in b and "5 6 * * 1-5 '/x/naka yoshi/scripts/daily_predict.sh'" in b
    assert "CRON_TZ" not in cron_block(PurePosixPath("/x"), cfg, jst=True)
    cur = f"A\n{CRON_BEGIN}\nold\n{CRON_END}\nB\n"
    new = replace_cron_block(cur, b)
    assert "old" not in new and new.startswith("A\nB\n") and new.count(CRON_BEGIN) == 1


def test_setup_calendar_locked_file_is_a_warning_when_years_are_present(repo, extractor, monkeypatch):
    """実機（2026-12-10）: holidays.csv.tmp → holidays.csv が WinError 5。年がそろっていれば ⚠ で続ける。"""
    import stoppred.core.jp_calendar as jc
    p = repo / "config" / "holidays.csv"
    p.write_bytes(p.read_bytes()[3:])                            # BOM なしの古いファイル

    def locked(path, rows, **kw):
        raise jc.HolidaysWriteError(Path(path), PermissionError(5, "アクセスが拒否されました"))
    monkeypatch.setattr(jc, "write_holidays_csv", locked)
    rc = run_setup(repo, extractor_out=str(extractor), schedule=False, system="Windows", run=FakeRunner(),
                   today=date(2026, 12, 11), fetch=_no_net, echo=False)
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8")
    assert rc == 0 and "✗" not in log.split("■ 3.")[1].split("■ 4.")[0]
    assert "Excel などで開いていたら閉じて" in log
    rc = run_setup(repo, extractor_out=str(extractor), schedule=False, system="Windows", run=FakeRunner(),
                   today=date(2027, 1, 4), fetch=_no_net, echo=False)
    assert rc == 1                                               # 2028 年を入れられないのは ✗


# ---------------------------------------------------------------------------
# 7. メイン画面（デスクトップのショートカット・最後に開く）。R（2026-12-10）「起動 bat が無い・自動でメイン画面が開かない」
# ---------------------------------------------------------------------------
def _lnk_bytes(root):
    """WScript.Shell が作る .lnk の代わり（先頭の印と作業フォルダ＝UTF-16 のパス）。"""
    return b"\x4c\x00\x00\x00" + b"\x00" * 80 + str(root).encode("utf-16-le")


class GuiRunner(FakeRunner):
    """powershell・cscript（ショートカット作り）と .venv の python -c（tkinter の確認）も横取りする。
    ps_out=True なら本物と同じく .lnk を書く。False なら PowerShell も cscript も失敗する。"""
    def __init__(self, tk_ok=True, ps_out=True, ps_err="Exception calling \"Save\": CreateShortcut で失敗",
                 cs_ok=False, **kw):
        super().__init__(**kw)
        self.tk_ok, self.ps_out, self.ps_err, self.cs_ok = tk_ok, ps_out, ps_err, cs_ok

    def __call__(self, cmd, input_text=None):
        if Path(cmd[0]).name.lower().startswith("powershell"):
            self.calls.append(cmd)
            ps = _ps_script(cmd)
            lnk = Path(ps.split("$p='", 1)[1].split("';", 1)[0].replace("''", "'"))
            if self.ps_out:
                root = ps.split("$s.WorkingDirectory='", 1)[1].split("';", 1)[0].replace("''", "'")
                lnk.write_bytes(_lnk_bytes(root))
                return 0, "#< CLIXML\nNAKAYOSHI_OK " + str(lnk) + "\n<Objs Version=\"1.1.0.1\"><Obj S=\"progress\"/></Objs>"
            return 1, f"NAKAYOSHI_ERR {self.ps_err}\nNAKAYOSHI_ERR 言語モード=FullLanguage"
        if Path(cmd[0]).name.lower().startswith("cscript"):
            self.calls.append(cmd)
            vbs = Path(cmd[-1]).read_bytes()
            assert vbs[:2] == b"\xff\xfe"
            text = vbs[2:].decode("utf-16-le")
            if self.cs_ok:
                lnk = text.split('CreateShortcut("', 1)[1].split('")', 1)[0]
                root = text.split('s.WorkingDirectory = "', 1)[1].split('"', 1)[0]
                Path(lnk).write_bytes(_lnk_bytes(root))
                return 0, "NAKAYOSHI_OK"
            return 1, "NAKAYOSHI_ERR 書き込みできません。 (70)"
        if len(cmd) >= 3 and cmd[1] == "-c" and "tkinter" in cmd[2]:
            self.calls.append(cmd)
            return (0, "") if self.tk_ok else (1, "ModuleNotFoundError: No module named 'tkinter'")
        return super().__call__(cmd, input_text)


def _home(tmp_path):
    """デスクトップのある利用者フォルダ（日本語・空白入り、OneDrive に移したデスクトップ）。"""
    desk = tmp_path / "Users" / "山田 太郎" / "OneDrive" / "デスクトップ"
    desk.mkdir(parents=True, exist_ok=True)
    return {"USERPROFILE": str(desk.parent.parent)}, desk


class FakePopen:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        return object()


def _fake_venv(root, windows=True):
    for rel in ((".venv/Scripts/python.exe", ".venv/Scripts/pythonw.exe") if windows else (".venv/bin/python",)):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"")


def _ps_script(cmd):
    import base64
    return base64.b64decode(cmd[cmd.index("-EncodedCommand") + 1]).decode("utf-16-le")


def test_setup_windows_makes_desktop_shortcut_and_opens_main_screen(repo, extractor, tmp_path):
    _fake_venv(repo)
    env, desk = _home(tmp_path)
    run, popen = GuiRunner(), FakePopen()
    rc = run_setup(repo, extractor_out=str(extractor), system="Windows", run=run, today=date(2026, 12, 10),
                   fetch=_no_net, echo=False, open_gui=True, popen=popen, environ={"PATH": "x", **env})
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8")
    assert rc == 0, log
    step7 = log.split("■ 7. メイン画面")[1]
    # PowerShell の出力に CLIXML（進み具合）が混ざっても、.lnk が本当にできていれば成功
    assert f"デスクトップに「仲良し君」のショートカットを作りました（{desk / '仲良し君.lnk'}）" in step7
    assert "メイン画面を開きました" in step7 and "デスクトップの「仲良し君」か" in step7
    ps = _ps_script(next(c for c in run.calls if c[0] == "powershell"))
    assert f"$p='{desk / '仲良し君.lnk'}'" in ps and "$ProgressPreference='SilentlyContinue'" in ps
    assert "✓ 作った" in (repo / "logs" / "launcher.log").read_text(encoding="utf-8")
    # 2回目からは作り直さない（PowerShell を起動しない＝軽い）
    run2 = GuiRunner()
    run_setup(repo, extractor_out=str(extractor), system="Windows", run=run2, today=date(2026, 12, 10),
              fetch=_no_net, echo=False, open_gui=False, environ=env)
    step7 = (repo / "out" / "setup.log").read_text(encoding="utf-8").split("■ 7. メイン画面")[-1]
    assert "はもうある（作り直さない）" in step7 and not any(c[0] == "powershell" for c in run2.calls)
    assert f"$s.TargetPath='{repo / '.venv' / 'Scripts' / 'pythonw.exe'}'" in ps
    assert "$s.Arguments='-m stoppred gui'" in ps and f"$s.WorkingDirectory='{repo}'" in ps
    assert "nakayoshi.ico,0'" in ps
    # メイン画面は .venv の pythonw.exe で、setup の黒い画面から切り離して開く
    assert len(popen.calls) == 1
    cmd, kw = popen.calls[0]
    assert cmd == [str(repo / ".venv" / "Scripts" / "pythonw.exe"), "-m", "stoppred", "gui"]
    assert kw["cwd"] == str(repo) and kw["creationflags"] & 0x8 and kw["env"]["PYTHONUTF8"] == "1"


def test_setup_main_screen_is_not_opened_when_not_asked_or_not_possible(repo, extractor):
    _fake_venv(repo)
    kw = dict(extractor_out=str(extractor), schedule=False, today=date(2026, 12, 10), fetch=_no_net, echo=False)
    popen = FakePopen()
    run_setup(repo, system="Windows", run=GuiRunner(), popen=popen, **kw)            # テスト・メイン画面から（既定）
    run_setup(repo, system="Windows", run=GuiRunner(), popen=popen, dry_run=True, open_gui=True, **kw)
    run_setup(repo, system="Windows", run=GuiRunner(), popen=popen, open_gui=True,
              environ={"NAKAYOSHI_NO_GUI": "1"}, **kw)
    assert popen.calls == []
    rc = run_setup(repo, system="Windows", run=GuiRunner(tk_ok=False), popen=popen, open_gui=True, environ={}, **kw)
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8").split("=====")[-1]
    assert rc == 0 and popen.calls == [] and "⚠ メイン画面を開けなかった" in log and "tcl/tk" in log
    # ショートカットを作れなくても ⚠ と原因・対処を出して続ける（main.bat で開ける）
    env, _ = _home(repo.parent)
    run_setup(repo, system="Windows", run=GuiRunner(ps_out=False), popen=popen, open_gui=True, environ=env, **kw)
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8").split("=====")[-1]
    assert "⚠ デスクトップのショートカットを作れなかった: PowerShell: " in log and "CreateShortcut で失敗" in log
    assert "cscript: NAKAYOSHI_ERR" not in log and "(main.bat" not in log and "（main.bat をダブルクリックしても開けます）" in log
    assert "cscript: 書き込みできません。 (70)" in log and "ランサムウェアの防止" in log        # 原因ごとの対処
    assert "→ 対処: " in log and "「送る」→「デスクトップ (ショートカットを作成)」" in log
    assert "作れなかった" in (repo / "logs" / "launcher.log").read_text(encoding="utf-8")
    assert len(popen.calls) == 1
    # config/setup.toml の [gui] で止められる
    cfg = repo / "config" / "setup.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("open_after_setup = true", "open_after_setup = false")
                   .replace("desktop_shortcut = true", "desktop_shortcut = false"), encoding="utf-8")
    run = GuiRunner()
    run_setup(repo, system="Windows", run=run, popen=popen, open_gui=True, environ={}, **kw)
    assert len(popen.calls) == 1 and not any(c[0] == "powershell" for c in run.calls)


def test_shortcut_falls_back_to_cscript_and_explains_causes(repo, tmp_path):
    from stoppred.tools.setup_env import (
        ensure_desktop_shortcut,
        make_desktop_shortcut,
        shortcut_fix,
    )
    _fake_venv(repo)
    env, desk = _home(tmp_path)
    # PowerShell が組織のポリシーで使えなくても cscript で作る
    st, msg, fix = ensure_desktop_shortcut(repo, GuiRunner(ps_out=False, cs_ok=True), environ=env)
    assert st == "ok" and msg == str(desk / "仲良し君.lnk") and (desk / "仲良し君.lnk").exists()
    # メイン画面のメニューからはいつも作り直す
    assert make_desktop_shortcut(repo, GuiRunner(), environ=env)[0] is True
    # フォルダを動かした（別の場所の仲良し君を指している）なら作り直す
    (desk / "仲良し君.lnk").write_bytes(_lnk_bytes("C:/old/nakayoshikun"))
    run = GuiRunner()
    assert ensure_desktop_shortcut(repo, run, environ=env)[0] == "ok" and run.calls
    # OneDrive のデスクトップが無い（同期していない）
    st, msg, fix = ensure_desktop_shortcut(repo, GuiRunner(), desktop=tmp_path / "無い", environ=env)
    assert st == "warn" and "デスクトップのフォルダが無い" in msg and "OneDrive" in fix
    # .venv が無い
    st, msg, fix = ensure_desktop_shortcut(tmp_path / "空", GuiRunner(), environ=env)
    assert st == "warn" and "setup.bat" in fix
    # 原因ごとの対処
    assert "ポリシー" in shortcut_fix("PowerShell: x / 言語モード=ConstrainedLanguage")
    assert "コントロールされたフォルダー アクセス" in shortcut_fix("アクセスが拒否されました。")
    assert "コントロールされたフォルダー アクセス" in shortcut_fix("Access is denied. (0x80070005)")
    assert "見つからない" in shortcut_fix("powershell が見つからない", 127)
    assert "遅すぎた" in shortcut_fix("x", 124)
    # 失敗の理由が例外でも setup は止まらない（make は bool を返すだけ）
    ok, why = make_desktop_shortcut(repo, GuiRunner(ps_out=False, ps_err="アクセスが拒否されました。"), environ=env)
    assert ok is False and "→ 対処: " in why and "ランサムウェアの防止" in why


def test_setup_main_screen_on_mac_and_linux(repo, extractor):
    _fake_venv(repo, windows=False)
    kw = dict(extractor_out=str(extractor), schedule=False, today=date(2026, 12, 10), fetch=_no_net, echo=False,
              open_gui=True)
    popen = FakePopen()
    run_setup(repo, system="Linux", run=GuiRunner(), popen=popen, environ={}, **kw)        # 画面なし（ssh など）
    assert popen.calls == []
    run_setup(repo, system="Darwin", run=GuiRunner(), popen=popen, environ={}, **kw)
    run_setup(repo, system="Linux", run=GuiRunner(), popen=popen, environ={"DISPLAY": ":0"}, **kw)
    assert [c[0] for c in popen.calls] == [[str(repo / ".venv" / "bin" / "python"), "-m", "stoppred", "gui"]] * 2
    assert all(c[1]["start_new_session"] for c in popen.calls)                 # 端末を閉じても残る
    log = (repo / "out" / "setup.log").read_text(encoding="utf-8")
    assert "main.command をダブルクリック" in log and "bash main.sh" in log and "ショートカット" not in log


def test_shortcut_command_quotes_paths():
    from stoppred.tools.setup_env import shortcut_command
    cmd = shortcut_command(Path("C:/Users/O'Neil/仲良し君"), Path("C:/Users/O'Neil/仲良し君/.venv/Scripts/pythonw.exe"))
    ps = _ps_script(cmd)
    assert cmd[:2] == ["powershell", "-NoProfile"] and "O''Neil" in ps and "IconLocation" not in ps
    assert "GetFolderPath('Desktop')" in ps and "'仲良し君.lnk'" in ps          # 場所が分からないときは PowerShell が聞く
    from stoppred.tools.setup_env import shortcut_vbs
    vbs = shortcut_vbs(Path('C:/a "b"'), Path("C:/a/p.exe"), None, Path("C:/デスクトップ/仲良し君.lnk"))
    wd = str(Path('C:/a "b"')).replace('"', '""')          # Windows では C:\\a "b"
    assert f'WorkingDirectory = "{wd}"' in vbs and "\r\n" in vbs


def test_setup_cli_opens_main_screen_unless_no_open(monkeypatch):
    import stoppred.tools.setup_env as se
    from stoppred.__main__ import main
    got = []
    monkeypatch.setattr(se, "run_setup", lambda root, **kw: got.append(kw["open_gui"]) or 0)
    assert main(["setup"]) == 0 and main(["setup", "--no-open"]) == 0
    assert got == [True, False]
