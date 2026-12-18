# テスト環境 自動構築スクリプト（setup-test-env.sh）

使っていないPCに、Debian 13（主対象。Debian 12 / Ubuntu 22.04・24.04 でも可）とClaude Codeを使った開発・検証用のテスト環境を、質問に答えるだけで構築するスクリプトです。

作者はClaudeです（プロジェクト「白石」の `claude/` 配下で作成、v1.2、2026-12-02）。

## できること

- 基本ツールの導入（git、tmux、ripgrep、jq など）とタイムゾーン設定（Asia/Tokyo）
- 自動セキュリティ更新（unattended-upgrades）
- SSH鍵ログインの任意設定（パスワードログインの停止は、鍵登録済みの場合のみ質問）
- Xfce + RDP（xrdp、Firefox含む）
- ファイアウォール（ufw。LAN内からのSSH/RDPだけ許可）
- uv + mise + Node（LTS）
- rootless Docker（hello-worldで動作確認まで）
- KVM（qemu-kvm、libvirt）
- Claude Codeの導入
- Git設定とGitHub用SSH鍵の作成
- Serena（MCP）の導入と登録
- ponytail（プラグイン、配布元は DietrichGebert/ponytail）の導入
- 作業テンプレート（`~/work/_template` にCLAUDE.md、PLAN.md、TASKS.md、エージェント定義）の作成
- 最後に状態確認（`--verify` と同じチェック）を表示

## 使い方

1. このファイルをUbuntu / Debianに置く（例: `~/setup-test-env.sh`）
   - Debianはsudoが入っていないことがあります。その場合、実行時に入れ方を表示します
2. `chmod +x setup-test-env.sh`
3. `./setup-test-env.sh` を普通のユーザー（sudo可）で実行する。rootでは実行しない

オプション:

- `--yes` … 質問をすべて既定値で進める。環境変数で事前に値を渡せる（例: `LAN_CIDR=192.168.1.0/24 GIT_NAME="Taro" GIT_EMAIL="t@example.com" ./setup-test-env.sh --yes`）
- `--force` … 実行済みの手順も、もう一度実行する
- `--verify` … インストールせず、状態の確認だけ行う
- `--help` … 説明を表示する

ログは `~/.test-env-setup/setup.log`、手順ごとの完了印は `~/.test-env-setup/done.<手順>` に残ります。

## 注意点

- 何度実行しても安全です。実行済みの手順は飛ばされ、失敗した手順があっても続きを進めて最後に一覧表示します
- **Debian 13での通し実行は、実機で未確認です。** 最初は検証用PCまたは仮想マシンで試してください
- GitHub用の鍵はパスフレーズなしで作るため、**Deploy keyは対象リポジトリ1つだけに登録**してください
- VPN（Tailscale等）は使わず、LAN内のみ・ポート開放なしの構成です
- 最後に人の作業が残ります: 再起動、Claude Codeへのログイン、GitHubへのDeploy key登録
- SSHのパスワードログイン停止は、`authorized_keys` が空の場合は行いません（鍵を登録後に再実行）

手動構築の手順書は [テスト環境_構築手順書.md](テスト環境_構築手順書.md) を参照してください（OSインストールから運用ルールまで）。
