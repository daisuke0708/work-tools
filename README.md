# work-tools

業務効率化のために作成したツールの保管庫です。ツールごとにフォルダを分け、各フォルダのREADMEに「何をするツールか」「できること」「使い方」をまとめています。

## ツール一覧

| フォルダ | ツール | 概要 |
|---|---|---|
| [shukka-tool](shukka-tool/) | 出荷連絡ジェネレーター | kintoneの出荷・サポート案件から納品内訳・付属品・住所・納品日を自動で埋め、納品書PDFと佐川の送り状番号を取り込んでChatworkへ出荷連絡を送る。自社ECの注文CSVから佐川取込CSVも作成する |
| [shukka-mae-check](shukka-mae-check/) | 出荷前チェック | 案件条件をGitHub（pc-cases）に登録し、検査USBで対象PCのCPU・メモリ・SSD・OS・Office等を照合判定する。ノート版／デスクトップ版、kintone案件管理からの取り込み、旧・起動USB版の記録を含む |

| [kensa](kensa/) | 検査ツール | 起動USBで中古PCを検査し、検査表を印刷する。EC・業販・第一工場・デスクトップなど用途別イメージ、SMART読み取り、時刻補正、統合印刷スクリプトを含む |

| [pc-progress-manager](pc-progress-manager/) | PC納品進捗管理 | 第一工場（EC依頼の送信）と第二工場（案件・在庫・不足品管理）のローカルWebアプリ。GAS経由でスプレッドシートを共有して連携する |
| [inventory](inventory/) | 在庫管理ダッシュボード | 第一／第二工場の在庫・EC依頼を管理する単体HTML。楽天・Yahoo!注文CSVの引き当て、スプレッドシート同期付き |

| [auction-tool](auction-tool/) | オークション入札アプリ | 入札資料Excelから条件抽出・入札額入力を行い、入札シートと仕入管理シートを出力。入荷スケジュール連携Apps Script付き |
| [serial-record](serial-record/) | シリアル記録 | 対象PCのシリアル番号を自動取得し、案件ごとに記録してスプレッドシートへ集約する |
| [windows11-deploy](windows11-deploy/) | Windows11 OS自動展開システム | FOG基盤のイメージ展開を、監視／Image判定・ドライバー補完／マスター更新の3段階Pythonアプリで安全に運用する |
| [sheets-scripts](sheets-scripts/) | スプレッドシート用スクリプト | 関数セル保護Apps Script（書き換えられた関数を自動復元）とNode.js検証テスト |

| [status-check](status-check/) | 状態チェック | 案件設定なしでPC単体の状態（CPU・メモリ・SSD・カメラ・ライセンス等）を白／黄／赤判定するWindows版ツール |
| [test-env](test-env/) | テスト環境 自動構築スクリプト | Debian 13主対象。基本ツール・SSH鍵・Xfce+RDP・ファイアウォール・uv/mise/Node・rootless Docker・KVM・Claude Code・Serena・ponytail・作業テンプレートを質問に答えるだけで構築する |
| [rfid](rfid/) | RFID・工程管理（設計案・未実装） | 筐体ごとに型番・検査結果・工程・在庫場所・状態をタグ読み取りで記録する設計案と、①USB検査+サーバーOS→②在庫システム→③RFIDの3か月計画 |
| [updater](updater/) | work-tools自動更新 | 初回セットアップ1回で、以降はログオン時＋毎日8時に画面なしでGitHubから最新版を取得し、PC上の既存ツールへ自動反映。作業者は何もしなくてよい |

## 資料

- [docs/handover-2026-12-18.md](docs/handover-2026-12-18.md) … 全ツールの仕様・経緯・未確認点をまとめた引き継ぎ資料（2026-12-18、社内IPは伏せ字）
- [docs/全体像と理解メモ.md](docs/全体像と理解メモ.md) … 事業と現場の流れ・道具4系統・人物と役割・白石さんの回答と方針を整理したメモ（2026-11-27、Claudeによる整理。末尾は途中で切れた状態で保存）
- [docs/README.md](docs/README.md) … 資料一覧と全体像メモの要点

## 運用ルール

- 認証情報（トークン・パスワード）を含む設定ファイルは登録しない。雛形（config.example.json）のみ置く
- 顧客データ・注文データ・生成物（PDF、CSV、キャッシュ）は登録しない
- 内容がほぼ同じツールは1つにまとめ、重複フォルダを作らない
- 新しいツールを作ったら、フォルダとREADMEを追加してこの一覧にも載せる
