# kensa（検査ツール）

中古PCの入荷・出荷検査を、対象PCをUSBから起動して行う検査ツールです。Windowsを起動せずにハードウェアを直接確認し、検査結果を検査表としてネットワークプリンタへ印刷します。

## できること

- 検査USB（.imgをRufusのDDモードで書き込み）から起動して検査する
- CPU・メモリ・SSD/HDD（SMART使用時間と健康状態）・カメラ・マイク・光学ドライブ・Wi-Fi・バッテリー等の確認
- 各項目で良／不良／無し（非搭載）を判定し、不良メモをローマ字入力＋SKK変換で記録できる
- 検査表（A4／A6）をネットワークプリンタへ印刷する（PCL／LPD／raw／IPP対応、printer.txtで宛先・形式・用紙を設定）
- LAN接続時にNTP等で本体時計を補正する
- 終了時にIPをルーターへ返却して自動で電源OFFする

## 版（イメージ）の違い

用途・工場・チャネルごとに、プリンタ設定と検査表レイアウトが違うイメージを使い分けます。本体は完成品の起動イメージ（.img、約550〜760MB）で、容量のためこのリポジトリには登録していません。デスクトップの `kensa検査ツール` フォルダにあります。

| イメージ | 用途 | 印刷 |
|---|---|---|
| kensa-ec0-ricoh.img | EC-0 | RICOH SP2300L / A4 |
| kensa-ec1.img | EC-1 | HL-2270DW / A4 |
| kensa-ec2.img | EC-2 | HL-2270DW / A4 |
| kensa-hanbai.img | 業販（入荷時検査のみ） | A6縦 |
| kensa-koujou.img | 第一工場 | RICOH（PCL）/ A4 |
| kensa-dt.img / kensa-dt-nopk.img | デスクトップ用（PK有／無） | A4 |
| kensa-shukka.img | 出荷前チェック | [shukka-mae-check](../shukka-mae-check/) 参照 |

デスクトップ上の `kensaEC0` `kensaEC1` `kensaEC2` `kensa第一` `業販kensa` フォルダは、各イメージの配布用コピー（と分割ファイル `_upd/`）で、`kensa検査ツール` が原本置き場です。`kensa第一DT` は空フォルダでした。

## このフォルダの中身

- `デスクトップ検査ツール_操作マニュアル.md` … 第一工場デスクトップ用（kensa-dt）2026年11月版の操作マニュアル（テキスト版。下記「デスクトップ版（kensa-dt）操作マニュアル」参照）
- `お読みください.txt` … イメージ一覧と更新履歴（原本）
- `src/kensa-print.sh` … 統合印刷スクリプト（CUPSキュー作成、HTML→PDF変換、印刷完了の検証まで）
- `src/kensa-smart.sh` … 内蔵ディスクのSMART読み取り（使用時間は複数回読んで多数決）
- `src/kensa-netdate.sh` … NTP／HTTP Dateによる時刻補正

本体プログラム（C製バイナリ `kensa-bin`）とイメージ生成の作業ファイルは、バイナリ・生成物のため登録していません。検査表テンプレートは `templates/` に登録しています（dt_pkari_v2.htm／dt_nopk.htm）。Windows版の状態チェックは別フォルダ `../status-check/` にあります。

## 使い方

1. 用途に合う .img を Rufus（DDモード）でUSBに書き込む
2. 対象PCをそのUSBから起動し、画面の案内に従って検査する
3. 結果画面から検査表を印刷し、終了すると自動で電源が切れる

印刷先を変える場合は、USBのKENSA-CFGパーティションにある `printer.txt`（IP／TYPE／PAGE）を編集します。

### 印刷失敗（gutenprint Input/output error）への対策（2026-12-21）

RICOH SP2300L（10.42.1.241）で、gutenprintドライバ実行が `Input/output error` になり、続くIPP（everywhere）フォールバックも「Printer does not support required IPP attributes」で失敗して印刷できない事例があり、`src/kensa-print.sh` に対策を追加しました。SP2300LはPCL専用機のため、IPPフォールバックは効きません。

- 従来どおりgutenprintでPPD生成を試し（1回だけ再試行、PPD形式の検証付き）、成功すれば従来のPRNキューで印刷します（既存の動作は変更なし）。
- 失敗した場合は、イメージ内の既存キュー（例: SP2300L、PPDあり）を再利用し、宛先IPを `printer.txt` のIPへ付け替えます。既存キューが複数あってIPが一致しない場合は誤再利用しません。
- それでもだめなら、USBのKENSA-CFG等に置いた `prn.ppd`、CUPS同梱の汎用PCLドライバ、IPP、rawの順に試します。rawしか作れない場合はPDFをそのまま送らず、GhostscriptでPCLへ変換して送ります。
- 到達確認はping1回で諦めず再試行し、pingが通らなくても印刷ポート（9100等）へTCP接続できれば印刷を続けます。

モックテスト9件（既存キュー再利用／汎用PCL／raw変換／gutenprint成功時の従来動作／ping失敗・TCP成功／到達不可／IPP版／複数キュー誤再利用防止／同梱PPD）で確認済みです。実機（USBイメージ）への組み込みと実プリンターでの確認は未実施です。

### Secure Bootで起動できない場合（2026-12-25確認）

dynabook G83（Core i5第12世代）で、2026-12-15版 `kensa-ec0-ricoh.img` を焼き直したUSBがSecure Bootオンで弾かれ、オフでは起動できる事例を確認しました。

