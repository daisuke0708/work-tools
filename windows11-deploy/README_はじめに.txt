Windows 11 OS 自動展開システム　完成版ファイル構成ガイド
更新日：2026年9月16日

■ このREADMEの目的
このフォルダー一式には、概要・提案資料、設計資料、環境構築・運用手順、PoC/テスト仕様、Python/PowerShell実装が含まれます。
「最初に何を読むか」「実際の構築時にどの資料を使うか」「ソースコードをどこまで触るか」を迷わないよう、用途別に整理しています。

このシステムは、FOGだけ・Pythonだけで完結するものではありません。
FOG、Python、Windows/PowerShell、人による確認・承認を役割分担させ、危険な操作だけは人の確認を残したうえで、繰り返し作業を自動化する構成です。


■ まず読む順番
1. 01_概要・提案/Windows11_OS自動展開システム_提案書.docx
   → システム全体像、3段階構成、Server A/B、1GbE/10GbE、運用方針を確認します。

2. 02_設計/Windows11_OS自動展開システム_FOG操作画面遷移ガイド_最終版.pdf
   → 実際にどの画面を見て、どの操作を行うかを把握します。
   → FOG実画面・独自UIイメージの「参考画面」と、その直後の「現行仕様」を1/2・2/2で対応付けています。

3. 02_設計/Windows11_OS自動展開システム_シーケンス図.pdf または .md
   → FOG・Python・Windows/PowerShell・人が、どの順番で動くかを確認します。
   → PDFは閲覧用、MDはMermaidの編集用元データです。

4. 02_設計/Windows11_OS自動展開システム_Pythonソース説明・処理フロー・環境設定ガイド.docx
   → 図に出てくる関数/API、環境固有値、設定ファイル、実装の責務を確認します。

5. 03_環境構築・運用/ の1GbE版または10GbE版の環境構築手順書（PDF / DOCX）
   → Ubuntu/FOG/ネットワーク/Python/Windowsタスクを実際に構築するときに使用します。
   → PDFは実作業時の閲覧用、DOCXは編集原本です。ACTION/CMD等の番号は各項番ごとに01から振り直します。

6. 05_Python/README_利用ガイド.txt と各段階README.md
   → Python/PowerShellフォルダーの役割、変更対象、推奨確認順を確認します。

7. 04_PoC・テスト/Windows11_OS自動展開システム_PoC実施進行表.docx
   → PoC当日の実施順、STOP条件、次工程へ進む条件を確認します。

8. 04_PoC・テスト/ の各段階テスト仕様書・総合テスト仕様書
   → 段階ごとの合否判定と、全体を接続した最終確認に使用します。

9. 03_環境構築・運用/Windows11_OS自動展開システム_段階移行・運用拡張手順書.pdf / .docx
   → 第1段階から第2・第3段階へ追加導入するとき、または前段階へ戻すときに使用します。

10. 03_環境構築・運用/Windows11_OS自動展開システム_サーバ移行・バックアップ・障害復旧手順書.pdf / .docx
    → Server故障、移行、バックアップ/復元、監査ログ復旧時に使用します。


======================================================================
01_概要・提案
======================================================================
・Windows11_OS自動展開システム_提案書.docx
  システム全体の提案内容をまとめた主資料です。
  FOGによるLAN展開、3段階の導入方針、Pythonによる安全ゲート、Master更新、Server A/B、
  1GbE/10GbE、PoCで確認すべき範囲を説明します。

・Windows11_OS自動展開システム_ドライバー自動補完方針_ご説明.docx
  PnPUtilとドライバー自動補完についての補足資料です。
  自動化対象は「事前に検証し、承認済みとしてServerへ登録したINF」に限定します。
  メーカーWebから最新版を無条件取得すること、未検証EXE/MSI、BIOS/firmwareを無条件実行することは対象外です。


======================================================================
02_設計
======================================================================
・Windows11_OS自動展開システム_FOG操作画面遷移ガイド_最終版.pdf
  FOG標準画面と独自UIの画面イメージを中心に、操作→裏側の処理→次の確認を追う資料です。
  旧版で分かりやすかった実画面・画面イメージを残し、その次のページで最新の安全条件・現行仕様を説明します。
  「参考画面 1/2」「現行仕様 2/2」の表示がある箇所は、2ページを1セットとして確認してください。

