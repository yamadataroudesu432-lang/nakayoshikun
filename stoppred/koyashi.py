"""肥し（貯めて溜めて肥し。rxo-1-2-3/tamete）の窓口から、抽出ロイド君のファイルを元の形のまま受け取る。

collect（stoppred/collect.py）の「どこから読むか」だけを受け持つ。時間の範囲・ファイル選び・値幅表の固定は collect のまま。

設定（config/collect.toml の [koyashi]。画面・コマンドで変えると config/collect.local.toml）:
  mode = "files"    … 肥しを使わない（今までどおり、抽出ロイド君の output か T_N_E のファイル。既定）
  mode = "auto"     … 肥しから受け取る。使えない・足りないときは、その回は全部を今までどおりファイルから集める
  mode = "koyashi"  … 肥しだけ（使えなければ集めない。確かめる用）

窓口の住所と鍵は、肥しが起動のときに置くファイル（%LOCALAPPDATA%\\tamete\\mado.json）から読む。入力は要らない。
鍵はこのリポジトリ（公開）・設定・ログ・collect.json のどこにも書かない。つなぐ先は 127.0.0.1 だけ。

受け取ったファイルは data/koyashi_cache/<予想日>/ に、抽出ロイド君の output と同じ並びで置く。SHA-256 が同じものは受け取り直さない。
"""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

MODES = ("files", "auto", "koyashi")
MODE_TEXT = {"files": "ファイルだけ（肥しは使わない）", "auto": "自動（肥しから。使えないときはファイル）",
             "koyashi": "肥しだけ（確かめる用）"}
SCHEMA = "tamete-mado/1"
ENV_KEY_FILE = "TAMETE_MADO_FILE"
CACHE = Path("data") / "koyashi_cache"
KEEP_DAYS = 3                       # 受け取り場所に残す予想日の数（使うものは data/raw に写してある）
CHUNK = 500                         # 1回の ZIP に入れるファイルの数


class KoyashiError(Exception):
    """肥しから受け取れない（動いていない・鍵が違う・中身が合わない など）。"""


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    k = cfg.get("koyashi") if isinstance(cfg.get("koyashi"), dict) else {}
    mode = str(k.get("mode", "files")).strip().lower()

    def num(name: str, default: float) -> float:
        try:
            v = float(k.get(name, default))
        except (TypeError, ValueError):
            return default
        return v if v > 0 else default

    return {"mode": mode if mode in MODES else "files", "connect_sec": num("connect_sec", 5),
            "transfer_sec": num("transfer_sec", 300)}


def key_file() -> Path:
    env = os.environ.get(ENV_KEY_FILE)
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "share") / "tamete" / "mado.json"


