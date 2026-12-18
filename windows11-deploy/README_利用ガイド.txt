Windows 11 OS 自動展開システム　Pythonフォルダー利用ガイド
更新日：2026年9月14日

■ このREADMEの目的
このフォルダーは、第1段階（監視）、第2段階（Image判定・Driver補完）、第3段階（Master更新）のPython/PowerShell実装をまとめています。
まずこのREADMEで「どのファイルが何をするか」と「どの順番で確認するか」を把握し、詳細は各段階README.mdと実装・導入手順書を参照してください。

======================================================================
■ 第1段階_監視
======================================================================
app.py
  Web/API本体。FOG A/BのHost/Task/Inventory/Image/Multicastを読取り、deployment_id単位でOS展開とPnP結果を分離表示します。
  第1段階ではFOGへのImage割当・Deploy書込みを行いません。

fog_client.py
  FOG REST API読取クライアント。FOG 1.5.xでHost内に展開されないInventory/Imageは必要に応じて別APIから取得します。

monitor.env.example
  FOG URL/Token、監視Host、中央監視、認証/権限等の設定例。
  実Tokenはサンプルファイルへ保存しません。

postdeploy_pnp_check.ps1
  Windows起動後、有効IPv4取得を待機し、現在deployment_idを取得してPnP結果を監視APIへ送信します。
  APIPAを管理LANとして扱わず、送信失敗時は上限付きで再試行します。

postcheck_config.example.json
  A/BセルのIP帯、監視API送信先等のWindows側設定例。

install_postcheck_task.ps1
  第1段階用PowerShellをWindows起動時タスクへ登録します。
  第1段階のみで使用し、第2段階へ移行するときはDriver補完タスクへ差し替えます。

install.sh
  Linux側の第1段階サービス・ファイルを導入します。

osdeploy-monitor.service
  第1段階監視のsystemdサービス定義。

templates/index.html / static/app.css
  20台監視Web画面。

tests/
  deployment_id、過去PnP結果の再利用防止、A/B統合、Host照合等の回帰テスト。

【第1段階の重要仕様】
- Deployごとにdeployment_idを持ち、過去のSUCCESSを新しいDeployへ流用しません。
- Host名だけでなくHost ID、Serial、正規化MACを照合します。
- MACはコロン、ハイフン、ピリオド、大文字/小文字等の表記差を吸収します。
- 「OS展開完了」と「今回のPnP検査完了」は別判定です。
- 管理LANでA/Bへ共通到達できる場合は中央監視へ集約します。共通経路がない1GbE期間はセル別監視です。


======================================================================
■ 第2段階_Image判定・ドライバー補完
======================================================================
app.py
  Image判定API、確認Token、Deploy直前再照合、安全ゲート、Driver plan/package APIを提供します。
  案件・選択Host・Image ID/名・対応表SHA-256・確認時刻等を固定し、実行直前再判定と一致した場合だけFOGへ書き込みます。

mapping.py
  machine_image_map.csvを読み込み、案件＋Manufacturer＋Modelを完全一致で判定します。
  0件=STOP、1件=MATCH、複数件=AMBIGUOUSです。

fog_client.py
  FOG REST API読取/書込クライアント。Inventory/Image/Active Taskを取得し、LIVE時にHost Image割当とDeploy taskを行います。

machine_image_map.csv
  機種→Image名→Server A/B Image ID→Image Path→Driver folder等の対応表。
  新機種・新版Imageを運用へ追加するときの主要な保守対象です。

osdeploy.env.example
  FOG URL/Token、CSV、DRIVER_ROOT、DRY_RUN、認証グループ等の設定例。

postdeploy_driver_remediation.ps1
  Windows起動後、有効IPv4待機→展開Context取得→Code 28検出→承認済みINF取得→PnPUtil適用→再判定→結果POSTを行います。
  案件はDeploy時のContextと連動し、固定値「標準」にはしません。
  PnPUtilの再起動要求（例：3010）は即SUCCESSにせず、再起動後に同じdeployment_idを再検証します。

driver_remediation_config.example.json
  Windows側のセルIP、Stage2 API、中央監視URL、再試行条件等の設定例。

install_driver_remediation_task.ps1
  第2段階Driver補完タスクをWindows起動時タスクとして登録します。
  第2段階へ移行した後に、管理者PowerShellで実行します。
  タスクは成功後も削除せず、deployment_id単位で一度だけ処理します。

install.sh / osdeploy.service
  Linux側の第2段階サービス導入とsystemdサービス定義。

templates/index.html / static/app.css
  Image候補判定・確認・Deploy画面。

tests/
  Mapping、確認Token、CSV hash、Deploy再照合、Driver plan、認証、Windowsスクリプト契約等の回帰テスト。

【第2段階の重要仕様】
- 画面表示後に案件、CSV、Host、Image等が変わった場合、確認状態を失効させます。
- Deploy直前にCSV/FOG情報を再取得し、確認時と違えばDeployを拒否します。
- DRY_RUN=trueではFOGへのHost Image割当・Deploy taskを行いません。
- 複数Hostを選択してもHost単位Unicastです。MulticastはFOG標準Group/Named Multicast Sessionを別操作します。
- Driver plan/package APIはWindows専用Tokenで保護し、秘密値をHTMLへ埋め込みません。
- メーカーWebから未検証の最新版Driverを自動取得する機能はありません。承認済みINFだけを配信します。