・Windows11_OS自動展開システム_シーケンス図.pdf
  Python・FOG・Windows/PowerShell・人の処理順を図で確認する資料です。
  先頭の全体フローでシステム全体を把握した後、各段階の詳細図を確認してください。
  第2段階の複数Host選択はHost単位Unicastであり、FOG Multicastとは別操作です。

・Windows11_OS自動展開システム_シーケンス図.md
  上記PDFの編集用元データです。Mermaid形式で記載しています。
  API名、状態名、処理主体を修正する場合は、実装ソース・PDF・Python説明書との整合性も確認してください。

・Windows11_OS自動展開システム_Pythonソース説明・処理フロー・環境設定ガイド.docx
  Python/PowerShellソースを実行順で理解するための設計資料です。
  第1～第3段階の主要関数/API、環境構築時に決めるIP/NIC/Token/Image ID/Path、
  通常変更する設定ファイルと原則変更しないソースを説明しています。


======================================================================
03_環境構築・運用
======================================================================
このフォルダーの4手順書は、PDFとDOCXを同じ内容で収録しています。
PDFは実作業時に読みやすいレイアウトへ整えた閲覧・実行用、DOCXは将来の修正・引継ぎに使う編集原本です。
コマンドは可能な限り1コマンド=1アクションへ分割し、ACTION/CMD等の番号は「1.」「2.」「4-1.」など各項番ごとに01から採番し直します。

・Windows11_OS自動展開システム_Linux版_環境構築手順書_現行1GbE機材のみ版.pdf / .docx
  新規10GbE機材を用意しない場合の構築手順です。
  Server A/Bのオンボード1GbEを展開LANに使用し、共通管理LANがない期間は各Serverをローカル管理します。
  Server A/B間を直接管理できない期間は、中央監視やrsyncを前提にせず、セル別運用・基準PC再Captureを使います。

・Windows11_OS自動展開システム_Linux版_環境構築手順書_10GbE機材あり版.pdf / .docx
  10GbEを展開LAN、オンボード1GbE等を管理LANとして分離できる場合の構築手順です。
  NIC名確認、Netplan、FOG/DHCP/TFTP/NFS/Web、ルーティング、Firewall、切戻し、PXE/Multicast確認まで扱います。
  物理媒体はRJ45/SFP+/DAC/光など、採用NIC・Switchに応じて決定します。

・Windows11_OS自動展開システム_段階移行・運用拡張手順書.pdf / .docx
  第1段階だけで開始して後日第2段階を追加する場合、または第2段階から第3段階を追加する場合に使用します。
  第2段階から第1段階へ戻す際は、LinuxサービスだけでなくWindows側タスク・送信先も第1段階へ戻します。

・Windows11_OS自動展開システム_サーバ移行・バックアップ・障害復旧手順書.pdf / .docx
  Server A/Bの計画移行、障害復旧、FOG DB/Image、Python、設定、承認済みDriver、監査ログの
  バックアップ/復元に使用します。


======================================================================
04_PoC・テスト
======================================================================
・Windows11_OS自動展開システム_PoC実施進行表.docx
  PoCを実施順に進めるための進行表です。
  各工程のSTOP条件、次工程へ進む条件、対応するテストIDを確認します。

・Windows11_OS自動展開システム_第1段階_テスト仕様書.docx
  FOG/PXE/Capture/Deploy/Multicast/監視/PnP結果集約を確認します。
  deployment_idによって、過去のPnP結果が新しいDeployへ流用されないことも確認対象です。

・Windows11_OS自動展開システム_第2段階_テスト仕様書.docx
  Image自動判定、人確認、確認Token、実行直前再照合、Host単位Unicast Deploy、
  承認済みINF自動補完、案件連動、3010再起動要求、PnP再判定を確認します。

・Windows11_OS自動展開システム_第3段階_テスト仕様書.docx
  Master更新Job、Precheck、Capture、承認、Server B反映、B検証、対応表公開、ロールバックを確認します。
  DRY-RUNで外部書込みが発生しないこと、禁止状態遷移を拒否することも確認対象です。

