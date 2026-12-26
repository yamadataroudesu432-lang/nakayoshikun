"""肥しの窓口から受け取る collect（stoppred/koyashi.py）。

肥しの代わりに、同じ約束（tamete-mado/1）で答える小さなサーバーを立てる。肥しで受け取っても、ファイルから集めたときと
同じ名前・同じ中身・同じ予想になるか、使えないときに今までどおりへ戻るかを見る。
"""
from __future__ import annotations

import hashlib
import io
import json
import threading
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from stoppred import extractor as X
from stoppred import koyashi as K
from stoppred.collect import run_collect
from test_collect import D, T, world  # noqa: F401  world はテストの引数で使う

KEY = "k" * 40


class Mado(ThreadingHTTPServer):
    """窓口のまね。out を抽出ロイド君の output として配る。hooks で壊れ方を作る。"""

    def __init__(self, out):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.out, self.calls, self.bundled = out, [], []
        self.hide: set[str] = set()              # 一覧に出さない取得のモード
        self.break_bytes = 0                     # この回数だけ中身を1文字変えて返す
        self.error = 0                           # この番号で断る
        self.redirect = ""

    def runs(self, q):
        out = []
        for f in sorted((self.out / "manifest").glob("*.json")):
            r = json.loads(f.read_text(encoding="utf-8"))
            if r["mode"] in self.hide or r["finished_at"] < q["from"][0]:
                continue
            if "until" in q and r["finished_at"][:16] > q["until"][0]:
                continue
            files = [{**e, "id": f"{f.stem}:{i}"} for i, e in enumerate(r["files"])]
            out.append({**r, "run": f.stem, "name": f.name, "files": files})
        return out

    def bundle(self, ids):
        paths = {e["id"]: e["path"] for r in self.runs({"from": [""]}) for e in r["files"]}
        buf, index = io.BytesIO(), []
        with zipfile.ZipFile(buf, "w") as z:
            for i, k in enumerate(ids):
                p = self.out / paths[k]
                self.bundled.append(p.name)
                if not p.is_file():
                    index.append({"id": k, "error": "元のファイルが無い", "code": "missing"})
                    continue
                data = p.read_bytes()
                index.append({"id": k, "entry": f"f/{i:05d}", "path": paths[k], "size": len(data),
                              "sha256": hashlib.sha256(data).hexdigest(), "mtime": p.stat().st_mtime})
                z.writestr(f"f/{i:05d}", data + b"x" if self.break_bytes else data)
            z.writestr("index.json", json.dumps({"schema": K.SCHEMA, "files": index}))
        self.break_bytes = max(0, self.break_bytes - 1)
        return buf.getvalue()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _go(self, body=None):
        s, u = self.server, urlsplit(self.path)
        name = u.path.rsplit("/", 1)[1]
        s.calls.append(name)
        if s.redirect:
            self.send_response(302)
            self.send_header("Location", s.redirect)
            self.end_headers()
            return
        code = 401 if self.headers["Authorization"] != f"Bearer {KEY}" else s.error or 200
        if code != 200:
            data = json.dumps({"error": "だめ"}).encode()
        elif name == "status":
            data = json.dumps({"schema": K.SCHEMA, "version": "0.9.25", "extractor_found": True, "originals": 3}).encode()
        elif name == "runs":
            data = json.dumps({"schema": K.SCHEMA, "runs": s.runs(parse_qs(u.query))}).encode()
        else:
            data = s.bundle(json.loads(body)["files"])
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._go()

    def do_POST(self):
        self._go(self.rfile.read(int(self.headers["Content-Length"])))


@pytest.fixture
def mado(world, tmp_path, monkeypatch):  # noqa: F811
    s = Mado(world["out"])
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    p = tmp_path / "tamete" / "mado.json"
    p.parent.mkdir()
    p.write_text(json.dumps({"schema": K.SCHEMA, "url": f"http://127.0.0.1:{s.server_port}/api/mado/v1", "key": KEY}),
                 encoding="utf-8")
    monkeypatch.setenv(K.ENV_KEY_FILE, str(p))
    s.key_file = p
    X.save_settings(world["root"], extractor_out=world["out"], koyashi="auto")
    yield s
    s.shutdown()
    s.server_close()


