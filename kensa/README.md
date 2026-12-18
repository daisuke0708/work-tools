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
