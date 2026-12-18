# Windows11 OS自動展開システム

FOG（PXEブート／Capture／Deploy／Multicastの実展開エンジン）を基盤に、Python製の安全ゲート・状態管理アプリとWindows側PowerShellを組み合わせ、複数台のPCへWindows 11マスターイメージを安全に展開するためのシステムです。FOG単体でもPython単体でも完結せず、「FOG＋Python＋PowerShell＋人の確認・承認」の役割分担になっています。

## 作者について

提案書・手順書・Pythonアプリは外部の方（山川さん）が作成したもので、白石さん側が構築・運用しています。最大20台のPCへLAN経由で同時展開し、USBでの1台ずつのクローニング（20〜30分/台）を10〜15分/台にすることを目標にしたシステムです。

## 3段階構成

| フォルダ | 段階 | 役割 |
|---|---|---|
| [stage1-monitor](stage1-monitor/) | 第1段階: 監視 | Server A/BのFOG APIからHost・Task・Multicast・Inventory・Image状態を読み、対象PC（PC01〜PC20）の展開進捗をWeb画面に一覧表示する監視専用アプリ。Image割当やDeploy発行はしない。Windows側PnPチェック結果をトークン認証APIで受け取り、Host ID／Serial／MACで展開回と照合して問題デバイスを表示する |
| [stage2-image-driver](stage2-image-driver/) | 第2段階: Image判定・ドライバー補完 | FOG Inventoryのメーカー・型番を対応表 `machine_image_map.csv` と完全一致照合してImage候補を判定。0件・複数件は停止し、人が承認したPCだけにFOG APIでImage割当とDeployを発行（確認トークン・DRY_RUN・監査ログ付き）。展開後はPnP問題コード28を検知した場合のみ、事前承認済みINFをZIP取得して `pnputil` で適用する |
| [stage3-master](stage3-master/) | 第3段階: マスター更新 | マスターイメージ更新ワークフローを状態遷移で厳格管理（下書き→Precheck→Capture→承認→Server B複製→B検証→公開）。Sysprep `/generalize` 必須、Capture完了はTask履歴とハッシュで照合、複製は再Capture／rsyncの2方式。DRY-RUN既定で、各危険操作に確認文字が必要 |

Server Aがマスターイメージの正、Server Bが配信用レプリカです。

## ドキュメント

- [README_はじめに.txt](README_はじめに.txt): システム全体像と読み方
- [README_利用ガイド.txt](README_利用ガイド.txt): Pythonアプリの利用ガイド
- [シーケンス図.md](シーケンス図.md): 処理シーケンス図
- 各段階フォルダ内の `README.md`、`*.env.example`（設定雛形）、`install.sh`、systemdユニット、テスト（`tests/`）

## 使い方の概要

1. FOGサーバー（Server A/B）を構築し、各段階の `*.env.example` を元に環境変数（FOG URL、API Token、User Token等）を設定する
2. `install.sh` でPythonアプリを配置し、systemdサービスとして起動する（Python標準ライブラリのみ、外部パッケージ不要）
3. Windows側はPrecheck／PnPチェック／ドライバー補完のPowerShellをタスク登録する
4. LIVE運用はリバースプロキシ認証＋管理LAN制限が前提。まずDRY-RUNで計画と検証を確認してから実行する

## 注意

- ClonezillaのZIP、ISO／イメージ、設計・手順書のPDF／Word、見積・作業実績などの資料は登録していません（コードとテキストドキュメントのみ）
- stage1の `app.py` は、完成版フォルダ直下にあった新しい版（Windows自動PostCheckの本人性判定を修正したもの、2026-10-23）を採用しています
- 設定雛形やREADMEに含まれるプライベートIPは想定アドレスの例です。認証情報の実値は含まれていません

## Surface Go 2 のPXE起動停止レポート

- [FOG_SurfaceGo2_boot_report.md](FOG_SurfaceGo2_boot_report.md): Surface Go 2がFOGのPXE起動で `init.xz...ok` の直後（EFI stub表示）で固まる問題の調査記録（2026-11-19）。社内IP・MACアドレスの具体値は伏せ字にしています。
  - 原因仮説: カーネルを3種類替えても同じ位置で止まるため、カーネルの版ではなく、iPXEがbzImageをEFIアプリ（EFI stub）として起動する経路とSurface Go 2のUEFIの相性が疑われます（未検証）。
  - 検証済みの回避策: 同じbzImage/init.xzをVentoy USBのGRUB（`linux`/`initrd`）から起動するとFOSが最後まで起動し、Captureも実行できました。手順と `ventoy_grub.cfg` の最終形、`boot.php` 出力からの変換規則がレポートにあります。
  - 未解決: 停止の内部原因、Kea DHCPで `snp.efi` に切り替える効果、UEFI更新の効果、`has_usb_nic=1` の効果の切り分け、64GBモデルへのDeployなど。
