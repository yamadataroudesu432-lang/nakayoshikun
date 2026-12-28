# セキュリティ情報（SECURITY）

基準: main `91c86e6`（PR #66 まで）。コードと設定を読んで確かめたこと。専門の脆弱性診断はしていない。

## 1. 秘密情報

| もの | どこに置く決まりか | リポジトリに入るか |
|---|---|---|
| Discord・Slack・Webhook の URL（トークンを含む） | 環境変数（`[[notify.targets]]` の `url_env` に名前を書く。例 `NAKAYOSHI_DISCORD_WEBHOOK`）か `config/outputs.local.toml` | 入らない（.gitignore） |
| erume の場所など PC ごとの設定 | `config/*.local.toml` | 入らない |
| 肥しの窓口の鍵 | 肥しが自動で置く `%LOCALAPPDATA%\tamete\mado.json`。仲良し君は読むだけで、写し・設定・ログ・collect.json に書かない | 入らない（リポジトリの外） |
| API キー・パスワード | 使う機能が無い（クラウドの AI・有料 API を使わない） | — |

- 今回、Git に入っている全ファイルを `git grep` で Discord・Slack の Webhook URL、Slack・OpenAI 形式のトークン、`password = "…"` の形を探し、見つからなかった。`config/outputs.local.toml.example` は環境変数の名前（`NAKAYOSHI_DISCORD_WEBHOOK`）と見本のパス（`C:/Users/User/Desktop/erume`）だけ。専用の秘密スキャンの道具は使っていない。
- ログ（logs/launcher.log など）には設定の中身を書かない作り（launcher.py の説明）。`logs/実行中ログ.log` は、`api_key`・`token`・`password`・`secret` に続く値を伏せてから書く（gui/livelog.py の `_SECRET`）。2026-12-23 からは Discord・Slack の Webhook の URL と `Bearer …` も伏せる（`mask_secrets`）。通知の失敗の記録（notify.json・run.log）も、URL の書き方が誤っていても伏せる。
- 資料（この docs/）には PC ごとの設定の中身を載せない。

- 自動の控え（`backups/`、2026-12-27）には config/*.local.toml（配信先の URL など）が入る。Git には入らない（.gitignore）。`[backup] folder` を共有フォルダにしない。

## 2. 通信

| 通信 | 向き | いつ | 守り |
|---|---|---|---|
| 内閣府の祝日 CSV・Google Fonts・PyPI・winget | 外へ（HTTPS） | セットアップ・calendar | 決まった URL だけ |
| [notify]（Discord・Slack・Webhook・コマンド） | 外へ | 既定オフ。オンのときだけ | URL は環境変数。送れなくても予想は変えない |
| ローカルAI | 自分の PC（127.0.0.1） | 既定オフ | プロキシを通さない。渡すのは計算済みの候補の数値だけ |
| URL の一括解析 | 外へ | 押したときだけ | 最初の 1 バイトだけ |
| 見守りモニター → 抽出ロイド君 | 自分の PC（127.0.0.1） | 見守りモニターが見えている間だけ | GET の読むだけの問い合わせ（状態・ログ）。プロキシを通さない。抽出ロイド君の settings.json は決まった項目（トリガー・時刻など）だけ出し、鍵・パスワード・クッキーは画面にもコマンドにも出さない。ログ・メッセージの token=・apikey= などは伏せる |
| 統合自動運転 → 抽出ロイド君・erume・肥し | 自分の PC | `autopilot` を動かしたときだけ | 自分では外と通信しない。各ツールのコマンドを流すだけで、鍵・パスワードは扱わない。受け渡しの記録・知らせに、鍵・個人の情報・PC の場所を書かない（書く前に伏せ字を通す）。エルメへの登録は `[deliver] mode = "approve"` で、erume の画面で承認したときだけ。`autopilot dashboard` は 127.0.0.1 だけで、読むだけ |
| collect → 肥し（貯めて溜めて肥し） | 自分の PC（127.0.0.1） | 既定オフ。`[koyashi] mode` が auto か koyashi のときと「肥しにつながるか調べる」を押したとき | 127.0.0.1 以外の住所と、別の場所への転送は断る。プロキシを通さない。受け取ったファイルは SHA-256 を確かめ、受け取り場所の外に出る名前は断る |
| 受け付ける通信 | **無い** | — | 仲良し君はポートを開かない（Web サーバーが無い） |

## 3. 外のプログラムを起動するところ

| ところ | 起動するもの | 決めるのは |
|---|---|---|
| `[notify]` の type=command | 設定に書いたコマンド（例 erume の deliver.mjs） | `config/outputs(.local).toml` を書ける人 |
| 自動抽出（`[auto_extract]`） | 抽出ロイド君のフォルダの `cli.py run` | `config/collect(.local).toml` |
| setup | schtasks・crontab・PowerShell / cscript（ショートカット） | setup.bat を流した人 |
| launcher stop | 自分が起動した記録のある PID と子だけ（taskkill /T /F） | — |

設定ファイルを書き換えられる人は、そこに書いたコマンドを動かせる。PC の利用者だけが書ける場所に置くこと。

## 4. 入力ファイルの扱い

- zip は、フォルダの外を指す名前・パスワード付き・大きすぎるものを展開しない（core/unzip.py）。入れ子は3段まで。
- 的中記号の式は決まった計算だけを通す（Python のコードは動かない）。べき乗は 10 まで・文字のくり返しは不可（2026-12-23。core/marks.py）。
- Excel に書くとき、「=」で始まる文字は式ではなく文字として入れる（2026-12-23。writers/xlsx.py・export.py）。
- 証券コードは文字列で読み、壊れた表は捨てる（設計書 4章）。
- 悪いファイルの修復プロンプトは「別の AI に貼る文」を作るだけで、AI には送らない（利用者が自分で貼る）。中身の一部がプロンプトに入るので、貼る先に注意。

## 5. 権限

- 管理者権限は要らない（Python はユーザー単位で入れる。タスクはユーザーのタスク）。
- 抽出ロイド君のフォルダには書き込まない（自動抽出を除く）。日付フォルダ（data・output）も読むだけ。
- T_N_E（デスクトップ、または `[tne] root` の場所）には、利用者が「セット」を押したときにフォルダを作り、予想・画像を書いたときに `仲良し君out/` へ写しを置く。既存のファイルは消さない・上書きしない。T_N_E は3つのアプリと利用者が誰でも読み書きできるフォルダなので、`仲良し君in/` に置かれたファイルも入力として読まれる（ほかの入力と同じく照合ゲート・列の検査を通る）。

## 6. 問題を見つけたとき

報告の窓口・手順は決まっていない（未確認）。見つけたら [KNOWN_ISSUES.md](KNOWN_ISSUES.md) に足し、秘密が漏れた疑いがあれば Webhook の URL を作り直す。