def read_key() -> tuple[str, str]:
    """(窓口の住所, 鍵)。"""
    p = key_file()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        url, key = str(d["url"]).rstrip("/"), str(d["key"])
        u = urllib.parse.urlsplit(url)
        ok = u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost") and u.port and key and key.isascii()
    except FileNotFoundError:
        raise KoyashiError("肥しの窓口が用意されていない（肥しを v0.9.25 以降にして、一度起動する）") from None
    except (OSError, ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise KoyashiError(f"肥しの窓口の鍵のファイルを読めない: {p}（肥しを起動し直すと作り直す）")
    return url, key


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # 鍵をほかの場所へ送らない
        return None


class Client:
    def __init__(self, *, connect_sec: float = 5, transfer_sec: float = 300):
        self.url, self._key = read_key()
        self.connect_sec, self.transfer_sec = connect_sec, transfer_sec
        # 自分の PC の中なので、Windows や環境変数のプロキシ設定は使わない
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect()).open

    def _call(self, path: str, *, params: dict[str, str] | None = None, body: Any = None, timeout: float,
              out: Any = None) -> bytes:
        url = f"{self.url}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Authorization": f"Bearer {self._key}",
                                                              "Content-Type": "application/json"})
        try:
            with self._open(req, timeout=timeout) as r:
                if out is None:
                    return r.read()
                shutil.copyfileobj(r, out, 1 << 20)
                return b""
        except urllib.error.HTTPError as e:
            try:
                msg = str(json.loads(e.read(10_000).decode("utf-8"))["error"])
            except Exception:  # noqa: BLE001
                msg = ""
            if e.code == 404 and path == "status":
                msg = "窓口の無い古い版の肥し"
            raise KoyashiError(f"肥しが断った（{e.code}{' ' + msg if msg else ''}）") from None
        except (OSError, http.client.HTTPException) as e:
            why = getattr(e, "reason", None) or e
            slow = isinstance(why, TimeoutError)
            raise KoyashiError(f"肥しにつながらない（{'返事が無い' if slow else '動いていない・途中で切れた'}）") from None

    def _json(self, path: str, **kw) -> dict[str, Any]:
        try:
            d = json.loads(self._call(path, **kw).decode("utf-8"))
        except ValueError:
            raise KoyashiError("肥しの返事を読めない") from None
        if not isinstance(d, dict) or d.get("schema") != SCHEMA:
            raise KoyashiError("肥しの返事の形が違う（肥しと仲良し君の版を合わせる）")
        return d

    def status(self) -> dict[str, Any]:
        return self._json("status", timeout=self.connect_sec)

    def runs(self, start: datetime, end: datetime | None, purpose: str) -> list[dict[str, Any]]:
        p = {"from": start.isoformat(timespec="minutes"), "for": purpose}
        if end is not None:
            p["until"] = end.isoformat(timespec="minutes")
        got = self._json("runs", params=p, timeout=max(self.connect_sec, 60)).get("runs")
        if not isinstance(got, list):
            raise KoyashiError("肥しの返事の形が違う（runs が無い）")
        return [r for r in got if isinstance(r, dict)]

    def bundle(self, ids: list[str], out: Any) -> None:
        self._call("bundle", body={"files": ids}, timeout=self.transfer_sec, out=out)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _rel(path: str) -> Path:
    """取得記録の場所。受け取り場所の外に出る書き方は断る。"""
    w = PureWindowsPath(path)
    parts = PurePosixPath(path.replace("\\", "/")).parts
    if not parts or w.drive or w.root or any(x == ".." or ":" in x for x in parts):
        raise KoyashiError(f"受け取れない場所のファイル: {path}")
    return Path(*parts)


class FileSource:
    """今までどおり、抽出ロイド君の output（か T_N_E の抽出ロイド君out）をそのまま読む。"""
    name = "ファイル"

    def __init__(self, out_dir: Path):
        self.out_dir = out_dir

    def manifests(self) -> list[dict[str, Any]]:
        from stoppred.collect import read_manifests
        return read_manifests(self.out_dir)

    def prepare(self, entries: list[dict[str, Any]]) -> None:
        pass

    def path(self, entry: dict[str, Any]) -> Path:
        from stoppred.collect import _resolve
        return _resolve(self.out_dir, entry["path"])

    def where(self) -> str:
        return str(self.out_dir / "manifest")


