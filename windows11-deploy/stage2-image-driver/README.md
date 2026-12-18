# 第2段階 Image自動判定・承認済みドライバー自動補完

## 目的
- FOG Inventoryのメーカー・型番と `machine_image_map.csv` を完全一致で照合し、Image候補を決めます。
- 0件はSTOP、複数件はAMBIGUOUSとして停止します。
- 人が確認したPCだけFOGへImage割当・Deploy taskを発行します。
- Windows起動後、PnPの問題コード28（ドライバー未導入）がある場合は、Linuxサーバー上で事前承認されたINFだけを自動適用し、再スキャンします。

## ドライバー自動補完の安全方針
自動化するのは「承認済みINFの適用」だけです。メーカーWebサイトからその場で最新版を検索・ダウンロードして無条件に導入する機能は実装しません。

理由：同じ製品名でも搭載デバイスやハードウェアリビジョンが異なる場合があり、最新版が必ずしも現行Image・業務アプリと互換とは限りません。また、メーカー配布物にはBIOS/firmware、GUI必須EXE、再起動必須処理が含まれることがあります。大量展開で未検証版を一括導入すると影響範囲が大きいため、公式配布物を1台で確認して承認済みフォルダーへ置く運用とします。

## Linux側設定
`osdeploy.env.example` を `/etc/osdeploy/osdeploy.env` に配置し、FOG URL/Token、`MAPPING_CSV`、`DRIVER_ROOT` を実値へ変更します。管理LAN成立前はセル単体運用とし、Server AではA側Tokenだけを設定して `WEB_BIND=192.168.10.1`、Server BではB側Tokenだけを設定して `WEB_BIND=192.168.20.1` とします。未設定側はdisabled扱いとし、初回は `DRY_RUN=true` のままセル内Windowsから `http://<セルIP>:8081/health` へ到達できることを確認します。

ドライバーは次の例のように保管します。

```text
/srv/deploy/03_Drivers/
  HP/HP_ProBook_450_G9/
    *.inf / *.cat / *.sys ...
  FUJITSU/LIFEBOOK_A5513_NX/
    *.inf / *.cat / *.sys ...
```

`machine_image_map.csv` の「ドライバーフォルダー」は `DRIVER_ROOT` からの相対パスです。

## Windows側の自動補完
第2段階へ移行するとき、基準Imageへ次を登録します。

```powershell
.\install_driver_remediation_task.ps1 `
  -ScriptPath .\postdeploy_driver_remediation.ps1 `
  -MonitorToken '<POSTCHECK_TOKEN>' `
  -DriverApiToken '<DRIVER_API_TOKEN>' `
  -ServerAStage2Url 'http://192.168.10.1:8081' -ServerAMonitorUrl 'http://192.168.10.1:8080' `
  -ServerBStage2Url 'http://192.168.20.1:8081' -ServerBMonitorUrl 'http://192.168.20.1:8080'
```

URL引数は省略せず、各セルの実到達先を明示します。

起動後の処理順：
1. 展開LANのIP帯からServer A/Bを判定。
2. Windows自身のManufacturer / Modelを取得。
3. 第2段階APIへ問い合わせ、CSVの承認済みドライバーフォルダーを解決。
4. 問題コード28がある場合だけ、該当フォルダーをLinuxサーバーからZIPで取得。
5. `pnputil /add-driver ... /subdirs /install` で承認済みINFを適用。
6. 再スキャンし、問題デバイスが0件ならSUCCESS。残る場合はFAIL。
7. 最終結果を第1段階監視APIへ送信。

ドライバープラン/パッケージAPIは `DRIVER_API_TOKEN` を要求し、CSVで完全一致した承認済みフォルダー以外を配信しません。TokenはWindowsの `driver_remediation_config.json` に保存されますが、登録スクリプトがSYSTEM/AdministratorsのみにACLを制限します。任意パス指定やメーカーサイトへの外部アクセスは行いません。

## 新機種追加
1. FOGへ1台登録し、InventoryのManufacturer / Modelを控えます。
2. 責任者が使用Imageを決めます。
3. メーカー公式から必要ドライバーを取得し、1台で動作確認します。
4. 承認されたINF一式を `03_Drivers/<メーカー>/<Model>/` へ置きます。
5. `machine_image_map.csv` へ1行追加します。
6. `DRY_RUN=true` でImage候補とDriver folderを確認します。
7. テストPC1台でDeploy→自動ドライバー補完→PnP 0件まで確認後、本番対象へ追加します。

## 注意
- 初回LIVEは必ず1台です。複数台書込みの途中でFOG APIエラーが出た場合、先に成功したPCを自動ロールバックする機能はありません。
- EXE/MSI/BIOS/firmwareは自動実行しません。必要な場合は個別手順と承認を用意します。


## UI認証・Deploy権限
管理LAN成立前のセル単体PoCでは上記のセルIPへbindし、セル内WindowsからのStage2 API到達を確認します。管理LAN成立後にリバースプロキシ方式へ移行する場合は、その時点でbind/公開経路を再設計します。

管理LAN成立後にLIVEをリバースプロキシ経由で公開する場合は、リバースプロキシが `X-Remote-User` / `X-Remote-Groups` を付与し、`DEPLOY_GROUP`（既定 `osdeploy-deployers`）所属者だけが確認Token発行とDeploy APIを実行できるようにします。その構成へ移行した時点ではアプリ本体をloopback待受へ変更し、外部から認証ヘッダーを直接偽装できない構成にします。