def _collect(world, raw=None, **kw):  # noqa: F811
    kw.setdefault("now", datetime(2026, 12, 8, 6, 0))
    return run_collect(T, root=world["root"], raw_dir=raw, **kw)


def _content(raw):
    return {p.name: (p.read_bytes(), p.stat().st_mtime) for p in raw.iterdir() if p.name != "collect.json"}


def _record(raw):
    return json.loads((raw / "collect.json").read_text(encoding="utf-8"))


def test_same_files_as_before(world, mado, tmp_path):  # noqa: F811
    got = _collect(world)
    assert got.source == "肥し" and got.ready and got.exit_code == 0, got.lines()
    X.save_settings(world["root"], koyashi="files")
    old = _collect(world, tmp_path / "files")
    assert old.source == "ファイル"
    a, b = _content(got.raw_dir), _content(old.raw_dir)
    assert a.keys() == b.keys() and len(a) > 10
    for n in a:
        assert a[n][0] == b[n][0], n
        assert a[n][1] == pytest.approx(b[n][1], abs=0.01), n          # 新しさの判断に使う時刻も同じ
    x, y = _record(got.raw_dir), _record(old.raw_dir)
    assert (x["source"], y["source"]) == ("肥し", "ファイル")
    for k in ("names", "pins", "manifests", "missing_required", "state", "window"):
        assert x[k] == y[k], k
    assert KEY not in (got.raw_dir / "collect.json").read_text(encoding="utf-8")


def test_only_the_chosen_files_come_and_only_once(world, mado):  # noqa: F811
    for f in (world["out"] / "manifest").glob("*.json"):         # 本物の取得記録は、元のファイルに SHA-256 が付いている
        r = json.loads(f.read_text(encoding="utf-8"))
        for e in r["files"]:
            if e["kind"] == "raw":
                e["sha256"] = hashlib.sha256((world["out"] / e["path"]).read_bytes()).hexdigest()
        f.write_text(json.dumps(r), encoding="utf-8")
    first = _collect(world)
    assert not any("20261208_191500" in n for n in mado.bundled)         # 答え（T の大引け後）は受け取らない
    assert len(mado.bundled) == len(set(mado.bundled))
    n = len(mado.bundled)
    assert _collect(world).ready and first.ready
    again = mado.bundled[n:]
    assert again and all(x.startswith("抽出roid君1号_") for x in again)     # SHA-256 の無い書き出しだけ


def test_preview_downloads_nothing(world, mado):  # noqa: F811
    res = _collect(world, write=False)
    assert res.source == "肥し" and res.copied and "bundle" not in mado.calls
    assert not (world["root"] / K.CACHE).exists() and not res.raw_dir.exists()


def test_judge_gets_the_answer(world, mado):  # noqa: F811
    _collect(world)
    res = _collect(world, purpose="judge", now=datetime(2026, 12, 8, 20, 0))
    assert res.source == "肥し" and any("20261208_191500" in c["name"] for c in res.copied), res.lines()


@pytest.mark.parametrize("how", ["stopped", "wrong_key", "no_file", "db_down", "broken", "gone", "remote", "redirect"])
def test_auto_goes_back_to_files(world, mado, monkeypatch, how):  # noqa: F811
    if how == "stopped":
        mado.shutdown()
        mado.server_close()
    elif how == "no_file":
        mado.key_file.unlink()
    elif how in ("wrong_key", "remote"):
        d = json.loads(mado.key_file.read_text(encoding="utf-8"))
        d.update({"key": "other"} if how == "wrong_key" else {"url": "http://192.0.2.1:8000/api/mado/v1"})
        mado.key_file.write_text(json.dumps(d), encoding="utf-8")
    elif how == "db_down":
        mado.error = 503
    elif how == "broken":
        mado.break_bytes = 9
    elif how == "redirect":
        mado.redirect = "http://127.0.0.1:9/elsewhere"
    else:
        real = mado.bundle
        monkeypatch.setattr(mado, "bundle", lambda ids: real(ids).replace(b"entry", b"xntry"))
    res = _collect(world)
    assert res.source == "ファイル" and res.ready and not res.missing, res.lines()
    assert "ファイルから集めた" in res.warnings[0]
    assert KEY not in "\n".join(res.lines()) and "other" not in "\n".join(res.lines())


