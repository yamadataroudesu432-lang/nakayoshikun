"""予想と結果をカレンダーの形で見る HTML（out/calendar/index.html）。ネットにつながなくても開ける。

  - 月のマス目。マスには その日の ◎☆〇× の数・利益%・画像の有無が出る
  - 日を押すと、その日の「予想の画像」と「結果の画像」を左右に並べ、下に予想の銘柄と結果を出す
  - 上に期間別の成績（直近1週間・1カ月・1年。stats.py と同じ数え方）
  - 予想パターンは上の選択で切り替え

材料: out/<日付>/<パターン>/predict.json・judge.json、data/history/<パターン>/records.csv、
画像は out/<日付>/ の下の PNG と config/gui.toml の image_dirs（ファイル名に日付が入った PNG）。
画像は名前で分ける（「的中」「結果」「judge」「result」→ 結果、「予想」「predict」→ 予想、それ以外 → その他）。

軽くするため、材料のファイルの印（場所・更新時刻・大きさ）が前に作ったときと同じなら何も書かない
（out/calendar/.sig）。メイン画面のメニュー「表示 → カレンダー」か `python -m stoppred calendar-html` で作る。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from stoppred.core import marks as MK
from stoppred.gui import state as S
from stoppred.gui import stats as T

DATE_IN_NAME = re.compile(r"(20\d\d)-?(\d\d)-?(\d\d)")
RESULT_WORDS = ("的中", "結果", "答え", "judge", "result")
PREDICT_WORDS = ("予想", "predict", "pred")
IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def page_path(root: Path) -> Path:
    return Path(root) / "out" / "calendar" / "index.html"


def image_kind(name: str) -> str:
    low = name.lower()
    if any(w in low for w in RESULT_WORDS):
        return "res"
    if any(w in low for w in PREDICT_WORDS):
        return "pred"
    return "other"


def _date_of(name: str) -> date | None:
    m = DATE_IN_NAME.search(name)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _stat(p: Path) -> tuple[int, int] | None:
    try:
        st = p.stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def collect_images(root: Path, days: set[date], image_dirs: list[str]) -> dict[date, list[Path]]:
    """日付 → 画像。out/<日付>/ は日ごとに、image_dirs は1回だけ見てファイル名の日付で振り分ける。"""
    root = Path(root)
    out: dict[date, list[Path]] = {}
    for d in days:
        od = root / "out" / d.isoformat()
        if od.is_dir():
            try:
                out.setdefault(d, []).extend(sorted(p for p in od.rglob("*") if p.suffix.lower() in IMG_EXT))
            except OSError:
                pass
    for s in image_dirs or []:
        p = Path(s).expanduser()
        p = p if p.is_absolute() else (root / p)
        if not p.is_dir():
            continue
        try:
            for c in sorted(p.rglob("*")):
                if c.suffix.lower() not in IMG_EXT:
                    continue
                d = _date_of(c.name)
                if d is not None:
                    out.setdefault(d, []).append(c)
        except OSError:
            continue
    for d, lst in out.items():
        seen: set[Path] = set()
        out[d] = [x for x in lst if not (x in seen or seen.add(x))]
    return out


def _out_days(root: Path) -> set[date]:
    return S._dated_dirs(Path(root) / "out")


def _picks(src: dict[str, Any]) -> list[list[Any]]:
    rows = []
    for key, dr in (("stop_high", "S高"), ("stop_low", "S安")):
        for r in src.get(key, []) or []:
            ret = r.get("return")
            rows.append([dr, r.get("rank"), str(r.get("code", "")), r.get("name", ""), r.get("confidence", ""),
                         r.get("custom_mark") or r.get("mark", ""),
                         None if ret is None else round(float(ret) * 100, 2)])
    return rows


def _read_json(p: Path) -> dict[str, Any] | None:
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def build(root: Path, *, today: date | None = None, force: bool = False) -> tuple[Path, bool]:
    """(HTML の場所, 書き直したか)。材料が前と同じなら書かない。"""
    root = Path(root)
    cfg = S.gui_config(root)
    strats = S.strategies(root)
    days = _out_days(root)
    imgs = collect_images(root, days, list(cfg.get("image_dirs") or []))
    today = today or S.jst_now().date()

    # 材料の印
    files: list[tuple[str, Any]] = [("root", str(root.resolve())), ("today", today.isoformat())]
    files += [(str(p), _stat(p)) for p in MK.config_paths(root)]
    symbols = MK.symbols(root)
    for st in strats:
        files.append((f"hist:{st.name}", _stat(T.history_csv(root, st.name))))
        for d in sorted(days):
            for name in ("predict.json", "judge.json"):
                p = root / "out" / d.isoformat() / st.name / name
                s = _stat(p)
                if s:
                    files.append((str(p), s))
    for d in sorted(imgs):
        for p in imgs[d]:
            files.append((str(p), _stat(p)))
    sig = hashlib.sha1(json.dumps(files, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
    page = page_path(root)
    sig_file = page.parent / ".sig"
    if not force and page.exists():
        try:
            if sig_file.read_text(encoding="utf-8").strip() == sig:
                return page, False
        except OSError:
            pass

    data: dict[str, Any] = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "today": today.isoformat(),
        "strategies": [{"name": s.name, "title": s.title} for s in strats],
        "symbols": symbols, "periods": {}, "days": {},
    }
    for st in strats:
        _, recs = T.records(root, st.name)
        data["periods"][st.name] = [p.as_dict() for p in T.period_stats(recs, today, symbols)]
        daily = T.by_day(recs, symbols)
        for d in sorted(days):
            od = root / "out" / d.isoformat() / st.name
            src = _read_json(od / "judge.json")
            judged = src is not None
            if src is None:
                src = _read_json(od / "predict.json")
            if src is None and d.isoformat() not in daily:
                continue
            day = data["days"].setdefault(d.isoformat(), {"img": {"pred": [], "res": [], "other": []}, "s": {}})
            ds = daily.get(d.isoformat())
            day["s"][st.name] = {
                "judged": judged,
                "picks": _picks(src or {}),
                "stat": ds.as_dict() if ds else None,
            }
    for d, lst in imgs.items():
        day = data["days"].setdefault(d.isoformat(), {"img": {"pred": [], "res": [], "other": []}, "s": {}})
        for p in lst:
            day["img"][image_kind(p.name)].append({"src": p.resolve().as_uri(), "name": p.name})

    page.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    tmp = page.with_suffix(".html.tmp")
    tmp.write_text(TEMPLATE.replace("/*DATA*/null", blob), encoding="utf-8")
    tmp.replace(page)
    sig_file.write_text(sig, encoding="utf-8")
    return page, True


TEMPLATE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>仲良し君 予想と結果のカレンダー</title>
<style>
  :root { --navy:#203864; --line:#d6d9e0; --dim:#6b6b6b; --up:#c00000; --down:#0b57d0; --bg:#f6f7f9; }
  * { box-sizing: border-box; }
  body { margin:0; font-family:"Yu Gothic UI","Meiryo UI","Meiryo","Hiragino Sans","Noto Sans JP",sans-serif;
         background:var(--bg); color:#1f1f1f; font-size:14px; }
  header { background:var(--navy); color:#fff; padding:10px 16px; display:flex; gap:14px; align-items:center; flex-wrap:wrap; }
  header h1 { font-size:18px; margin:0 12px 0 0; }
  header select, header button { font:inherit; padding:3px 8px; }
  header .gen { margin-left:auto; font-size:12px; opacity:.8; }
  main { padding:12px 16px 40px; max-width:1500px; margin:0 auto; }
  table.stats { border-collapse:collapse; background:#fff; margin-bottom:12px; }
  table.stats th, table.stats td { border:1px solid var(--line); padding:4px 10px; text-align:right; }
  table.stats th { background:#eef1f6; font-weight:600; text-align:center; }
  table.stats td.l { text-align:left; font-weight:600; }
  .pos { color:var(--up); } .neg { color:var(--down); }
  .bar { display:flex; align-items:center; gap:10px; margin:6px 0 8px; }
  .bar h2 { margin:0; font-size:18px; min-width:9em; text-align:center; }
  .cal { display:grid; grid-template-columns:repeat(7, 1fr); gap:4px; }
  .dow { text-align:center; font-weight:600; color:var(--dim); padding:2px 0; }
  .dow.sun { color:var(--up); } .dow.sat { color:var(--down); }
  .cell { background:#fff; border:1px solid var(--line); border-radius:6px; min-height:86px; padding:4px 6px;
          cursor:default; position:relative; }
  .cell.has { cursor:pointer; } .cell.has:hover { border-color:var(--navy); box-shadow:0 0 0 1px var(--navy) inset; }
  .cell.sel { border-color:var(--navy); box-shadow:0 0 0 2px var(--navy) inset; }
  .cell.blank { background:transparent; border:none; }
  .cell.today .num { background:var(--navy); color:#fff; border-radius:10px; padding:0 6px; }
  .num { font-weight:700; display:inline-block; }
  .cell .marks { font-size:12px; margin-top:4px; line-height:1.5; }
  .cell .pf { font-size:12px; font-weight:600; }
  .cell .ic { position:absolute; right:6px; top:4px; font-size:11px; color:var(--dim); }
  .m-◎ { color:#c00000; } .m-☆ { color:#c07000; } .m-〇 { color:#00873c; } .m-× { color:#7f7f7f; } .m-△ { color:#b06000; }
  #detail { margin-top:16px; background:#fff; border:1px solid var(--line); border-radius:8px; padding:12px 14px; }
  #detail h3 { margin:0 0 8px; font-size:17px; }
  .pair { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
  .pair h4 { margin:4px 0 6px; font-size:14px; color:var(--navy); }
  .pair img, .other img { max-width:100%; border:1px solid var(--line); border-radius:4px; display:block; margin-bottom:6px; cursor:zoom-in; }
  .none { color:var(--dim); font-size:13px; padding:12px; border:1px dashed var(--line); border-radius:4px; }
  table.picks { border-collapse:collapse; margin-top:12px; font-size:13px; }
  table.picks th, table.picks td { border:1px solid var(--line); padding:3px 8px; }
  table.picks th { background:#eef1f6; }
  td.c { text-align:center; } td.r { text-align:right; }
  .note { color:var(--dim); font-size:12px; margin-top:6px; }
  #zoom { position:fixed; inset:0; background:rgba(0,0,0,.8); display:none; align-items:center; justify-content:center; z-index:9; cursor:zoom-out; }
  #zoom img { max-width:96vw; max-height:96vh; background:#fff; }
  @media (max-width:800px) { .pair { grid-template-columns:1fr; } .cell { min-height:64px; } }
</style>
</head>
<body>
<header>
  <h1>予想と結果のカレンダー</h1>
  <label>予想パターン <select id="strat"></select></label>
  <span class="gen" id="gen"></span>
</header>
<main>
  <div id="stats"></div>
  <div class="bar">
    <button id="prev" title="前の月（←キー）">◀</button>
    <h2 id="month"></h2>
    <button id="next" title="次の月（→キー）">▶</button>
    <button id="latest">最新の月</button>
  </div>
  <div class="cal" id="cal"></div>
  <div id="detail" hidden></div>
  <p class="note">◎ 終値ストップ ／ ☆ ザラ場でタッチ ／ 〇 方向は当たり ／ × 外れ。ほかの記号はオリジナルの的中記号（式で決めたもの）。利益% は予想した方向に前日終値で建て、当日終値で決済したときの騰落率の平均（S安予想は下がれば +）。
  画像は押すと大きく出ます。</p>
</main>
<div id="zoom"><img alt=""></div>
<script>
const DATA = /*DATA*/null;
const $ = (id) => document.getElementById(id);
const MARKS = DATA.symbols || ["◎", "☆", "〇", "×"];
const pct = (v) => v == null ? "－" : Math.round(v * 100) + "%";
const pf = (v) => v == null ? "－" : (v >= 0 ? "+" : "") + v.toFixed(2) + "%";
const cls = (v) => v == null ? "" : (v > 0 ? "pos" : v < 0 ? "neg" : "");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;"}[c]));
let strat = DATA.strategies.length ? DATA.strategies[0].name : "";
let sel = null;
const days = Object.keys(DATA.days).sort();
let cur = (() => { const d = days.length ? days[days.length - 1] : DATA.today; return [+d.slice(0, 4), +d.slice(5, 7) - 1]; })();

function drawStats() {
  const ps = DATA.periods[strat] || [];
  let h = '<table class="stats"><tr><th>期間</th><th>件数</th><th>利益%</th>' +
    MARKS.map((m) => `<th class="m-${m}">${m}</th>`).join("") + '</tr>';
  for (const p of ps) {
    h += `<tr><td class="l">${p.label}</td><td>${p.n}</td><td class="${cls(p.profit_pct)}">${pf(p.profit_pct)}</td>` +
      MARKS.map((m) => `<td>${pct(p.rates[m])}</td>`).join("") + "</tr>";
  }
  $("stats").innerHTML = h + "</table>";
}

function dayInfo(key) {
  const d = DATA.days[key];
  if (!d) return null;
  const s = d.s[strat];
  const nimg = d.img.pred.length + d.img.res.length + d.img.other.length;
  if (!s && !nimg) return null;
  return { d, s, nimg };
}

function drawCal() {
  const [y, m] = cur;
  $("month").textContent = `${y}年${m + 1}月`;
  const first = new Date(y, m, 1).getDay();
  const last = new Date(y, m + 1, 0).getDate();
  let h = ["日", "月", "火", "水", "木", "金", "土"].map((w, i) =>
    `<div class="dow${i == 0 ? " sun" : i == 6 ? " sat" : ""}">${w}</div>`).join("");
  for (let i = 0; i < first; i++) h += '<div class="cell blank"></div>';
  for (let n = 1; n <= last; n++) {
    const key = `${y}-${String(m + 1).padStart(2, "0")}-${String(n).padStart(2, "0")}`;
    const info = dayInfo(key);
    let inner = `<span class="num">${n}</span>`;
    if (info) {
      if (info.nimg) inner += `<span class="ic">画像${info.nimg}</span>`;
      const st = info.s && info.s.stat;
      if (st) {
        inner += '<div class="marks">' + MARKS.map((mk) =>
          `<span class="m-${mk}">${mk}${Math.round((st.rates[mk] || 0) * st.n)}</span>`).join(" ") + "</div>";
        inner += `<div class="pf ${cls(st.profit_pct)}">${pf(st.profit_pct)}</div>`;
      } else if (info.s && info.s.picks.length) {
        inner += `<div class="marks">予想 ${info.s.picks.length}件${info.s.judged ? "" : "（結果待ち）"}</div>`;
      }
    }
    const c = ["cell", info ? "has" : "", key == DATA.today ? "today" : "", key == sel ? "sel" : ""].join(" ");
    h += `<div class="${c}" data-k="${key}">${inner}</div>`;
  }
  $("cal").innerHTML = h;
}

function imgs(list) {
  if (!list.length) return '<div class="none">この日の画像はありません</div>';
  return list.map((x) => `<img loading="lazy" src="${esc(x.src)}" alt="${esc(x.name)}" title="${esc(x.name)}">`).join("");
}

function drawDetail() {
  const box = $("detail");
  const info = sel && dayInfo(sel);
  if (!info) { box.hidden = true; return; }
  const wd = "日月火水木金土"[new Date(sel + "T00:00:00").getDay()];
  let h = `<h3>${sel}（${wd}）</h3>`;
  h += `<div class="pair"><div><h4>予想の画像</h4>${imgs(info.d.img.pred)}</div>` +
       `<div><h4>結果の画像</h4>${imgs(info.d.img.res)}</div></div>`;
  if (info.d.img.other.length) h += `<div class="other"><h4>そのほかの画像</h4>${imgs(info.d.img.other)}</div>`;
  const s = info.s;
  if (s && s.picks.length) {
    if (s.stat) h += `<p>結果: ` + MARKS.map((mk) => `<span class="m-${mk}">${mk}${Math.round((s.stat.rates[mk] || 0) * s.stat.n)}</span>`).join(" ") +
      `　利益% <b class="${cls(s.stat.profit_pct)}">${pf(s.stat.profit_pct)}</b></p>`;
    h += '<table class="picks"><tr><th>予想</th><th>順位</th><th>コード</th><th>銘柄名</th><th>確度</th><th>結果</th><th>騰落率</th></tr>';
    for (const r of s.picks) {
      h += `<tr><td class="c ${r[0] == "S高" ? "pos" : "neg"}">${esc(r[0])}</td><td class="r">${esc(r[1])}</td><td class="c">${esc(r[2])}</td>` +
        `<td>${esc(r[3])}</td><td class="c">${esc(r[4])}</td><td class="c m-${esc(r[5])}">${esc(r[5] || (s.judged ? "" : "待ち"))}</td>` +
        `<td class="r ${cls(r[6])}">${r[6] == null ? "" : pf(r[6])}</td></tr>`;
    }
    h += "</table>";
  }
  box.innerHTML = h;
  box.hidden = false;
}

function draw() { drawStats(); drawCal(); drawDetail(); }
function shift(n) { let [y, m] = cur; m += n; if (m < 0) { m = 11; y--; } if (m > 11) { m = 0; y++; } cur = [y, m]; drawCal(); }

$("gen").textContent = `作成 ${DATA.generated}`;
$("strat").innerHTML = DATA.strategies.map((s) => `<option value="${esc(s.name)}">${esc(s.title)}（${esc(s.name)}）</option>`).join("");
$("strat").onchange = (e) => { strat = e.target.value; draw(); };
$("prev").onclick = () => shift(-1);
$("next").onclick = () => shift(1);
$("latest").onclick = () => { const d = days.length ? days[days.length - 1] : DATA.today; cur = [+d.slice(0, 4), +d.slice(5, 7) - 1]; drawCal(); };
$("cal").onclick = (e) => { const c = e.target.closest(".cell.has"); if (!c) return; sel = c.dataset.k; drawCal(); drawDetail(); $("detail").scrollIntoView({behavior: "smooth", block: "start"}); };
$("detail").onclick = (e) => { if (e.target.tagName == "IMG") { $("zoom").querySelector("img").src = e.target.src; $("zoom").style.display = "flex"; } };
$("zoom").onclick = () => { $("zoom").style.display = "none"; };
document.addEventListener("keydown", (e) => { if (e.key == "ArrowLeft") shift(-1); if (e.key == "ArrowRight") shift(1); if (e.key == "Escape") $("zoom").style.display = "none"; });
if (days.length) sel = days[days.length - 1];
draw();
</script>
</body>
</html>
"""