======================================================================
■ 第3段階_マスター更新
======================================================================
app.py
  Master更新管理Web/API。Job作成、Precheck再検証、Capture、承認、Server B反映、B検証、公開、完了の操作入口です。

workflow.py
  Job状態遷移、安全条件、Precheck本人性/鮮度検証、禁止遷移、既存Image上書き防止等を管理します。

fog_client.py
  Server A Capture、FOG Image/Host/Task確認、Server B Image Path解決等のFOG API処理。

master_update.env.example
  基準PC、承認者、DRY_RUN、Image作成/更新、容量下限、複製方式、SSH/rsync等の設定例。

master_precheck.ps1
  基準PCでPnP、Secure Boot、Driver補完タスク、Host identity、Sysprep状態等を取得し、Job用precheck.jsonを生成します。
  承認済みINFをMasterへ反映する場合も、明示指定された承認済みDriverだけを扱います。

install.sh / osdeploy-master.service
  Linux側の第3段階サービス導入とsystemdサービス定義。

templates/index.html / static/app.css
  Master更新Job・Capture・承認・SYNC・BVERIFY・PUBLISH等の操作画面。

tests/
  状態遷移、DRY-RUN非書込み、Capture禁止条件、rsync/SSH安全条件等の回帰テスト。

【第3段階の状態遷移】
DRAFT
  -> PRECHECK_OK
  -> CAPTURE_QUEUED
  -> CAPTURE_COMPLETE
  -> APPROVED
  -> REPLICATED
  -> B_VERIFIED
  -> PUBLISHED
  -> COMPLETE

【第3段階の重要仕様】
- DRY-RUN中はImage作成、Capture task、rsync、Driver/CSV複製、CSV更新等の外部書込みを行いません。
- PrecheckはJob ID、Host ID/名、Serial、MAC、取得日時、必須項目、Secure Boot、Driver task、Sysprep等を検証します。
- CaptureはPRECHECK_OK等の許可状態でだけ実行し、競合Active Task、容量不足、既存Image/Pathの意図しない上書きを拒否します。
- Capture完了は「ファイルがある/サイズ>0」だけで判定せず、FOG Task履歴、Host、Image、開始時刻、実ファイルを照合します。
- rsyncはServer B側Image PathをAPIで解決し、SYNC確認後に固定SSH鍵+known_hostsで実行します。
- rsync成功だけでは完了にせず、checksum差分0とServer Bからの1台Deploy/PnP確認後にPUBLISHします。


======================================================================
■ 共通の権限・秘密情報
======================================================================
- 777のような過剰権限は使用せず、deployops/deployadmin、setgid、0640/0660等で管理します。
- 第2/第3段階LIVE UIは、管理LAN内・リバースプロキシ認証を前提とします。
- Deploy/Capture/承認等は権限グループを分離します。
- 実Token、Password、SSH秘密鍵は配布ZIP、HTML、サンプル設定へ保存しません。
- Stage3環境ファイルは `/etc/osdeploy-master/master_update.env`、Stage1/2は `/etc/osdeploy/` 配下で分離します。


======================================================================
■ Sysprep
======================================================================
購入者へ初回OOBEを表示しないことと、複製用Imageを一般化することは別問題です。
本案件ではMaster Image作成時に `Sysprep /generalize` を実施し、`SYSPREP_POLICY=required` を使用します。
検査完了後から出荷までの間に再度Sysprepを実行するかという論点とは分離します。Windows/OEM/Office/案件アプリのライセンス・サポート条件とSysprep後の実機動作は別途確認します。
汎用コードの `waiver` 分岐は残しますが、本案件の通常運用では使用しません。


======================================================================
■ 推奨確認順
======================================================================
1. 第1段階を構築し、FOG読取・監視・deployment_id・PnP結果集約を1台で確認する。
2. 第1段階の5台/10台、FOG標準Multicast、A/Bセル別監視をPoCで確認する。
3. 第2段階を `DRY_RUN=true` で起動し、MATCH/STOP/AMBIGUOUS、確認Token、CSV hash、実行直前再照合を確認する。
4. テストPC1台だけで第2段階LIVEのHost単位Unicast Deployを確認する。
5. Windows起動後のDriver補完を、Code 28なし/あり、API再試行、案件一致/不一致、3010再起動要求を含めて確認する。
6. 第3段階をDRY-RUNで確認し、外部書込みが発生しないことを確認する。
7. 新しいテストImage名/Pathで、Precheck -> Capture -> 別PC検証 -> 承認 -> Server B反映 -> B検証 -> PUBLISHの順に確認する。
8. 最後に全段階総合テストを実施し、通常運用・月末更新・障害復旧・段階切戻しまで閉じることを確認する。

※ 実FOG、Windows実機、PXE、Multicast、10GbE、実rsyncが必要な項目は、実施するまで「実施済み」と扱いません。

以上