class KoyashiSource:
    """肥しの窓口から受け取る。manifests は毎回聞く（待っている間に終わった取得が分かるように）。"""
    name = "肥し"

    def __init__(self, client: Client, cache_dir: Path, start: datetime, end: datetime | None, purpose: str):
        self.c, self.dir, self.start, self.end, self.purpose = client, cache_dir, start, end, purpose
        self.received = self.reused = 0

    def manifests(self) -> list[dict[str, Any]]:
        from stoppred.collect import MANIFEST_SCHEMA, _ts
        out = []
        for r in self.c.runs(self.start, self.end, self.purpose):
            if r.get("schema") != MANIFEST_SCHEMA:
                continue
            r["_file"] = str(r.get("name") or r.get("run"))
            r["_started"], r["_finished"] = _ts(r.get("started_at")), _ts(r.get("finished_at"))
            if r["_started"] is not None and r["_finished"] is not None:
                out.append(r)
        out.sort(key=lambda r: (r["_started"], r["_file"]))
        return out

    def path(self, entry: dict[str, Any]) -> Path:
        return self.dir / _rel(str(entry["path"]))

    def where(self) -> str:
        return "肥しの窓口"

    def prepare(self, entries: list[dict[str, Any]]) -> None:
        """要るファイルを受け取る。1つでも受け取れない・中身が合わないなら KoyashiError（半端に使わない）。"""
        need: dict[str, dict[str, Any]] = {}
        for e in entries:
            p, sha = self.path(e), str(e.get("sha256") or "")
            if sha and p.is_file() and p.stat().st_size == e.get("size") and _sha(p) == sha:
                self.reused += 1
                continue
            if not e.get("id"):
                raise KoyashiError(f"肥しの一覧に番号が無い: {e['path']}")
            need[str(e["id"])] = e
        for again in (False, True):                # 途中で欠けたら1回だけ受け取り直す
            bad = self._receive(need)
            if not bad:
                return
            if again:
                k = next(iter(bad))
                raise KoyashiError(f"肥しから受け取れないファイルがある（{len(bad)} 本。{Path(str(need[k]['path'])).name}: {bad[k]}）")
            need = {k: need[k] for k in bad}

    def _receive(self, need: dict[str, dict[str, Any]]) -> dict[str, str]:
        bad: dict[str, str] = {}
        ids = list(need)
        for i in range(0, len(ids), CHUNK):
            part = ids[i:i + CHUNK]
            with tempfile.TemporaryFile() as f:
                self.c.bundle(part, f)
                f.seek(0)
                try:
                    with zipfile.ZipFile(f) as z:
                        index = {str(x["id"]): x for x in json.load(io.TextIOWrapper(z.open("index.json"), "utf-8"))["files"]}
                        for k in part:
                            why = self._store(z, index.get(k), need[k])
                            if why:
                                bad[k] = why
                except (zipfile.BadZipFile, KeyError, ValueError, TypeError, EOFError):
                    bad.update({k: "まとめたファイルが壊れている" for k in part})
        return bad

    def _store(self, z: zipfile.ZipFile, x: dict[str, Any] | None, e: dict[str, Any]) -> str:
        if not x or "entry" not in x:
            return str((x or {}).get("error") or "返事に無い")
        data = z.read(x["entry"])
        got = hashlib.sha256(data).hexdigest()
        if got != x["sha256"] or (e.get("sha256") and got != e["sha256"]):
            return "SHA-256 が合わない"
        dst = self.path(e)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".tmp")
        tmp.write_bytes(data)
        os.utime(tmp, (float(x["mtime"]), float(x["mtime"])))    # 新しさの判断（discover）が元のファイルと同じになるように
        os.replace(tmp, dst)
        self.received += 1
        return ""


def open_source(cfg: dict[str, Any], root: Path, target: date, start: datetime, end: datetime | None,
                purpose: str) -> KoyashiSource:
    """窓口につながるか確かめてから返す。つながらなければ KoyashiError。"""
    st = settings(cfg)
    c = Client(connect_sec=st["connect_sec"], transfer_sec=st["transfer_sec"])
    if not c.status().get("extractor_found"):
        raise KoyashiError("肥しが抽出ロイド君のフォルダを見つけていない（肥しの .env の SOURCE_EXTRACTOR_PATH）")
    return KoyashiSource(c, Path(root) / CACHE / target.isoformat(), start, end, purpose)


def prune(root: Path, keep: int = KEEP_DAYS) -> None:
    """受け取り場所の古い予想日を消す（この道具が作った YYYY-MM-DD のフォルダだけ）。"""
    base = Path(root) / CACHE
    days = []
    for p in base.iterdir() if base.is_dir() else ():
        try:
            days.append((date.fromisoformat(p.name), p))
        except ValueError:
            continue
    for _, p in sorted(days, reverse=True)[keep:]:
        shutil.rmtree(p, ignore_errors=True)


def check() -> list[str]:
    """つながるかを調べて文で返す（python -m stoppred extractor koyashi-check・設定画面のボタン）。"""
    t0 = time.monotonic()
    try:
        s = Client().status()
    except KoyashiError as e:
        return [f"✗ {e}"]
    out = [f"✓ 肥し v{s.get('version')} の窓口につながった（{time.monotonic() - t0:.1f} 秒）"]
    out.append("✓ 肥しは抽出ロイド君のフォルダを見つけている" if s.get("extractor_found") else
               "✗ 肥しが抽出ロイド君のフォルダを見つけていない（肥しの .env の SOURCE_EXTRACTOR_PATH）")
    out.append(f"－ 肥しに中身が残っているファイル: {s.get('originals', 0)} 個")
    return out
