"""コマンドの入口（B）。設計書 10章。

  python -m stoppred predict  --date 2026-12-08 [--raw DIR] [--n 10] [--dry-run] [--strict | --allow-missing]
  python -m stoppred readiness --date 2026-12-08 [--raw DIR] [--json]（入力の集まり具合と信用度の目安）
  python -m stoppred judge    --date 2026-12-08 [--raw DIR] [--dry-run]
  python -m stoppred backtest --from 2026-12-01 --to 2026-12-31
  python -m stoppred calibrate [--from D1] [--to D2]
  python -m stoppred check-layout --raw DIR [--date YYYY-MM-DD]
  python -m stoppred collect  --date 2026-12-08 [--for predict|judge] [--extractor-out DIR] [--wait-min N] [--auto-extract]
  python -m stoppred extractor show|find [--deep]|inspect|on|off|auto-on|auto-off|gap-on|gap-off|release-on|release-off|koyashi-auto|koyashi-only|koyashi-off|koyashi-check|set --path DIR
  python -m stoppred diagnose --raw DIR | --file PATH [--logical NAME] [--date YYYY-MM-DD]（悪いファイルの修復プロンプト）
  python -m stoppred calendar [--years 2026 2027] [--refresh] [--check] [--source auto|cao|rules]
  python -m stoppred setup    [--extractor-out DIR] [--no-schedule] [--test]（初回の準備を全部やる）
  python -m stoppred export   --date 2026-12-08 [--items prediction,features | --all] [--format xlsx,csv] [--list]
  python -m stoppred gui      [--date YYYY-MM-DD]（メイン画面。Windows は main.bat をダブルクリック）
  python -m stoppred watch    [--level 1|2|3] [--once]（data/raw を見張り、ファイルが入ったら分析→予想→erume。時刻トリガーも）
  python -m stoppred calendar-html [--force] [--open]（予想と結果をカレンダーで見る out/calendar/index.html）
  python -m stoppred predict  --date D --force（強制的に予想を出す）
  python -m stoppred stop     （分析の中断。メイン画面・自動読み込みで流している処理を止める）
  python -m stoppred cleanup  [--yes]（いらないデータの削除。--yes が無ければ一覧だけ）
  python -m stoppred urls     list|analyze|extract --date D [--for predict|judge]（取得できなかった URL の一括解析・一括抽出）
  python -m stoppred extractor run [--mode M] [--date D]（抽出ロイド君で抽出して集める）
  python -m stoppred factcheck --date D [--strategy S] [--no-cross]（結果配信のファクトチェック）
  python -m stoppred image    --date D [--strategy S] [--kind predict|judge] [--split both|separate|up|down]（提供スペースの画像）
  python -m stoppred scout    --date 2026-12-08 [--ai | --no-ai]（新しい銘柄を探す。AI の解説は設定で有効なときだけ）
  python -m stoppred ai       [--check] [--enable | --disable]（ローカルAI の接続確認・オン／オフ。既定はオフ）
  python -m stoppred links    [--json]（抽出ロイド君・erume と今つながっているか。in / out の向きつき）
  python -m stoppred trio     start|stop|status（抽出ロイド君・仲良し君・erume を一緒に起動・一緒に止める。[trio]）
  python -m stoppred erume    --kind morning|result --date D [--mode register|draft|check] [--timing 07:00] [--test]（erume に配信予約を頼む）
  python -m stoppred erume-settings show|set [--morning-time 07:00] [--result-tags "a,b"] …（erume の配信の時刻・タイトル・配信先のタグ）
  python -m stoppred ticket   （統合運転の札を見る。0 = 今までどおり動く、7 = 予約を見送る。毎日の BAT が使う）
  python -m stoppred handoff  （肥しの受け渡しファイルが使えるかを見る。何も書かない）
  python -m stoppred backup   [--daily | --list | --verify | --restore-to DIR] [--name NAME]（記録と設定の控え。1日1回・10世代）
  共通: --strategy stop_next_day（予想パターン）

終了コード: 0 正常 / 1 必須ファイル欠落・破損 / 2 日付照合失敗 / 3 休場日 / 4 候補不足（出力はされる）/
5 入力のレイアウト不一致 / 6 ファクトチェックの食い違い / 7 同じ予想日・同じパターンがほかで動いている（何も書かない）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from stoppred.core.datefmt import default_raw

from stoppred.contracts import EXIT_MISSING_INPUT, StopPredError


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--strategy", default="stop_next_day", help="予想パターン（strategies/<名前>.toml）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)
    p.add_argument("--out", default=None, help="出力先の親フォルダ（既定は out/）")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m stoppred",
                                 description="翌営業日のストップ高・ストップ安予想（AI不使用）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("predict", help="予想を作る（前営業日夜〜当日6:30）")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    p.add_argument("--n", type=int, default=None, help="各方向の銘柄数")
    p.add_argument("--dry-run", action="store_true", help="画面に出すだけでファイルを書かない")
    p.add_argument("--notify", choices=["on", "off"], default=None,
                   help="すぐ配信（[notify]）を on=設定の enabled に関係なく送る／off=送らない（既定は設定どおり）")
    p.add_argument("--force", action="store_true",
                   help="強制的に予想を出す（足りない入力は代用・集め終わっていなくても読む・信頼度の基準で止めない）")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--strict", action="store_true", help="警告も停止扱いにする")
    g.add_argument("--allow-missing", action="store_true",
                   help="必須データが足りなくても代用して予想する（信用度が下がる。中身は predict.json の data_quality）")
    _common(p)

    p = sub.add_parser("readiness", help="入力データの集まり具合と、今予想したときの信用度（目安）を出す")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    p.add_argument("--json", action="store_true", help="JSON で出す")
    p.add_argument("--start-ok", action="store_true",
                   help="予想を始めてよいかだけを終了コードで返す（0 始めてよい）。collect が集め終わっていれば、"
                        "必須が欠けていても 0（待っても増えないので、predict に理由を書かせる）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("daycheck", help="予想の前に、前日（前営業日）と当日の日付のファイルがあるか・足りないデータのファイル名を出す")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("judge", help="答え合わせ（当日15:30以降）")
    p.add_argument("--date", required=True)
    p.add_argument("--raw", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-missing", action="store_true",
                   help="予想が無ければ何もせず0で終わる（自動実行で hold_1week などに使う）")
    _common(p)

    p = sub.add_parser("backtest", help="期間を通して検証する")
    p.add_argument("--from", dest="start", required=True)
    p.add_argument("--to", dest="end", required=True)
    p.add_argument("--raw", default=None, help="日付フォルダの親（既定は data/raw/）")
    _common(p)

    p = sub.add_parser("calibrate", help="到達率表の更新案を出す（自動では書き換えない）")
    p.add_argument("--from", dest="start", default=None)
    p.add_argument("--to", dest="end", default=None)
    p.add_argument("--min-n", type=int, default=None, help="この件数未満の行は更新しない")
    p.add_argument("--records", default=None, help="履歴の代わりに過去の予想記録 CSV を使う")
    p.add_argument("--backtest-rows", default=None,
                   help="履歴の代わりに backtest の rows.csv を使う（--records と併用可）")
    _common(p)

    p = sub.add_parser("collect", help="抽出ロイド君の取得記録から data/raw/<日付>/ を作る")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--for", dest="purpose", choices=["predict", "judge"], default="predict",
                   help="predict=朝の予想用（既定）／judge=大引け後の答え合わせ用（当日の jpxquote・日報を足す）")
    p.add_argument("--extractor-out", default=None,
                   help="抽出ロイド君の output フォルダ（既定は config/collect.toml・環境変数 STOPPRED_EXTRACTOR_OUT）")
    p.add_argument("--raw", default=None, help="作るフォルダ（既定は data/raw/<date>/）")
    p.add_argument("--wait-min", type=float, default=0, help="必要な取得が終わるまで最大何分待つか")
    p.add_argument("--dry-run", action="store_true", help="何を集めるか出すだけでコピーしない")
    p.add_argument("--force", action="store_true", help="手で置いたフォルダ（collect.json が無く、必須がそろっている）でも作り直す")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--auto-extract", dest="auto_extract", action="store_true", default=None,
                   help="必須が足りなければ抽出ロイド君に足りない分を取らせてから集め直す（既定は設定の [auto_extract].enabled）")
    g.add_argument("--no-auto-extract", dest="auto_extract", action="store_false",
                   help="設定が有効でも、足りない分の自動抽出はしない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("extractor", help="抽出ロイド君を PC の中から探す・出力を調べる・使うかどうかを設定する")
    p.add_argument("action", choices=["show", "find", "inspect", "on", "off", "auto-on", "auto-off", "gap-on", "gap-off",
                                       "release-on", "release-off",
                                       "koyashi-auto", "koyashi-only", "koyashi-off", "koyashi-check", "set", "run"],
                   help="show=いまの設定／find=探す／inspect=出力を調べる／on・off=データを使う・使わない／"
                        "auto-on・auto-off=足りない分を自動で抽出させる・させない／"
                        "gap-on・gap-off=足りないデータだけを取らせる・させない／"
                        "release-on・release-off=☆の銘柄だけ1分足を取らせ、解除時刻を備考に入れる・入れない／"
                        "koyashi-auto・koyashi-only・koyashi-off=肥しの窓口から受け取る・肥しだけ・受け取らない／"
                        "koyashi-check=肥しの窓口につながるか調べる／set=output の場所を保存（--path）／"
                        "run=抽出ロイド君で抽出する（--mode。終わったら集める）")
    p.add_argument("--mode", default=None, help="run: 抽出ロイド君のモード（既定は config/control.toml の [extract].mode か時刻で決める）")
    p.add_argument("--date", default=None, help="run: 集める日（既定は予想する日。config/control.toml の [target]。15:30 より後は次の営業日）")
    p.add_argument("--no-collect", action="store_true", help="run: 抽出のあと集めない")
    p.add_argument("--path", default=None, help="output フォルダ（か抽出ロイド君のフォルダ）")
    p.add_argument("--deep", action="store_true", help="find: ドライブ全体（Windows）かホームの下を深く探す")
    p.add_argument("--time-limit", type=float, default=60, help="find --deep の打ち切り秒数")
    p.add_argument("--all", action="store_true", help="find --deep: 1つ見つけてもやめず、全部探す（重い）")
    p.add_argument("--save", action="store_true", help="find: 一番新しい候補を設定に保存する")
    p.add_argument("--days", type=int, default=3, help="inspect: 直近何日の取得記録で入力の揃い具合を見るか")
    p.add_argument("--json", action="store_true", help="inspect: JSON で出す")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("inputs", help="予想に使うファイル名とシート名を指定する（config/inputs.local.toml）。"
                                      "指定したファイルは抽出ロイド君から持ってくる")
    p.add_argument("action", nargs="?", default="show", choices=["show", "set", "clear", "files", "check", "fetch"],
                   help="show=いまの指定／set=指定する（--input・--file・--sheet・--only）／clear=指定をやめる（--input）／"
                        "files=抽出ロイド君にあるファイルの一覧（--find）／check=その日のフォルダでどれに当たるか（--date）／"
                        "fetch=抽出ロイド君から持ってくる（--date。--auto-extract なら、無ければ取らせる）")
    p.add_argument("--input", default=None, help="入力の名前（quote_today など。show で一覧）")
    p.add_argument("--file", action="append", help="使うファイル名。毎日変わる所は *（何度でも書ける）")
    p.add_argument("--sheet", default=None, help="使うシート名（YYYY-MM-DD・YYYYMMDD・MMDD は相場日に置き換わる）")
    p.add_argument("--only", action="store_true", help="set: このファイルが無いとき、いつものファイルで代わりをしない")
    p.add_argument("--find", default=None, help="files: 名前に入っている文字でしぼる")
    p.add_argument("--date", default=None, help="check・fetch: 予想する日 YYYY-MM-DD")
    p.add_argument("--auto-extract", action="store_true", help="fetch: 無ければ抽出ロイド君に取らせてから集め直す")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("links", help="抽出ロイド君（in）・erume（out）と今つながっているか（動いているか）を1回だけ調べる")
    p.add_argument("--json", action="store_true", help="JSON で出す")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("erume", help="erume に配信予約を頼む（erume の scripts/deliver.mjs を1回流す。"
                                     "配信登録は erume の操作画面で承認したときだけ）")
    p.add_argument("--kind", required=True, choices=["morning", "result"], help="morning=朝の配信（予想）／result=結果の配信")
    p.add_argument("--date", required=True, help="配信する画像の日（予想した日 YYYY-MM-DD）")
    p.add_argument("--mode", default="register", choices=["register", "draft", "check"],
                   help="register=配信予約（erume の画面で承認）／draft=下書きまで／check=確認一覧だけ")
    p.add_argument("--timing", default="", help="配信の時刻 HH:MM・now（すぐ）・same（前回と同じ）。空なら erume の設定どおり")
    p.add_argument("--test", action="store_true", help="erume の「テスト用のタグ」に送る（本番の友だちには送らない）")
    for name in ("caller", "delivery-mode", "deadline", "image-sha256"):      # 統合自動運転が erume にそのまま渡す
        p.add_argument(f"--{name}", default="", help=argparse.SUPPRESS)
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("erume-settings", help="erume の配信設定（配信の時刻・管理用タイトル・配信先のタグ）を見る・変える"
                                              "（erume の scripts/setup.py に頼む。書く前に erume が .bak を残す）")
    p.add_argument("action", nargs="?", choices=["show", "set"], default="show")
    p.add_argument("--json", action="store_true", help="show: JSON で出す")
    for kind, label in (("morning", "朝の配信"), ("result", "結果の配信")):
        p.add_argument(f"--{kind}-time", dest=f"{kind}_time", default=None,
                       help=f"set: {label}の時刻（HH:MM・now すぐ・same 前回と同じ）")
        p.add_argument(f"--{kind}-title", dest=f"{kind}_title", default=None,
                       help=f"set: {label}の管理用タイトル（{{md}}=12月10日・{{date}}=2026/12/10）")
    for kind, label in (("morning", "朝の配信"), ("result", "結果の配信"), ("test", "テスト用")):
        p.add_argument(f"--{kind}-tags", dest=f"{kind}_tags", default=None,
                       help=f"set: {label}の配信先のタグ（カンマ区切り。どれか1つでも付いている人に送る）")
    p.add_argument("--dry-run", action="store_true", help="set: 何が変わるかだけ出す（保存しない）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("autopilot", help="統合自動運転: 抽出ロイド君 → 肥し → 仲良し君 → erume を順番に流す（config/autopilot.toml）")
    p.add_argument("action", nargs="?", default="status",
                   choices=["status", "run", "serve", "pause", "stop", "resume", "retry", "resolve", "plan", "dashboard", "compare"],
                   help="status=様子／run=1回流す／serve=見張り続ける／plan=何をするか見るだけ／dashboard=読むだけの画面／"
                        "compare=肥しから受け取ったデータがファイルと同じか比べる／pause=一時停止／stop=緊急停止／resume=再開／"
                        "retry=止まった工程をやり直す／resolve=配信されたか不明のとき人が決める")
    p.add_argument("--slot", choices=["morning", "close"], default=None, help="morning=寄り前／close=大引け後")
    p.add_argument("--date", default=None, help="YYYY-MM-DD（既定は今日）")
    p.add_argument("--dry-run", action="store_true", help="run・serve: 配信だけせずに全工程を流す")
    p.add_argument("--step", default=None, choices=["check", "extract", "collect", "store_raw", "predict", "store_predict",
                                                    "prepare", "deliver", "store_delivery"],
                   help="retry: この工程から後ろを全部やり直す")
    p.add_argument("--result", choices=["sent", "unsent"], default=None, help="resolve: sent=配信されていた／unsent=されていない")
    p.add_argument("--mode", default="full", choices=["full", "semi", "dryrun", "extract", "predict", "judge", "prepare", "deliver",
                                                      "store", "reimport", "maintenance"],
                   help="run・plan: どの工程を流すか（full=全部／semi=配信は必ず人が承認／dryrun=配信しない／extract=取得だけ／"
                        "predict=予想だけ／judge=答え合わせだけ／prepare=配信準備だけ／deliver=配信だけ／store・reimport=肥しに入れるだけ／"
                        "maintenance=点検だけ）")
    p.add_argument("--port", type=int, default=5170, help="dashboard: 番号（既定 5170）")
    p.add_argument("--json", action="store_true", help="status: JSON で出す")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("trio", help="抽出ロイド君・仲良し君・erume を一緒に起動する（動いているものは起動しない）・"
                                    "一緒に起動したものを止める・状態を出す（設定は control.toml の [trio]）")
    p.add_argument("action", nargs="?", choices=["start", "stop", "status"], default="status")
    p.add_argument("--from", dest="origin", default="cli", help="起動のきっかけになったアプリ（extractor / erume / nakayoshi）")
    p.add_argument("--no-wait", dest="no_wait", action="store_true", help="start: 応答を待たない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("appmonitor", help="3アプリ（抽出ロイド君・仲良し君・erume）の見守りモニターを開く（ロボットのアニメで進み具合・"
                                          "残り時間・エラー・今の設定を見る）。--once/--json は1回だけ読んで文字で出す")
    p.add_argument("--demo", action="store_true", help="模擬データ（デモ）で動かす。ほかのアプリが無くても全部の状態が順に出る")
    p.add_argument("--once", action="store_true", help="画面を開かず、1回だけ様子を読んで出す")
    p.add_argument("--json", action="store_true", help="画面を開かず、1回だけ様子を読んで JSON で出す")
    p.add_argument("--demo-t", dest="demo_t", type=float, default=30, help=argparse.SUPPRESS)
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("tne", help="T_N_E（3つのツールの受け渡しフォルダ）: status（show）=場所と使っているか／"
                                   "setup（set）=フォルダを作る（足りない分だけ）／root=場所を変える（空で既定のデスクトップ/T_N_E）")
    p.add_argument("action", choices=["status", "show", "setup", "set", "root"], nargs="?", default="status")
    p.add_argument("path", nargs="?", default=None, help="root: 新しい場所（\"\" で既定に戻す）／setup: この回だけ作る場所")
    p.add_argument("--path", dest="path_opt", default=None, help="setup: T_N_E の場所（この回だけ。保存は「設定 → 保存先（T_N_E）」）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("calendar", help="東証の休場日カレンダー（config/holidays.csv）を Python で作って入れる")
    p.add_argument("--years", type=int, nargs="*", default=None, help="対象の年（既定は今年と来年）")
    p.add_argument("--refresh", action="store_true", help="入っている年も作り直す（既定はまだ無い年だけ足す）")
    p.add_argument("--check", action="store_true", help="書き込まず、計算・内閣府の一覧と食い違いが無いか確かめる")
    p.add_argument("--source", choices=["auto", "cao", "rules"], default="auto",
                   help="auto=内閣府の祝日一覧→取れなければ祝日法で計算（既定）／cao=内閣府だけ／rules=計算だけ（ネット不要）")
    p.add_argument("--quiet", action="store_true", help="何も変えなかったときは何も出さない（毎日の自動実行用）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("setup", help="初回の準備を全部やる（フォルダ・休場日・抽出ロイド君の場所・毎日の自動実行の登録・動作確認・メイン画面）")
    p.add_argument("--extractor-out", default=None,
                   help="抽出ロイド君のフォルダか、その output フォルダ（既定は自動で探す）")
    p.add_argument("--no-schedule", action="store_true", help="毎日の自動実行を登録しない")
    p.add_argument("--unschedule", action="store_true", help="登録した毎日の自動実行を消して終わる")
    p.add_argument("--test", action="store_true", help="最後に python -m pytest も流す（数分かかる）")
    p.add_argument("--dry-run", action="store_true", help="何をするか出すだけで何も変えない")
    p.add_argument("--no-open", action="store_true", help="終わったあとメイン画面を開かない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("gui", help="メイン画面を開く（ボタンで予想・答え合わせなどを流し、状態と結果を目で見る）")
    p.add_argument("--date", default=None, help="開いたときの日付（既定は今日。休場日なら次の営業日）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("calendar-html", help="予想と結果の画像をカレンダーで見る HTML（out/calendar/index.html）を作る")
    p.add_argument("--force", action="store_true", help="材料が前と同じでも作り直す")
    p.add_argument("--open", action="store_true", help="作ったあとブラウザで開く")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("doctor", help="運用チェック（抽出ロイド君の取得時刻・自動実行・予想と答え合わせの結果・erume への受け渡しを確かめる）")
    p.add_argument("--date", default=None, help="この日まで（既定は今日）")
    p.add_argument("--days", type=int, default=5, help="さかのぼる営業日数（既定 5）")
    p.add_argument("--json", action="store_true", help="機械向けに JSON で出す")
    p.add_argument("--no-schedule", action="store_true", help="自動実行の登録状況（schtasks / crontab）を調べない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("watch", help="自動読み込み: data/raw にファイルが入ったら分析→予想→erume（config/watch.toml の level まで）")
    p.add_argument("--level", type=int, choices=[1, 2, 3], default=None,
                   help="1=分析だけ／2=予想銘柄を出すまで／3=erume に伝えるまで（既定は config/watch.toml）")
    p.add_argument("--once", action="store_true", help="1回だけ見て終わる（書き終わっているフォルダだけ進める）")
    p.add_argument("--interval", type=float, default=None, help="何秒ごとに見るか")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)
    p = sub.add_parser("export", help="予想で使ったデータを Excel / CSV でダウンロードする（項目別・一括）")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--items", default=None, help="項目をカンマ区切りで（--list で一覧）。省略すると config/export.toml の items")
    g.add_argument("--all", action="store_true", help="一括（全部の項目）")
    p.add_argument("--format", default=None, help="xlsx / csv / xlsx,csv（省略すると config/export.toml の formats）")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    p.add_argument("--dest", default=None, help="書き出し先のフォルダ（既定は out/<date>/<パターン>/export/）")
    p.add_argument("--list", action="store_true", help="選べる項目と、いま作れるかを出すだけ")
    _common(p)

    p = sub.add_parser("stop", help="分析の中断（自動読み込み watch が流している分析・予想を止める）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("cleanup", help="いらないデータの削除（古い入力・一時ファイル・大きいログ。config/control.toml の [cleanup]）")
    p.add_argument("--yes", action="store_true", help="本当に消す（無ければ消すものの一覧を出すだけ）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("urls", help="取得できなかった URL の一括解析・一括抽出")
    p.add_argument("action", choices=["list", "analyze", "extract"],
                   help="list=一覧だけ／analyze=それぞれの URL に今つながるか・取れない理由を調べる／extract=抽出ロイド君で取り直して集める")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--for", dest="purpose", choices=["predict", "judge"], default="predict")
    p.add_argument("--raw", default=None)
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("factcheck", help="結果配信のファクトチェック（judge.json の記号・騰落率・集計・4本値を確かめる）")
    p.add_argument("--date", required=True, help="予想した日（out/<日付>/）")
    p.add_argument("--no-cross", action="store_true", help="入力の4本値とは照らさない（軽い）")
    p.add_argument("--raw", default=None)
    _common(p)

    p = sub.add_parser("image", help="提供スペースの画像を PNG に書き出す（上昇・下落をまとめて／別々に／片方だけ）")
    p.add_argument("--date", required=True, help="予想した日（out/<日付>/）")
    p.add_argument("--kind", choices=["auto", "predict", "judge"], default="auto",
                   help="predict=予想／judge=答え合わせ（的中記録）／auto=答え合わせがあればそれ（既定）")
    p.add_argument("--split", choices=["both", "separate", "up", "down"], default=None,
                   help="both=1枚／separate=上昇と下落を別々の2枚／up=上昇だけ／down=下落だけ（既定は config/control.toml の [image] split）")
    _common(p)

    p = sub.add_parser("fonts", help="提供スペース画像のフォント（Libre Baskerville・Noto Sans JP）を assets/fonts/ に取ってくる")
    p.add_argument("--check", action="store_true", help="取らずに、どのフォントで描くかだけ見る")
    p.add_argument("--root", default=None)

    p = sub.add_parser("scout", help="新しい銘柄を探す（今日の予想に入っていない銘柄から兆しのあるものを並べる。"
                                     "ローカルAI を有効にしていれば解説を付ける）")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--ai", dest="use_ai", action="store_const", const=True, default=None,
                   help="設定に関わらず AI の解説を付ける")
    g.add_argument("--no-ai", dest="use_ai", action="store_const", const=False, help="AI の解説を付けない")
    p.add_argument("--dry-run", action="store_true", help="画面に出すだけでファイルを書かない")
    p.add_argument("--out", default=None, help="出力先の親フォルダ（既定は out/）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("ai", help="ローカルAI（任意・既定はオフ）の設定を見る・接続を確かめる・オン／オフする")
    p.add_argument("--check", action="store_true", help="AI サーバーにつながるか、入っているモデルを確かめる")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--enable", action="store_true", help="ローカルAI を使う（config/ai.local.toml に保存）")
    g.add_argument("--disable", action="store_true", help="ローカルAI を使わない（config/ai.local.toml に保存）")
    p.add_argument("--provider", choices=["ollama", "openai"], default=None,
                   help="接続先の種類（ollama / openai = LM Studio など OpenAI 互換）")
    p.add_argument("--endpoint", default=None, help="接続先の URL（空なら種類ごとの既定）")
    p.add_argument("--model", default=None, help="使うモデル名（空なら最初のモデル）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("store", help="読み込んだデータの SQLite（data/store/nakayoshi.sqlite）: import=今あるデータを入れる"
                                     "／stats=中身／restore=日付フォルダに戻す")
    p.add_argument("action", choices=["import", "stats", "restore"])
    p.add_argument("--from", dest="start", default=None, help="import の始めの日")
    p.add_argument("--to", dest="end", default=None, help="import の終わりの日")
    p.add_argument("--date", default=None, help="restore する日")
    p.add_argument("--dest", default=None, help="restore 先（既定は data/raw/<日付>/）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("types", help="予想タイプ（短期1〜16・長期L1〜L11）: list=一覧と足りないデータ／run=全部流して残す"
                                     "／judge=答え合わせ／stats=タイプ別の的中率／data=データが増えればできる分析")
    p.add_argument("action", choices=["list", "run", "judge", "stats", "data"])
    p.add_argument("--date", default=None, help="予想する日 YYYY-MM-DD（run で使う。既定は予想する日。15:30 より後は翌営業日）")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    p.add_argument("--only", nargs="*", default=None, help="このタイプだけ流す（例: 4 5 L2）")
    p.add_argument("--force", action="store_true", help="長期タイプも流し直す・JSON も読み直す（ふだんは1日1回）")
    p.add_argument("--no-low-priority", dest="low_priority", action="store_false",
                   help="優先度を下げない（既定は下げて、ほかのアプリや予想の邪魔をしない）")
    p.add_argument("--out", default=None, help="出力先の親フォルダ（既定は out/）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("ticket", help="統合運転の札（T_N_E/連携/運転の札.json）を見る。0 = 今までどおり動く、7 = 予約を見送る")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("handoff", help="貯めて溜めて肥しの受け渡しファイル（過去の日足）が使えるかを見る。何も書かない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("backup", help="記録と設定の控え（config/*.local.toml・data/history・data/store）。何も付けなければ今すぐ取る")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--daily", action="store_true", help="今日の控えがまだ無いときだけ取る（毎日の BAT が使う）")
    g.add_argument("--list", action="store_true", help="控えの一覧")
    g.add_argument("--verify", action="store_true", help="一時フォルダへ戻して、件数と中身が合うかを確かめる")
    g.add_argument("--restore-to", default=None, metavar="DIR", help="空のフォルダへ戻す（今のデータには触らない）")
    p.add_argument("--name", default=None, help="控えの名前（既定はいちばん新しいもの）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("codes", help="エラーコードの一覧（終了コード・E01〜E21・入力の診断・起動の BAT）。言葉かコードで絞り込める")
    p.add_argument("query", nargs="?", default="", help="コード（1・E02・D-encoding）か言葉（休場日 など）")

    p = sub.add_parser("check-layout", help="抽出roid君の新しい出力を本番の前に検査する")
    p.add_argument("--raw", required=True)
    p.add_argument("--date", default=None, help="予想する日（既定はフォルダ名）")
    _common(p)

    p = sub.add_parser("diagnose", help="入力ファイルの中身を調べ、悪いファイルは別の AI に貼れば直せる修復プロンプトを"
                                        " out/errors/<日付>/ に書く")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--raw", default=None, help="調べるフォルダ（中のファイルを全部）")
    g.add_argument("--file", default=None, help="調べるファイル1本")
    p.add_argument("--logical", default=None, help="--file の種類（論理名。既定はファイル名から当てる）")
    p.add_argument("--date", default=None, help="予想する日（既定はフォルダ名）")
    p.add_argument("--only", nargs="*", default=None, help="この論理名のファイルだけ調べる（--raw のとき）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)
    p.add_argument("--out", default=None, help="書き出し先（既定は out/errors/<日付>/）")
    return ap


def _root(args) -> Path:
    from stoppred.api import ROOT
    return Path(args.root) if args.root else ROOT


def _print_payload(d: dict | None) -> None:
    if d is not None:
        print(json.dumps(d, ensure_ascii=False, indent=2))


def _daycheck_lines(root: Path, date_s: str, raw: str | None) -> tuple[bool, list[str]]:
    from stoppred.core.calendar import to_date
    from stoppred.core.dayfolders import check_days
    dc = check_days(root, to_date(date_s), raw_dir=raw)
    return dc.ok, dc.lines()


def cmd_daycheck(args) -> int:
    """終了コード: 0 前日・当日のファイルも必須の入力もそろっている / 1 足りないものがある。"""
    ok, lines = _daycheck_lines(_root(args), args.date, args.raw)
    for line in lines:
        print(line)
    return 0 if ok else 1


def cmd_predict(args) -> int:
    from stoppred.api import run_predict
    # 予想の前に、前日（前営業日）と当日の日付のファイルがそろっているかを出す（止めはしない。
    # 設定 config/collect.toml [folders].daycheck。標準出力は --dry-run の JSON に使うので標準エラーへ）
    try:
        from stoppred.collect import load_collect_config
        from stoppred.core.dayfolders import folders_config
        if folders_config(load_collect_config(_root(args)))["daycheck"]:
            for line in _daycheck_lines(_root(args), args.date, args.raw)[1]:
                print(line, file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"⚠ 前日・当日のファイルの確認ができなかった: {e}", file=sys.stderr)
    res = run_predict(args.date, args.strategy, args.raw, root=_root(args), out_root=args.out,
                      n=args.n, strict=args.strict, write=not args.dry_run, allow_missing=args.allow_missing,
                      notify=None if args.notify is None else args.notify == "on", force=args.force)
    if args.dry_run:
        _print_payload(res.payload)
    _report(res)
    return res.exit_code


def cmd_readiness(args) -> int:
    """終了コード: 0 そのまま予想できる / 4 代用すれば予想できる / 1 予想できない。"""
    from stoppred.core.calendar import Calendar, to_date
    from stoppred.core.readiness import assess
    root = _root(args)
    t = to_date(args.date)
    raw = Path(args.raw) if args.raw else default_raw(root, t)
    if args.start_ok:
        from stoppred.core.ready import DONE, collect_state, is_ready
        if collect_state(raw) == DONE:
            return 0
        if not is_ready(raw, sources_path=root / "config" / "sources.toml"):
            return 1
    cal = Calendar.load(root / "config" / "holidays.csv")
    r = assess(raw, t, root, cal=cal)

    def fill(text) -> str:                       # source_info.toml の <相場日> を実際の日付に
        text = str(text or "")
        return text.replace("<相場日>", r.trade_date.isoformat()) if r.trade_date else text
    if args.json:
        print(json.dumps({"target_date": t.isoformat(), "raw": str(raw), "level": r.level,
                          "level_text": r.level_text, "coverage": r.coverage, "confidence": r.confidence,
                          "can_predict": r.can_predict, "can_substitute": r.can_substitute, "note": r.note,
                          "inputs": [{"logical": x.logical, "label": x.label, "required": x.required,
                                      "status": x.status, "files": x.files, "note": x.note,
                                      "site": x.info.get("site", ""), "url": fill(x.info.get("url")),
                                      "file": fill(x.info.get("file"))} for x in r.rows]},
                         ensure_ascii=False, indent=2))
    else:
        print(f"{t} の入力（{raw}）: {r.summary()}" + (f"　※ {r.note}" if r.note else ""))
        for x in r.rows:
            print(f"  {x.mark} {x.label}（{'必須' if x.required else '推奨'}）: {x.status_text}"
                  + (f" — {x.note}" if x.note else ""))
            if x.status != "ok":
                print(f"      取得元: {x.info.get('site', '')}  {fill(x.info.get('url'))}")
                print(f"      ファイル名: {fill(x.info.get('file'))}")
    return 0 if r.can_predict else (4 if r.can_substitute else 1)


def cmd_judge(args) -> int:
    from stoppred.evaluate.judge import run_judge
    res = run_judge(args.date, args.strategy, args.raw, root=_root(args), out_root=args.out,
                    write=not args.dry_run, skip_missing=args.skip_missing)
    if args.dry_run:
        _print_payload(res.payload)
    _report(res)
    return res.exit_code


def _report(res) -> None:
    ctx = res.context
    if ctx.error:
        print(f"✗ 停止（終了コード {res.exit_code}）: {ctx.error.get('message')}", file=sys.stderr)
    for w in ctx.warnings:
        print(f"⚠ {w}", file=sys.stderr)
    for p in ctx.written:
        print(f"書き出し: {p}", file=sys.stderr)


def cmd_backtest(args) -> int:
    from stoppred.core.calendar import to_date
    from stoppred.evaluate.backtest import run_backtest
    from stoppred.strategies.registry import load_strategy
    root = _root(args)
    if to_date(args.start) > to_date(args.end):
        print(f"✗ --from（{args.start}）が --to（{args.end}）より後になっている", file=sys.stderr)
        return 1
    st = load_strategy(args.strategy, root)
    res = run_backtest(args.start, args.end, st, root=root, raw_root=args.raw)
    out = Path(args.out or root / "out") / "backtest"
    for p in res.write(out, f"{args.strategy}_{args.start}_{args.end}"):
        print(f"書き出し: {p}", file=sys.stderr)
    print(res.by_conditions.to_string(index=False))
    print(res.by_r_band.to_string(index=False))
    return 0


def cmd_calibrate(args) -> int:
    from stoppred.evaluate.calibrate import run_calibrate
    root = _root(args)
    res = run_calibrate(args.strategy, root=root, start=args.start, end=args.end,
                        min_n=args.min_n, out_root=args.out, records=args.records,
                        backtest_rows=args.backtest_rows)
    for line in res.lines:
        print(line)
    for p in res.written:
        print(f"書き出し: {p}", file=sys.stderr)
    return 0


def cmd_check_layout(args) -> int:
    from stoppred.core.check_layout import check_layout
    date = args.date or Path(args.raw).resolve().name
    ok, lines = check_layout(args.raw, date, root=_root(args))
    for line in lines:
        print(line)
    # ✗・⚠ が出た論理名のファイルだけ詳しく調べて、修復プロンプトを書く（core/diagnose.py）
    import re
    bad = list(dict.fromkeys(m.group(1) for line in lines
                             if (m := re.match(r"^[✗⚠] ([a-z_0-9]+):", line)) and "ファイルなし" not in line))
    if bad:
        _write_diagnosis(args.raw, date, _root(args), logicals=bad)
    return 0 if ok else 5


def _write_diagnosis(raw, date, root: Path, *, logicals=None, file=None, logical=None, out=None) -> int:
    from stoppred.core.diagnose import diagnose_file, diagnose_folder, write_reports
    if file:
        diags = [diagnose_file(file, logical=logical, root=root, target_date=date)]
        raw = Path(file).parent
    else:
        diags = diagnose_folder(raw, date, root=root, logicals=logicals)
    for d in diags:
        print(d.summary())
    day = date or Path(raw).resolve().name
    paths = write_reports(diags, Path(out) if out else root / "out" / "errors" / day, root=root, raw_dir=Path(raw))
    for p in paths:
        print(f"書き出し: {p}", file=sys.stderr)
    if paths:
        print(f"→ 悪いファイルの修復プロンプトを {paths[-1].parent} に書いた（一覧.md から開く）")
    return 0 if all(d.ok for d in diags) else 5


def cmd_diagnose(args) -> int:
    return _write_diagnosis(args.raw, args.date, _root(args), logicals=args.only, file=args.file,
                            logical=args.logical, out=args.out)


def cmd_collect(args) -> int:
    from stoppred.collect import run_collect
    res = run_collect(args.date, purpose=args.purpose, root=_root(args),
                      extractor_out=args.extractor_out, raw_dir=args.raw,
                      wait_min=args.wait_min, write=not args.dry_run, force=args.force,
                      auto_extract=args.auto_extract)
    for line in res.lines():
        print(line)
    return res.exit_code


def cmd_calendar(args) -> int:
    from stoppred.core.jp_calendar import HolidaysWriteError, check_calendar, ensure_calendar
    path = _root(args) / "config" / "holidays.csv"
    if args.check:
        ok, lines = check_calendar(path, args.years, source=args.source)
        for line in lines:
            print(line)
        return 0 if ok else 1
    try:
        res = ensure_calendar(path, args.years, source=args.source, refresh=args.refresh)
    except HolidaysWriteError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    if not (args.quiet and not res.rewritten and not res.notes):
        for line in res.lines():
            print(line)
        if res.rewritten:
            print(f"書き出し: {path}（UTF-8 BOM付き）", file=sys.stderr)
    return 0


def cmd_setup(args) -> int:
    from stoppred.tools.setup_env import run_setup
    return run_setup(_root(args), extractor_out=args.extractor_out, schedule=not args.no_schedule,
                     unschedule=args.unschedule, run_tests=args.test, dry_run=args.dry_run,
                     open_gui=not args.no_open)


def cmd_doctor(args) -> int:
    import json

    from stoppred.tools.doctor import run_doctor
    rep = run_doctor(_root(args), end=args.date, days=args.days,
                     schedule_run=False if args.no_schedule else None)
    if args.json:
        print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=1, default=str))
    else:
        print(rep.text())
    return rep.exit_code


def cmd_extractor(args) -> int:
    if args.action == "run":
        return _extract_run(args)
    from stoppred.extractor import cli
    return cli(args, _root(args))


def cmd_inputs(args) -> int:
    from stoppred.core.inputspec import run_command
    return run_command(args, _root(args))


def cmd_links(args) -> int:
    from stoppred.links import cli
    return cli(args, _root(args))


def cmd_erume(args) -> int:
    from stoppred.erume_deliver import cli
    return cli(args, _root(args))


def cmd_erume_settings(args) -> int:
    from stoppred.erume_deliver import settings_cli
    return settings_cli(args, _root(args))


def cmd_autopilot(args) -> int:
    from stoppred.autopilot import cli
    return cli(args, _root(args))


def cmd_trio(args) -> int:
    from stoppred.trio import cli
    return cli(args, _root(args))


def cmd_appmonitor(args) -> int:
    from stoppred.appwatch import cli
    return cli(args, _root(args))


def cmd_tne(args) -> int:
    from stoppred import tne as T
    root = _root(args)
    if args.action == "root":
        from stoppred.control import save_control
        save_control(root, {"tne": {"root": (args.path or "").strip()}})
        print("T_N_E の場所を保存した（config/control.local.toml）")
    if args.action in ("setup", "set"):
        res = T.setup(root, tne=args.path_opt or args.path)
        print("\n".join(T.setup_lines(res)))
        return 1 if res["errors"] else 0
    print("\n".join(T.describe(root)))
    return 0


def cmd_store(args) -> int:
    from stoppred.core import store
    from stoppred.core.calendar import to_date
    root = _root(args)
    if args.action == "import":
        n = store.import_all(root, start=to_date(args.start) if args.start else None,
                             end=to_date(args.end) if args.end else None)
        print(f"{n} 日分を入れた")
        for line in store.stats(root):
            print(line)
        return 0
    if args.action == "stats":
        for line in store.stats(root):
            print(line)
        return 0
    if not args.date:
        print("✗ restore には --date が要る", file=sys.stderr)
        return 1
    t = to_date(args.date)
    dest = Path(args.dest) if args.dest else root / "data" / "raw" / t.isoformat()
    got = store.restore_files(root, t, dest)
    print(f"{len(got)} 本を {dest} に戻した" if got else f"{t} の分はデータベースに無い")
    return 0 if got else 1


def _target_day(root: Path):
    """--date を省いたときの予想する日（config/control.toml の [target]。既定は 15:30 より後なら翌営業日）。"""
    from datetime import datetime

    from stoppred.control import JST, load_control, predict_target
    from stoppred.core.calendar import Calendar
    try:
        cal = Calendar.load(root / "config" / "holidays.csv")
    except Exception:  # noqa: BLE001  カレンダーが無ければ土日だけ見る
        cal = None

    def is_bday(d) -> bool:
        try:
            return bool(cal.is_business_day(d)) if cal is not None else d.weekday() < 5
        except Exception:  # noqa: BLE001  カレンダーに無い年は土日だけ見る
            return d.weekday() < 5
    return predict_target(datetime.now(JST), is_bday, load_control(root))


def cmd_types(args) -> int:
    """終了コード: 0 正常（データ不足で飛ばしたタイプがあっても）/ 1 入力が読めない。"""
    from stoppred import ptypes as P
    root = _root(args)
    if args.action in ("list", "data"):
        cat = P.load_catalog(root)
        probe = P.DataProbe(root, target=args.date)
        on = P.enabled_map(root, cat)
        items = cat["genres"] if args.action == "data" else cat["types"]
        for x in items:
            state, missing = P.readiness(probe, x)
            mark = {"ok": "✓ 使える", "partial": "△ 使える（足りないものあり）", "missing": "✗ データ不足"}[state]
            sw = "" if args.action == "data" else ("オン " if on.get(x.id, True) else "オフ ")
            print(f"{x.id:>3} {sw}{x.title}［{mark}］" + (f" 足りない: {'・'.join(missing)}" if missing else ""))
        return 0
    if args.low_priority and args.action in ("run", "judge"):
        from stoppred.scout import lower_priority
        lower_priority()
    from stoppred.ptypes import runner as R
    if args.action == "run" and args.only:
        unknown = [x for x in args.only if x not in {t.id for t in P.load_catalog(root)["types"]}]
        if unknown:
            print(f"✗ 知らない予想タイプ: {'・'.join(unknown)}（python -m stoppred types list で一覧）", file=sys.stderr)
            return 1
    if args.action == "stats":
        df = R.stats(root)
        if df.empty or not int(df["picks"].fillna(0).sum()):
            print("まだ予想タイプの記録がありません（python -m stoppred types run --date <日付>）")
            return 0
        for r in df.itertuples():
            if not r.picks:
                continue
            rate = "—" if pd_isna(r.hit_rate) else f"{r.hit_rate:.0%}"
            print(f"{r.type_id:>3} {r.title}（{r.direction_text}）: 予想 {r.picks} 件・答え合わせ {r.judged} 件・"
                  f"結果待ち {r.pending} 件・的中 {r.hits}（{rate}）・{r.verdict}")
        for w in R.write_stats(root, args.out):
            print(f"書き出し: {w}", file=sys.stderr)
        return 0
    if args.action == "judge":
        res = R.judge_types(root)
        print(f"答え合わせ: {res.settled} 件")
        for w in res.written:
            print(f"書き出し: {w}", file=sys.stderr)
        return 0
    res = R.run_types(args.date or _target_day(root).isoformat(), root=root, raw_dir=args.raw, only=args.only,
                      force=args.force, out_root=args.out)
    for line in res.lines():
        print(line)
    for w in res.written:
        print(f"書き出し: {w}", file=sys.stderr)
    return 0


def pd_isna(v) -> bool:
    try:
        return v is None or v != v
    except Exception:  # noqa: BLE001
        return False


def cmd_ticket(args) -> int:
    """終了コード: 0 今までどおり動く / 7 予約を見送る（統合運転の実行中・札が読めない）。"""
    from stoppred.contracts import EXIT_BUSY
    from stoppred.core.runticket import check
    state, why = check(_root(args))
    if state:
        print(f"・予約を見送る: {why}")
        return EXIT_BUSY
    print("・運転の札は無い（今までどおり動く）")
    return 0


def cmd_handoff(args) -> int:
    """終了コード: 0 使える / 1 使えない（無い・壊れた・知らない形式）。"""
    from stoppred.control import load_control
    from stoppred.handoff import HandoffError, find, read_info
    from stoppred.tne import _flag
    root = _root(args)
    ctl = load_control(root)
    on = _flag((ctl.get("link") or {}).get("handoff", False))
    print(f"・足りない過去の日足を肥しから補う: {'オン' if on else 'オフ（config/control.local.toml の [link] handoff = true でオン）'}")
    p = find(root, ctl)
    if p is None:
        print("✗ 受け渡しファイルが無い", file=sys.stderr)
        return 1
    try:
        i = read_info(p)
    except HandoffError as e:
        print(f"✗ {p}: {e}", file=sys.stderr)
        return 1
    print(f"✓ {p}: 形式 {i.version}・日足は {i.last_date or '？'} まで・書き出し {i.exported_at or '？'}")
    return 0


def cmd_backup(args) -> int:
    """終了コード: 0 取れた・合っていた（取らなくてよいときも） / 1 失敗。"""
    from stoppred import backup as B
    root = _root(args)
    try:
        gens = B.generations(B.folder(root))
        if args.list:
            for p in gens:
                m = B.read_manifest(p) or {"files": []}
                print(f"  {p.name}  {len(m['files'])} 本  {sum(e['size'] for e in m['files']) / 1e6:,.1f} MB")
            print(f"控え {len(gens)} 世代: {B.folder(root)}")
            return 0
        if args.verify or args.restore_to:
            src = next((p for p in reversed(gens) if args.name in (None, p.name)), None)
            if src is None:
                raise B.BackupError("控えが無い" if not gens else f"その名前の控えは無い: {args.name}")
            lines = B.restore_to(src, Path(args.restore_to)) if args.restore_to else B.verify(src)
        else:
            lines = B.run_backup(root, daily=args.daily).lines
    except B.BackupError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


def cmd_codes(args) -> int:
    from stoppred import errorcodes as E
    c = E.lookup(args.query) if args.query else None
    hits = [c] if c else E.search(args.query)
    if not hits:
        print(f"「{args.query}」に当てはまるコードは無い")
        return 1
    for i, c in enumerate(hits):
        if i:
            print()
        print(E.describe(c))
    return 0


def cmd_watch(args) -> int:
    from stoppred.watch import run_watch
    return run_watch(_root(args), level=args.level, once=args.once, interval=args.interval)


def cmd_calendar_html(args) -> int:
    from stoppred.gui import calendar_page as C
    page, wrote = C.build(_root(args), force=args.force)
    print(("作りました: " if wrote else "材料が前と同じなので作り直していません: ") + str(page))
    if args.open:
        import webbrowser
        webbrowser.open(page.resolve().as_uri())
    return 0


def _extract_run(args) -> int:
    """抽出ロイド君の抽出ボタン: モードを1つ流し、終わったら集める（collect）。"""
    from stoppred import extract_plan as P
    from stoppred import extractor as X
    from stoppred.collect import extractor_out_dir, load_collect_config, run_collect
    from stoppred.control import load_control
    from stoppred.core.calendar import Calendar, to_date
    root = _root(args)
    cfg = load_collect_config(root)
    ctl = load_control(root)["extract"]
    now = _now()
    evening = (now.hour, now.minute) >= (15, 30)
    ae = cfg.get("auto_extract") or {}
    mode = args.mode or str(ctl.get("mode") or "") or \
        str(ae.get("judge_mode" if evening else "predict_mode", "batch_stop" if evening else "batch_stop_pre"))
    out_dir = extractor_out_dir(cfg, root)
    collect = not args.no_collect and ctl.get("collect_after", True)
    if collect:
        # 集める日は抽出の前に決めて知らせる（10分以上かかるので、日の選びまちがいに先に気づけるように）
        t = to_date(args.date) if args.date else _target_day(root)
        plan = P.plan_days(t, mode, now, Calendar.load(root / "config" / "holidays.csv"), cfg)
        for line in plan.notes:
            print(line, flush=True)
    runs = X.run_extraction(out_dir, [mode], cfg=cfg, root=root, progress=print)
    if not runs or runs[0].exit_code != 0:
        if runs and runs[0].exit_code is None and not Path(runs[0].cwd).is_dir():
            print(runs[0].line(), file=sys.stderr)          # フォルダが無いときは progress に出ない
        return 1
    if not collect:
        return 0
    worst = 0
    for day, purpose in plan.targets:
        res = run_collect(day, purpose=purpose, root=root, auto_extract=False)
        if purpose == "predict":
            code, lines = P.judge_result(res, day, mode, _now(), cfg, root)
        else:
            code, lines = res.exit_code, [f"⚠ {w}" for w in res.warnings]
        print(f"集めた: {day}{'（答え合わせ用）' if purpose == 'judge' else ''}（終了コード {code}）")
        for line in lines:
            print(line)
        # 1（足りない）は 4（一部だけ）より重い
        worst = 1 if 1 in (worst, code) else max(worst, code)
    return worst


def _now():
    from datetime import datetime
    return datetime.now()


def cmd_stop(args) -> int:
    from stoppred.control import request_stop
    p = request_stop(_root(args), by="cli")
    print(f"分析の中断を頼みました（{p}）。自動読み込みが1秒以内に止めます。")
    return 0


def cmd_cleanup(args) -> int:
    from stoppred.cleanup import plan_cleanup, run_cleanup
    root = _root(args)
    plan = plan_cleanup(root)
    for line in plan.lines(root):
        print(line)
    if not args.yes or not plan.items:
        if plan.items:
            print("消すときは --yes を付けてもう一度（メイン画面では確かめてから消します）")
        return 0
    failed, lines = run_cleanup(root, plan)
    for line in lines:
        print(line)
    return 1 if failed else 0


def cmd_urls(args) -> int:
    from stoppred import urls as U
    from stoppred.control import load_control
    from stoppred.core.calendar import to_date
    root = _root(args)
    t = to_date(args.date)
    items = U.list_failed(root, t, purpose=args.purpose, raw=args.raw)
    if args.action == "list":
        print(f"{t} 取得できなかったもの {len(items)} 件" + ("" if items else "（ありません）"))
        for f in items:
            print("  - " + f.line())
        return 0
    if args.action == "analyze":
        c = load_control(root)["urls"]
        print(f"{t} 取得できなかったもの {len(items)} 件を調べます …")
        U.analyze(items, timeout=float(c.get("timeout_sec", 8)), workers=int(c.get("workers", 4)))
        for f in items:
            print("  - " + f.line())
        for p in U.write_report(root, t, items, args.purpose):
            print(f"書き出し: {p}", file=sys.stderr)
        return 0
    code, lines = U.extract(root, t, items, purpose=args.purpose, progress=print)
    for line in lines:
        print(line)
    return code


def cmd_image(args) -> int:
    from stoppred.imaging import write_images
    root = _root(args)
    out_dir = Path(args.out or root / "out") / args.date / args.strategy
    kind = args.kind
    if kind == "auto":
        kind = "judge" if (out_dir / "judge.json").exists() else "predict"
    paths, why = write_images(root, out_dir, kind=kind, split=args.split)
    if why:
        print(f"✗ 画像を書けなかった: {why}", file=sys.stderr)
        return 1
    for p in paths:
        print(f"書き出し: {p}")
    return 0


def cmd_fonts(args) -> int:
    from stoppred import fonts
    from stoppred.control import load_control
    root = _root(args)
    if not args.check:
        for role, res in fonts.download(root).items():
            print(f"{fonts.FILES[role]}: {res}")
    bad = 0
    for role, (path, ok) in fonts.status(root, load_control(root)["image"]).items():
        print(f"{role}: {'✓' if ok else '⚠ 代わり'} {path or '（見つからない）'}")
        bad += not ok
    return 1 if bad else 0


def cmd_factcheck(args) -> int:
    from stoppred.control import load_control
    from stoppred.factcheck import run_factcheck
    root = _root(args)
    cross = not args.no_cross and bool(load_control(root)["factcheck"].get("cross_check", True))
    code, _res, lines = run_factcheck(root, args.date, args.strategy, cross=cross, raw=args.raw)
    for line in lines:
        print(line)
    return code


def cmd_scout(args) -> int:
    """終了コード: 0 正常（候補が0件でも）/ 1 入力が読めない（他の終了コードは predict と同じ）。"""
    from stoppred.ai import load_ai_config
    from stoppred.scout import lower_priority, run_scout
    root = _root(args)
    if load_ai_config(root)["scout"].get("low_priority", True):
        lower_priority()
    res = run_scout(args.date, root=root, raw_dir=args.raw, out_root=args.out, use_ai=args.use_ai,
                    write=not args.dry_run)
    for line in res.lines():
        print(line)
    for p in res.written:
        print(f"書き出し: {p}", file=sys.stderr)
    return 0


def cmd_ai(args) -> int:
    from stoppred.ai import AIError, LocalAI, load_ai_config, save_ai_local
    from stoppred.ai.config import PROVIDERS, endpoint_of
    root = _root(args)
    change: dict = {}
    if args.enable or args.disable:
        change["enabled"] = bool(args.enable)
    for k in ("provider", "endpoint", "model"):
        if getattr(args, k) is not None:
            change[k] = getattr(args, k)
    if change:
        print(f"保存: {save_ai_local(root, change)}")
    a = load_ai_config(root)["ai"]
    print(f"ローカルAI: {'オン' if a['enabled'] else 'オフ（使わない）'}　接続先: {PROVIDERS[a['provider']]} "
          f"{endpoint_of(a)}　モデル: {a.get('model') or '（最初のモデル）'}")
    if not args.check:
        return 0
    try:
        for line in LocalAI(a).check():
            print(line)
    except AIError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    return 0


def cmd_gui(args) -> int:
    from stoppred.gui import main as gui_main
    return gui_main(_root(args), args.date)


def cmd_export(args) -> int:
    from stoppred import export as ex
    root = _root(args)
    if args.list:
        for it, ok, why in ex.available(args.date, strategy=args.strategy, root=root, out_root=args.out,
                                        raw_dir=args.raw):
            print(f"{'✓' if ok else '-'} {it.key:<20} {it.label}" + (f"（{why}）" if why else "") + f"  … {it.desc}")
        return 0
    cfg = ex.load_settings(root)
    items = None if args.all else ([s.strip() for s in args.items.split(",") if s.strip()] if args.items
                                   else cfg["items"] or None)
    fmts = [s.strip().lower().replace("excel", "xlsx") for s in (args.format or ",".join(cfg["formats"])).split(",")]
    dest = args.dest or cfg.get("dest") or None
    what = "一括（全部）" if items is None else "項目別: " + "・".join(ex.BY_KEY[k].label for k in items if k in ex.BY_KEY)
    print(f"予想データのダウンロード {args.date} {args.strategy}　{what}　形式: {'・'.join(fmts)}")
    res = ex.export(args.date, items, fmts, strategy=args.strategy, root=root, out_root=args.out,
                    raw_dir=args.raw, dest=dest)
    for p in res.written:
        print(f"→ {p}")
    if not res.done:
        print("✗ 書き出せる項目がありませんでした", file=sys.stderr)
        return EXIT_MISSING_INPUT
    return 0


COMMANDS = {"predict": cmd_predict, "readiness": cmd_readiness, "daycheck": cmd_daycheck, "judge": cmd_judge, "backtest": cmd_backtest,
            "calibrate": cmd_calibrate, "check-layout": cmd_check_layout, "collect": cmd_collect,
            "calendar": cmd_calendar, "setup": cmd_setup, "gui": cmd_gui, "doctor": cmd_doctor,
            "extractor": cmd_extractor, "watch": cmd_watch, "store": cmd_store, "codes": cmd_codes, "ticket": cmd_ticket, "handoff": cmd_handoff, "backup": cmd_backup, "diagnose": cmd_diagnose, "export": cmd_export,
            "calendar-html": cmd_calendar_html, "stop": cmd_stop,
            "cleanup": cmd_cleanup, "urls": cmd_urls, "factcheck": cmd_factcheck,
            "image": cmd_image, "fonts": cmd_fonts, "scout": cmd_scout, "ai": cmd_ai,
            "types": cmd_types, "inputs": cmd_inputs, "links": cmd_links, "tne": cmd_tne,
            "appmonitor": cmd_appmonitor, "trio": cmd_trio, "autopilot": cmd_autopilot, "erume": cmd_erume,
            "erume-settings": cmd_erume_settings}


def _utf8_stdio() -> None:
    """画面でなくファイルに出すとき（タスク スケジューラの >> out\\daily.log など）も UTF-8 で書く。
    Windows はそのままだと Shift_JIS（cp932）になり、✓・⚠ が書けずに落ちたり、ログが文字化けしたりする。"""
    for s in (sys.stdout, sys.stderr):
        enc = (getattr(s, "encoding", "") or "").lower().replace("-", "").replace("_", "")
        if enc != "utf8" and hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass


_DATE_ARGS = (("date", "--date"), ("start", "--from"), ("end", "--to"))


def _fix_dates(args) -> str:
    """日付の引数を YYYY-MM-DD にそろえる（20261208 も受ける）。読めなければ直し方の文を返す。"""
    from stoppred.core.calendar import to_date
    for name, opt in _DATE_ARGS:
        v = getattr(args, name, None)
        if v is None:
            continue
        try:
            setattr(args, name, to_date(str(v).strip()).isoformat())
        except ValueError:
            return f"日付（{opt}）が読めない: 「{v}」。2026-12-08 の形で、実在する日を書く"
    return ""


def _broken_toml(root: Path) -> list[str]:
    """読めない設定ファイルの名前と場所（TOML の例外にはファイル名が入らないので、失敗したときだけ探す）。"""
    import tomllib
    out = []
    for p in [*sorted((root / "config").glob("*.toml")), *sorted((root / "strategies").glob("*.toml"))]:
        try:
            with open(p, "rb") as f:
                tomllib.load(f)
        except (OSError, ValueError) as e:
            out.append(f"{p}（{e}）")
    return out


def _explain(e: Exception, root: Path) -> str:
    """想定外のエラーのうち、直し方が決まっているものの対処（無ければ空）。"""
    import errno
    import sqlite3
    import tomllib
    if isinstance(e, tomllib.TOMLDecodeError):
        bad = _broken_toml(root)
        return ("設定ファイルの書き方がまちがっている: " + "・".join(bad)
                + "。直すか、*.local.toml なら別の名前にして外すと既定の設定で動く") if bad else ""
    if isinstance(e, PermissionError):
        return "そのファイル・フォルダを開く（書く）権限が無い。Excel などで開いたままなら閉じて、もう一度流す"
    if isinstance(e, OSError) and e.errno == errno.ENOSPC:
        return "ディスクの空きが無い。空きを作ってから、もう一度流す（合図の _DONE は置いていない）"
    if isinstance(e, sqlite3.DatabaseError):
        if "locked" in str(e):
            return "ほかの処理がデータベースを使っている。少し待ってからもう一度流す"
        if "not a database" in str(e) or "malformed" in str(e):
            return ("データベース（data/store/nakayoshi.sqlite）が壊れている。ファイルを別の名前にすると、次の予想のときに作り直す"
                    "（今ある data/raw の分は python -m stoppred store import で入れ直せる）")
    return ""


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = parser().parse_args(argv)
    bad = _fix_dates(args)
    if bad:
        print(f"✗ {bad}", file=sys.stderr)
        return EXIT_MISSING_INPUT
    try:
        return COMMANDS[args.cmd](args)
    except StopPredError as e:
        print(f"✗ 停止（終了コード {e.exit_code}）: {e}", file=sys.stderr)
        return e.exit_code
    except Exception as e:  # noqa: BLE001  想定外も「必須ファイル欠落・破損」と同じく止める
        print(f"✗ 想定外のエラー: {type(e).__name__}: {e}", file=sys.stderr)
        try:
            todo = _explain(e, _root(args)) if hasattr(args, "root") else ""
        except Exception:  # noqa: BLE001  対処の文を作れなくても、もとのエラーは出ている
            todo = ""
        if todo:
            print(f"  対処: {todo}", file=sys.stderr)
        return EXIT_MISSING_INPUT


if __name__ == "__main__":
    sys.exit(main())
