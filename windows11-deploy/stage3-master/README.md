# 第3段階: Master Image更新管理

## 安全原則
- 状態遷移: DRAFT -> PRECHECK_OK -> CAPTURE_QUEUED -> CAPTURE_COMPLETE -> APPROVED -> REPLICATED -> B_VERIFIED -> PUBLISHED -> COMPLETE。API/UIの双方で飛び越しを拒否します。
- DRY-RUNは実処理非破壊です。FOG Image作成、Host割当、Capture/Deploy Task、rsync、Driver/CSV同期、CSV公開、手動反映完了/B検証完了/ジョブ完了への実運用状態遷移は実行しません。Job作成・Precheck検証・監査記録はDRY-RUN検証用として保持します。
- 既存実データのあるImage名/PathへのCaptureは既定で拒否します。例外更新は `ALLOW_EXISTING_IMAGE_UPDATE=true` + `OVERWRITE` を要求します。
- Capture完了はディレクトリサイズだけでは判定せず、FOG Task履歴のHost/Image/開始時刻/Task種別と実ファイルを照合します。FOG 1.5実機APIの状態名/IDはPoC必須です。
- 承認はリバースプロキシで認証された利用者とグループを使用し、氏名文字列だけでは承認しません。
- rsyncはServer B FOG API上のImage Pathへ送信します。`RSYNC_SSH_KEY` + `RSYNC_KNOWN_HOSTS` + `StrictHostKeyChecking=yes` を必須とし、同期後に `rsync --checksum --dry-run` の差分0件を確認します。成功後もBから1台Deployして `B_VERIFIED` に進む必要があります。
- B検証後に対応表CSVを公開し、第2段階が新版を選択できるようにします。更新前CSVは `.bak` として保存します。
- `KEEP_APPROVED_GENERATIONS` は表示/運用判断の基準です。自動削除はしません。容量は `MIN_FREE_GB` 未満でCaptureを拒否します。

## Sysprep
本案件は顧客回答により `SYSPREP_POLICY=required` で確定しています。Master Image作成時に `/generalize` を実施し、購入者へOOBEを見せるか否かとは別論点として扱います。 Precheckは最終Sysprepより前に実施し、Capture Task予約後に `Sysprep /generalize /shutdown` を最後のWindows操作として実行します。Precheck内の自己申告値をSysprep成功証明には使用しません。汎用コード上の `waiver` 分岐は残しますが、本案件の通常運用では使用しません。Windows/OEM/Office/案件アプリのライセンス・サポート条件とSysprep後の実機動作は別途確認します。


## rsync LIVE前提
- 第3段階環境ファイルは `/etc/osdeploy-master/master_update.env` に統一します。
- 秘密鍵: `/etc/osdeploy/keys/server_b_ed25519`（例: root:deployops 0640）。known_hosts: `/etc/osdeploy/keys/known_hosts`（例: root:deployops 0644）。実鍵はZIPに含めません。
- `RSYNC_TARGET=deploysync@server-b:/images`、`SUPPORT_SYNC_TARGET=deploysync@server-b:/srv/deploy` のようにrootを指定します。CSVは `04_Config/`、Driverは `03_Drivers/` の同じ相対Pathへ同期します。
- rsync戻り値0だけでは完了にせず、checksum差分0、Server B実Deploy/PnP確認を完了条件にします。
