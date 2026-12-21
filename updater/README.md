# work-tools 自動更新（updater）

GitHub の非公開リポジトリ `daisuke0708/work-tools` からツールの最新版を取得し、PC上の既存ツールフォルダへ自動で反映する仕組みです。

**作業者は何もしなくて大丈夫です。** セットアップする人が初回に1回だけ `setup.bat` を実行すれば、あとはログオン時・毎日8時・1時間ごとに、画面を出さずに自動更新されます。ファイルの受け渡しや手作業のコピーは不要になります。

## セットアップする人向け（初回に1回だけ）

1. このフォルダ（`updater`）をPCに置く（zip解凍など）。
2. `setup.bat` をダブルクリックする。
3. Git が入っていない場合は、その場で確認が出るので、よければ導入する（`winget install --id Git.Git -e --source winget`）。
4. GitHub のログイン画面が出たら、ブラウザでログインする（認証は Git Credential Manager が保持するので、以降は自動で通ります。トークンはどこにも埋め込みません）。
5. 「セットアップ完了」と出たら終わりです。

セットアップでやること:

- リポジトリを `%USERPROFILE%\work-tools` へ取得（初回 clone、以降は `git pull --ff-only`）
- デスクトップ上の既存ツールへ最新版を同期（下記の対象）
- タスクスケジューラへ自動更新を登録（管理者権限不要、現在のユーザーのタスク）
  - `work-tools自動更新（ログオン時）` … ログオンの2分後
  - `work-tools自動更新（毎日）` … 毎日 8:00 ＋ 1時間ごと（毎時）
  - どちらも非表示実行で、結果はログファイルに残ります。失敗しても画面は出ず、作業は止まりません（次回に再試行）。

## 作業者向け

何もしなくて大丈夫です。いつもどおりツールを使ってください。

- 更新は裏で自動で行われます。画面は出ません。
- ツールを開いたまま更新のタイミングになっても、ファイルは安全な形で置き換えます。使用中で置き換えられない場合は、その回は見送って次回に回します（壊れません）。
- すぐ最新にしたいときだけ、`update-tools.bat` をダブルクリックしてください（任意）。
- JOA拡張機能は、新しい版が来たら自分で再読み込みして反映します（v1.2以降）。
  Chromeの更新ボタンを押す必要はありません。

## 既存PCへの反映（1時間ごと＋拡張機能の自己再読み込み）

すでにセットアップ済みのPCでは、初回だけ次を行ってください。
以降は手作業なしで、更新が1時間以内に自動反映されます。

1. `setup.bat` をもう一度実行する（タスクが同じ名前で上書き登録され、
   1時間ごとの実行が追加されます。GitHubログインは通常不要です）。
2. Chromeで `chrome://extensions` を開き、「JOA予約自動入力」の
   更新ボタン（↻）を1回押す（自己再読み込みの仕組み自体を
   読み込ませるため。バージョンが v1.2 になれば完了です）。

## 同期対象と除外

同期対象は `sync-map.json` で定義しています（初期値）:

| リポジトリ内 | コピー先（デスクトップ上を探す） |
|---|---|
| `auction-tool/auction_bid_app.html` | `auction-tool\` またはデスクトップ直下の同名ファイル |
| `shukka-tool/app.py` | `shukka-tool\app.py` |
| `shukka-tool/index.html` | `shukka-tool\index.html` |
| `auction-tool/joa-bid-extension/` 一式 | `joa-bid-extension\` または `auction-tool\joa-bid-extension\`（デスクトップ上）、`Downloads\joa-bid-extension\joa-bid-extension\` または `Downloads\joa-bid-extension\` |

- JOA拡張機能は、Chromeが `Downloads\joa-bid-extension\joa-bid-extension\` から読み込んでいる実機があったため、Downloads側の場所もコピー先候補に入れています（デスクトップ側だけ更新しても拡張機能に反映されないため）。
- コピー先の候補が無ければデスクトップ内を同名で探します。1つだけ見つかればそこへ、複数あれば勝手に決めずに飛ばしてログに残します。見つからなければ、リポジトリ内（`%USERPROFILE%\work-tools\...`）のものをそのまま使う案内をログに出します。新しい場所へ勝手に散らかしません。
- 対象を増やしたいときは `sync-map.json` の `targets` に足してください。
- `sync-map.json` の変更は、更新（pull）した回から反映されます（取得直後にリポジトリ内の最新版を読み直します）。`-MapPath` で明示指定した場合は、その指定が優先されます。

設定・データ保護のため、次のファイルは**上書きしません**（`sync-map.json` の除外リスト）:

- ファイル名: `config.json`、`ec_state.json`、`ec_orders.json`、`settings.json`、`data.json`、`.env`
- パターン: `*_state.json`、`*.local.json`、`credentials*`、`*secret*`、`*.token`、`*.key`、`*.pem`、`*.db`、`*.sqlite*`、`*.log`
- フォルダ: `__pycache__`、`node_modules`、`.git`、`tests`
- 拡張機能の `manifest.json` は動作に必要なため除外しません。

## バックアップとログ

- 上書き前のファイルは `%USERPROFILE%\work-tools-backup\<日時>\` にバックアップします。戻したいときはそこからコピーしてください。
- 更新の記録は `%LOCALAPPDATA%\work-tools-updater\update.log` に残ります（何を更新したか、見送ったか、エラー）。
- 変更がなければ「最新です」と記録されます。

## トラブル時

- **Git がない**: `setup.bat` が導入を確認します。手動なら `winget install --id Git.Git -e --source winget`。
- **ログイン画面が繰り返し出る**: Git Credential Manager の保存が効いていない可能性があります。セットアップをもう一度実行し、ログイン時に「保存」される流れで進めてください。
- **pull できない（ローカル変更）**: `%USERPROFILE%\work-tools` 内のファイルが書き換えられていると、安全のため止まります。そのフォルダは「取得専用」として扱い、編集はデスクトップ側のツールフォルダで行ってください。戻す場合は担当者に確認してください。
- **自動更新を止めたい**: `setup.bat -Remove` を実行するとタスクを解除します。手動確認はタスクスケジューラで `work-tools自動更新` を検索してください。
- **時刻を変えたい**: タスクスケジューラで `work-tools自動更新（毎日）` のトリガーを編集してください。

## 構成

| ファイル | 内容 |
|---|---|
| `setup.bat` / `setup.ps1` | 初回セットアップ（取得＋動作確認＋自動更新の登録）。`-Remove` で解除 |
| `update-tools.bat` / `update-tools.ps1` | 更新本体。手動実行用 bat と、自動実行（`-Quiet`）でも使う本体 |
| `sync-map.json` | 同期対象と除外リストの定義 |

## 注意

- Windows実機での動作は未確認です。初回セットアップ時に、更新結果とログを確認してください。
- リポジトリは非公開のため、初回だけ GitHub ログインが必要です。ログインできるアカウントでセットアップしてください。