def test_broken_once_is_fetched_again(world, mado):  # noqa: F811
    mado.break_bytes = 1
    assert _collect(world).source == "肥し"


def test_short_in_koyashi_uses_files(world, mado):  # noqa: F811
    mado.hide = {"batch_stop_pre"}
    res = _collect(world)
    assert res.source == "ファイル" and res.ready
    assert "肥しでは足りなかった" in res.warnings[0]


def test_files_short_keeps_koyashi(world, mado, tmp_path):  # noqa: F811
    """ファイルの方がもっと足りないなら、肥しの分に戻す。"""
    empty = tmp_path / "empty" / "output"
    (empty / "manifest").mkdir(parents=True)
    X.save_settings(world["root"], extractor_out=empty)
    mado.hide = {"batch_stop_pre"}
    res = _collect(world)
    assert res.source == "肥し" and res.copied and res.missing, res.lines()


def test_koyashi_only_does_not_fall_back(world, mado, tmp_path):  # noqa: F811
    X.save_settings(world["root"], koyashi="koyashi")
    assert _collect(world).source == "肥し"
    mado.error = 503
    ran = []
    res = _collect(world, tmp_path / "none", auto_extract=True, extract_runner=lambda *a, **k: ran.append(a))
    assert res.failed and res.exit_code and not res.raw_dir.exists() and not ran
    res = _collect(world, tmp_path / "none", purpose="judge", now=datetime(2026, 12, 8, 20, 0), auto_extract=True,
                   extract_runner=lambda *a, **k: ran.append(a))
    assert res.failed and not ran


def test_files_mode_and_given_folder_never_ask(world, mado, monkeypatch):  # noqa: F811
    assert _collect(world, extractor_out=world["out"]).source == "ファイル"
    monkeypatch.setenv("STOPPRED_EXTRACTOR_OUT", str(world["out"]))
    assert _collect(world).source == "ファイル"
    monkeypatch.delenv("STOPPRED_EXTRACTOR_OUT")
    X.save_settings(world["root"], koyashi="files")
    assert _collect(world).source == "ファイル"
    assert mado.calls == []


@pytest.mark.parametrize("bad", ["../../evil.csv", "/etc/evil.csv", "C:\\evil.csv", "C:evil.csv", "raw\\..\\..\\evil.csv", ""])
def test_paths_stay_in_the_cache(bad):
    with pytest.raises(K.KoyashiError):
        K._rel(bad)


def test_old_cache_is_pruned(tmp_path):
    base = tmp_path / K.CACHE
    for n in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "memo"):
        (base / n).mkdir(parents=True)
    K.prune(tmp_path)
    assert sorted(p.name for p in base.iterdir()) == ["2026-12-02", "2026-12-03", "2026-12-04", "memo"]


def test_settings_and_cli(world, mado, capsys):  # noqa: F811
    from argparse import Namespace
    root = world["root"]
    for a, m in (("koyashi-off", "files"), ("koyashi-only", "koyashi"), ("koyashi-auto", "auto")):
        assert X.cli(Namespace(action=a), root) == 0
        X.save_settings(root, use_extractor=True)               # ほかの項目を保存しても残る
        assert X.load_settings(root).koyashi == m
    assert X.cli(Namespace(action="koyashi-check"), root) == 0
    mado.error = 503
    assert X.cli(Namespace(action="koyashi-check"), root) == 1
    assert KEY not in capsys.readouterr().out
    with pytest.raises(ValueError):
        X.save_settings(root, koyashi="x")
    assert K.settings({"koyashi": {"mode": "x", "connect_sec": -1}}) == {"mode": "files", "connect_sec": 5, "transfer_sec": 300}


def test_default_is_files(world):  # noqa: F811
    (world["root"] / "config" / "collect.local.toml").unlink(missing_ok=True)
    assert X.load_settings(world["root"]).koyashi == "files"