・Windows11_OS自動展開システム_全段階_総合テスト仕様書.docx
  第1～第3段階を接続した最終業務フローを確認します。

※ 実FOG、Windows実機、PXE、Multicast、10GbE、実rsync等が必要な試験は、実施するまで「実施済み」と扱いません。


======================================================================
05_Python
======================================================================
・Windows11_OS自動展開システム_Python機能_実装・導入手順書.docx
  Python/PowerShell一式のインストール、権限、設定、DRY-RUN→LIVE切替、サービス起動の説明です。

・README_利用ガイド.txt
  第1～第3段階の各ファイルの役割と、推奨確認順をまとめた入口資料です。

・第1段階_監視/
  FOG A/BのHost/Task/Inventory/Image/Multicast進捗と、Windowsから送られる今回のPnP結果を表示します。
  FOGへImage割当/Deployを書き込みません。
  Deployごとにdeployment_idを持ち、OS展開完了と今回のPnP完了を別々に判定します。

・第2段階_Image判定・ドライバー補完/
  案件＋FOG Inventory＋machine_image_map.csvでImageとDriver folderを判定します。
  利用者が確認した内容を確認Tokenへ固定し、CSV/Host/Image等を実行直前に再照合して一致した場合だけDeployします。
  複数Host選択はHost単位Unicastです。MulticastはFOG標準機能を別操作します。
  Windows起動後、Code 28がある場合は承認済みINFだけを適用して再判定します。
  Multicast後のDriver自動補完連携はPoCで最終確定します。現行コードにはtaskTypeID=8のMulticast Task検出処理がありますが、案件・Session/Task・Host・実展開Image・deployment_id・Driver folderを1展開回として安全に照合する方式は未確定です。Python事前バッチ登録＋FOG実行照合を基本候補とし、完成済み機能として扱いません。

・第3段階_マスター更新/
  Master更新Job、Precheck、Server A Capture、認証済み承認、Server B反映、B検証、通常展開への公開を管理します。
  DRY-RUN中はImage作成/Capture/rsync/CSV更新など外部書込みを実施しません。


■ 第1～第3段階の役割
第1段階：FOGを使った手動Deploy/Multicast + 進捗/PnP監視
  ・独自UIからFOGへDeployを書き込まない。
  ・新しいDeploy開始時は、過去PnP結果を今回のSUCCESSとして使わない。

第2段階：Image候補判定 + 人の確認 + 安全なDeploy + Driver補完
  ・案件/Host/Image/対応表を確認Tokenに固定する。
  ・実行直前再照合が一致した対象だけHost単位Unicast Deployを発行する。

第3段階：Master更新ワークフロー
  ・Precheck → Capture → 承認 → Server B反映 → B検証 → 対応表公開 → 完了を状態遷移で管理する。
  ・状態を飛び越す操作や、承認後・複製後からの再Captureを拒否する。


■ Driver運用で重要な考え方
1. PnPUtilは「検出だけ」で終わらず、第2段階では承認済みINFの自動補完と再判定まで行います。
2. 「最新だから安全」とはみなしません。新規Driverは人が公式入手元から取得し、事前検証します。
3. 承認済みDriverだけをServer側のDriver領域へ登録し、自動補完対象にします。
4. EXE/MSI、BIOS/firmwareは機種固有条件、GUI、再起動、失敗影響が大きいため無条件自動化しません。
5. Driver補完タスクは成功後も削除せず、deployment_id単位で1回だけ実行します。新版ImageをCaptureしてもタスクを残します。
6. PnPUtilが再起動要求（例：3010）を返した場合は即SUCCESSにせず、再起動後に同じdeployment_idで再検証します。


■ Masterと基準PC
・Master Imageの運用上の正：Server A
・配信用レプリカ：Server B
・基準PC：Masterを一時展開し、Windows Update/Office/共通設定/Precheckを行った後、Server AへCaptureするWindows PC
・Server Bへ反映しただけでは完了とせず、Bから1台Deploy/PnP確認後に通常展開用対応表へ公開します。
・1機種の基本確認では、Capture元となる基準PC 1台＋別のDeploy確認先となるテストPC 1台の計2台を使用します。この2台はPoC全体の必要台数ではありません。5台/10台Multicast試験では受信PCを別途確保します。代表機は機種・検証対象の意味、基準PC/テストPCは役割の意味であり、代表機を兼用できます。