- ESPの `\EFI\BOOT\BOOTX64.EFI` はUbuntu shim 15.8-0ubuntu1（Microsoft Corporation UEFI CA 2011署名、SBAT shim,4）、`GRUBX64.EFI` はGRUB 2.12-1ubuntu7.3（Canonical署名、SBAT grub,5）、`MMX64.EFI` はCanonical署名で、配置と署名チェーンは一致しています。
- Ubuntu公式の最新 `shim-signed` は1.59+15.8-0ubuntu2（2024-10-02）で、署名は2011年CAのみです。2011年CA＋2023年CAの二重署名版も、2023年CAのみの版も、2026-12-25時点ではUbuntu公式配布にありません（パッケージ内の `shimx64.efi.dualsigned` はCanonical＋Microsoftの二重署名で、2023年CA署名ではありません）。
- dynabook G83系では、BIOSのSecure Boot設定で「3rd Party CA」が既定で無効になっている機体があり、その場合はMicrosoft第三者CA署名のshim自体がファームウェアに拒否されます。shimを差し替えても直らないため、まずBIOSで Secure Boot → 3rd Party CA を Enabled にして、Secure Bootオンのまま起動できるか確認してください。
- 2023年CAのみ署名のshimが今後出ても、dbにMicrosoft UEFI CA 2023がない古い機体では起動できません。移行時は二重署名版の有無を署名実物で確認してから差し替えます。
- カーネル `/live/vmlinuz` の署名は未確認です。3rd Party CA有効化後もGRUB画面で止まる場合は、カーネル署名の確認が次の切り分けになります。

## 引き継ぎ資料からの補足（2026-12-18）

全体像は [docs/handover-2026-12-18.md](../docs/handover-2026-12-18.md) の項目5を参照。

- 操作キー: Alt+P（合格）/ Alt+F（不合格）/ Alt+M（不良メモ）/ Alt+E（終了。IPを返却して自動電源OFF）/ Alt+W（タッチパッド・音声の再初期化）。検査者は結果画面で Alt+英字 で選ぶ（使用不可キー: B R E W N P G）。
- USB内 `KENSA-CFG` の設定ファイル: `wifi.txt`（SSID / PSK）、`printer.txt`（TYPE / IP / PAGE）、`names.txt`（検査者リスト）、`net.txt`（固定IP用。任意）。固定IPは同時に使うUSBごとに変え、DHCP配布範囲の外にすること。
- IP返却は Alt+E で終了したときだけ有効。電源を切る・USBを抜くと返却されない。2026-10-29に終了動作を「返却後に再起動」から「返却後に自動電源OFF」へ変更（電源OFFできない機種は再起動にフォールバック）。
- マイクは半自動判定（声2連続で合格、5秒無反応なら「搭載（Linux検知不可）」を記録）。
- 版を6つに分けた理由: 検査表ごとにプリンターを1台ずつ割り当てており、Linux上でのプリンター選択は工数が増えるため。`printer.txt` の手作業変更はミスと手間が増えるので専用イメージで運用する。
- Secure Boot対応は全版に反映済みとされているが、実機での確認結果は未確認。現行イメージのMD5も未計算（資料間で値が違うため、更新日時と実機検証で判断している）。
- 資料の版ずれに注意: 総合インデックス（自分マニュアル）は古く、プリンター割当が現行と違う。最新は `お読みください.txt`（2026-10-29更新）側。
- 未実装: 検査結果のデータ送信、RFIDタグ読み取り、起動画面の版番号表示。PXE起動は一部機種で動作確認済みとされるが、解決方法の記録はない（未確認）。
- kensa-dt（デスクトップ版）はBIOSのRAID→AHCI切替を自動で行う。`kensa-dt-nopk` との違いは未確定（PK確認なし版と推測）。
- kensa-shukka（出荷前チェック・消去）は検査ツールとは別USBで、誤消去防止に4桁コード入力が必須。詳細は [shukka-mae-check/legacy-usb](../shukka-mae-check/legacy-usb/) を参照。

## デスクトップ版（kensa-dt）操作マニュアル

第一工場デスクトップ用（kensa-dt）2026年11月版の操作マニュアル全文は [デスクトップ検査ツール_操作マニュアル.md](デスクトップ検査ツール_操作マニュアル.md) にあります（PDF版はチャットで配布済みで、本文はそのテキスト版）。要点:

- USB起動式で、CPU・メモリ・ストレージ・SMART等を自動取得し、検査表を自動でプリンターに印刷する。
- Secure Boot対応済み（署名済みブートローダー shim）。BIOSでSecure Bootをオフにしなくても起動でき、MOK登録画面も出ない。
- 起動直後に自動処理: ① BIOSのSATAモードをAHCIへ変更（対応機のみ）／② RAID・VMD（Intel RST）のNVMeを読めるようドライバ読み込み＋再スキャン／③ キーボードエラーOFF設定（対応機のみ）。Dell（OptiPlex）／HP（ProDesk）／Lenovo等は自動対応、富士通ESPRIMO等は非対応でBIOS手動設定＋手書き。AHCI化はOS導入前に行えばよく、検査自体はRAIDのままでも可能。
- 手動検査は4項目: スピーカー／イヤホン（非搭載は Alt+N）／光学ドライブ／USBポート。結果画面では Alt+英字で検査者選択、Alt+Pで印刷、Alt+Bでやり直し、Alt+Eで印刷して終了（IP返却→電源OFF）。
- SMART判定基準: 異常＝総合ヘルスNG／回復不能セクタ／NVMe重大警告／FAILING_NOW。注意＝代替処理済み・保留セクタあり／NVMe使用率90%以上／SSD寿命残10%以下。正常＝上記に該当しない。