■ DRY-RUNとLIVE
・DRY-RUN：計画・判定・表示・監査記録だけを行い、外部環境へ変更を加えません。
・LIVE：権限・確認・安全ゲートを通過した操作だけを書き込みます。
・DRY-RUNではFOG Image作成、Host Image割当、Deploy/Capture task、rsync、Driver/CSV複製、対応表公開を行いません。


■ Sysprep（顧客回答により方針確定）
購入者へ初回OOBEを表示しないことと、複製用Imageを一般化することは別の論点です。
本案件ではMaster Image作成時に `Sysprep /generalize` を実施し、`SYSPREP_POLICY=required` を使用します。検査完了後から出荷までの間にSysprepを再実行する運用ではありません。
Windows/OEM/Office/案件アプリのライセンス・サポート条件、Sysprep後の実機動作、既存Sysprep工程とFOG Capture工程の接続は別途確認します。汎用コードのWaiver機能は残しますが、本案件の通常運用では使用しません。


■ 実機構築時に必ず確認・置き換える値
・Linux NIC名
・Server A/Bの展開LAN IP、管理LAN IP（導入する場合）
・FOG API Token / User Token
・FOG Host名 / Host ID / Serial / MAC
・FOG Image名 / Server A Image ID / Server B Image ID / Image Path
・FOG InventoryのManufacturer / Model
・承認済みDriver folder、INF、版/ハッシュ
・Windows Driver API Token等の秘密値
・リバースプロキシ認証の利用者/権限グループ
・Server A→B rsync用サービスユーザー、SSH鍵、known_hosts、書込み権限
・10GbE採用時のNIC/Switch/媒体、実NIC名、MTU/ルーティング/Firewall

※ Token、Password、SSH秘密鍵等の実値は、配布ZIPやサンプル設定へ保存しないでください。

以上

【ver2追加注意 - 環境構築】
・第3章へ進む前に、安全な一時インターネット経路を確定してください。経路未確定時は第3章手前でSTOPします。新規機材購入は前提とせず、内蔵Wi-Fi、既存/借用USB-LAN、ネットワーク担当者が用意できる分離型経路の順に確認します。
・Multicastの業務運用前提は「同一案件・同一Imageを1バッチ」「FOGへHostを事前登録し対象一覧を確定してから展開」です。Python事前バッチ＋FOG実行照合等の技術連携方式はPoCで最終確定します。
・PoC開始時はHP ProBook 450 G9 2台でCapture→別PC Deploy→Windows起動→PnP確認を優先します。FUJITSU機および5台/10台Multicast用PCは回答待ちです。
・2026-09-17のServer A実機確認で、USB-LAN候補は NIC=enx0050b6a929da / MAC=00:50:b6:a9:29:da / DHCP 192.168.1.24/24 まで確認でき、切断・再接続後もroute/DNS残留なしを確認しました。一方、USB-LAN経由のDNS個別問い合わせ・実Internet/APT通信は未確認です。第3章後にeno1を192.168.10.1/24・default gatewayなしへ移行した状態で最終通信確認を行い、PASSするまで正式採用確定としません。
・第3章開始前のeno1=192.168.1.52/24（DHCP、metric 100）は今回の実機現在値であり、恒久展開IPではありません。第3章後の設計値はeno1=192.168.10.1/24、default gatewayなしです。
・Server保守用USB-LANを接続するときはeno1のLANケーブルを抜かず、USB-LAN用の別LANケーブルを追加接続します。1GbEのみ構成の通常運用ではUSB-LANは未接続とし、外部取得が必要な保守時だけ一時接続し、作業後に切断してroute/DNS残留とeno1の状態を確認します。USB-LANを恒常管理NICとして使用しません。
・10GbE導入後は10GbEを展開LAN、オンボード1GbE等を恒常管理LANとして分離します。USB-LANの一時外部接続用途と管理LANを混同しません。Master PCのWindows/Office Update時のInternet接続方式は別途決定事項です。
