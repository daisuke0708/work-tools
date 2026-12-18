#!/usr/bin/env bash
# =============================================================================
# setup-test-env.sh  —  テスト環境 自動構築スクリプト (Debian 13 を主対象。Debian 12 / Ubuntu 22.04・24.04 でも可)
#
# できること(すべて「テスト環境_構築手順書.md」と同じ内容):
#   基本ツール / SSH 鍵ログイン(任意) / 自動セキュリティ更新 / Xfce + RDP /
#   ファイアウォール(LAN だけ許可) / uv + mise + Node / rootless Docker /
#   KVM / Claude Code / GitHub 用鍵 / Serena / ponytail / 作業テンプレート
#
# 使い方:
#   1. このファイルを Ubuntu / Debian に置く(例: ~/setup-test-env.sh)
#      ※ Debian は sudo が入っていないことがあります(その場合、実行時に入れ方を表示します)
#   2. chmod +x setup-test-env.sh
#   3. ./setup-test-env.sh            ← 普通のユーザー(sudo 可)で実行。root では実行しない
#
# オプション:
#   --yes      質問をすべて既定値で進める(環境変数で事前に値を渡せる)
#   --force    実行済みの手順も、もう一度実行する
#   --verify   インストールせず、状態の確認だけ行う
#   --help     この説明を表示する
#
# 事前に値を渡す例(質問を省略できる):
#   LAN_CIDR=192.168.1.0/24 GIT_NAME="Taro" GIT_EMAIL="t@example.com" ./setup-test-env.sh --yes
#
# 何度実行しても安全(実行済みの手順は飛ばす)。ログ: ~/.test-env-setup/setup.log
# =============================================================================
set -Eeuo pipefail

SCRIPT_VERSION="1.2 (2026-12-02)"
STATE_DIR="${HOME}/.test-env-setup"
LOG="${STATE_DIR}/setup.log"
WORK_DIR="${HOME}/work"
mkdir -p "$STATE_DIR"
: >>"$LOG"

export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a
export PATH="$HOME/.local/bin:$HOME/.local/share/mise/shims:$PATH"

# ---------------------------------------------------------------- 表示まわり
if [[ -t 1 ]]; then
  C_RED=$'\033[31m'; C_GRN=$'\033[32m'; C_YEL=$'\033[33m'; C_BLU=$'\033[36m'; C_OFF=$'\033[0m'
else
  C_RED=""; C_GRN=""; C_YEL=""; C_BLU=""; C_OFF=""
fi
info() { printf '%s\n' "${C_BLU}[情報]${C_OFF} $*"; }
ok()   { printf '%s\n' "${C_GRN}[完了]${C_OFF} $*"; }
warn() { printf '%s\n' "${C_YEL}[注意]${C_OFF} $*" >&2; }
err()  { printf '%s\n' "${C_RED}[失敗]${C_OFF} $*" >&2; }
title() { printf '\n%s\n' "${C_BLU}==== $* ====${C_OFF}"; }

# ---------------------------------------------------------------- 引数
ASSUME_YES=0
FORCE=0
VERIFY_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --yes|-y)  ASSUME_YES=1 ;;
    --force)   FORCE=1 ;;
    --verify)  VERIFY_ONLY=1 ;;
    --help|-h) sed -n '2,26p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) err "不明なオプション: $arg"; exit 2 ;;
  esac
done

# ---------------------------------------------------------------- 共通関数
# 出力をログに残して実行する。失敗したらログの末尾を表示する。
run() {
  if "$@" >>"$LOG" 2>&1; then
    return 0
  else
    local rc=$?
    err "コマンドが失敗しました: $*"
    tail -n 15 "$LOG" >&2 || true
    return "$rc"
  fi
}

apt_install() {
  run sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get install -y -qq "$@"
}

# ファイルに 1 行だけ追記する(すでにあれば何もしない)
add_line_once() {
  local file="$1" line="$2"
  touch "$file"
  grep -qxF -- "$line" "$file" || printf '%s\n' "$line" >>"$file"
}

have() { command -v "$1" >/dev/null 2>&1; }

# 質問: ask 変数名 "説明" "既定値"
ask() {
  local var="$1" prompt="$2" default="$3" current reply
  current="${!var:-$default}"
  if [[ "$ASSUME_YES" == 1 || ! -t 0 ]]; then
    printf -v "$var" '%s' "$current"
    return 0
  fi
  read -r -p "${prompt} [${current}]: " reply || reply=""
  printf -v "$var" '%s' "${reply:-$current}"
}

# はい/いいえ: ask_yn 変数名 "説明" 既定(1=はい,0=いいえ)  → 変数に 1 か 0 を入れる
ask_yn() {
  local var="$1" prompt="$2" default="$3" current reply hint
  current="${!var:-$default}"
  [[ "$current" == "Y" || "$current" == "y" || "$current" == "yes" ]] && current=1
  [[ "$current" == "N" || "$current" == "n" || "$current" == "no" ]] && current=0
  if [[ "$ASSUME_YES" == 1 || ! -t 0 ]]; then
    printf -v "$var" '%s' "$current"
    return 0
  fi
  hint="Y/n"; [[ "$current" == "0" ]] && hint="y/N"
  read -r -p "${prompt} [${hint}]: " reply || reply=""
  case "${reply,,}" in
    y|yes) printf -v "$var" '%s' 1 ;;
    n|no)  printf -v "$var" '%s' 0 ;;
    *)     printf -v "$var" '%s' "$current" ;;
  esac
}

detect_lan_cidr() {
  local dev addr
  dev="$(ip -4 route show default 2>/dev/null | awk '/default/ {print $5; exit}')"
  [[ -n "$dev" ]] || return 0
  addr="$(ip -4 -o addr show dev "$dev" scope global 2>/dev/null | awk '{print $4; exit}')"
  [[ -n "$addr" ]] || return 0
  python3 -c 'import ipaddress,sys; print(ipaddress.ip_interface(sys.argv[1]).network)' "$addr" 2>/dev/null || true
}

# ---------------------------------------------------------------- 確認モード
verify() {
  title "状態の確認"
  local ng=0
  chk() { # chk "表示名" コマンド...
    local name="$1"; shift
    if "$@" >/dev/null 2>&1; then printf '  %s %s\n' "${C_GRN}OK${C_OFF}" "$name"
    else printf '  %s %s\n' "${C_RED}NG${C_OFF}" "$name"; ng=$((ng+1)); fi
  }
  chk "git"                         have git
  chk "tmux"                        have tmux
  chk "uv"                          have uv
  chk "mise"                        have mise
  chk "node (mise 経由)"            bash -c 'mise exec -- node --version'
  chk "claude"                      have claude
  chk "claude が起動できる"          bash -c 'claude --version'
  chk "serena"                      have serena
  chk "serena が MCP に登録済み"    bash -c 'claude mcp list 2>/dev/null | grep -qi serena'
  chk "ponytail が導入済み"         bash -c 'claude plugin list 2>/dev/null | grep -qi ponytail'
  chk "ufw が有効"                  bash -c 'sudo ufw status | grep -q "Status: active"'
  chk "xrdp が起動中"               systemctl is-active --quiet xrdp
  chk "rootless Docker が起動中"    bash -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user is-active --quiet docker'
  chk "KVM が使える"                bash -c 'test -e /dev/kvm'
  chk "GitHub 用の鍵がある"         test -f "$HOME/.ssh/id_ed25519_github"
  chk "作業テンプレートがある"      test -f "$WORK_DIR/_template/CLAUDE.md"
  echo
  if [[ "$ng" -eq 0 ]]; then ok "すべて OK です"; else warn "NG が ${ng} 件あります(インストールしなかった項目や、再ログインが必要な項目を含みます)"; fi
}

if [[ "$VERIFY_ONLY" == 1 ]]; then
  verify
  exit 0
fi

# ---------------------------------------------------------------- 事前チェック
title "テスト環境 自動構築スクリプト ${SCRIPT_VERSION}"

if [[ "$(id -u)" -eq 0 ]]; then
  err "root では実行しないでください。普通のユーザー(sudo 可)で実行します。"
  exit 1
fi
if ! have sudo; then
  err "sudo が見つかりません(Debian では標準で入っていないことがあります)。次の手順で入れてから、もう一度実行してください:"
  echo "    su -                                  # root のパスワードで切り替え"
  echo "    apt update && apt install -y sudo"
  echo "    usermod -aG sudo ${USER}"
  echo "    exit                                  # その後、いったんログアウトして入り直す"
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
if [[ "${ID:-}" != "ubuntu" && "${ID:-}" != "debian" ]]; then
  warn "Ubuntu / Debian 以外です(${PRETTY_NAME:-不明})。動かない手順があるかもしれません。"
elif [[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" != "24.04" && "${VERSION_ID:-}" != "22.04" ]]; then
  warn "想定している対象は Ubuntu 22.04 / 24.04 です(今回: ${PRETTY_NAME:-不明})。"
elif [[ "${ID:-}" == "debian" && "${VERSION_ID:-}" != "12" && "${VERSION_ID:-}" != "13" ]]; then
  warn "想定している対象は Debian 12 / 13 です(今回: ${PRETTY_NAME:-不明})。"
fi
info "OS: ${PRETTY_NAME:-不明} / ユーザー: ${USER}"

info "sudo のパスワードを確認します"
sudo -v
# 長い処理の間、sudo の認証が切れないようにする
( while true; do sudo -n true 2>/dev/null; sleep 50; kill -0 "$$" 2>/dev/null || exit 0; done ) &
SUDO_KEEPALIVE_PID=$!
trap 'kill "$SUDO_KEEPALIVE_PID" 2>/dev/null || true' EXIT

if ! have curl; then
  info "curl を入れます"
  sudo env DEBIAN_FRONTEND=noninteractive apt-get update -qq >>"$LOG" 2>&1
  sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl >>"$LOG" 2>&1
fi
info "インターネット接続を確認します"
if ! curl -fsS --max-time 10 -o /dev/null https://claude.ai/install.sh; then
  err "claude.ai に接続できません。ネットワークを確認してください。"
  exit 1
fi

# ---------------------------------------------------------------- 質問
title "設定の確認"
DETECTED_CIDR="$(detect_lan_cidr || true)"

ask LAN_CIDR  "LAN のアドレス帯(SSH / RDP を許可する範囲)" "${DETECTED_CIDR:-192.168.1.0/24}"
ask GIT_NAME  "Git のユーザー名" "$(git config --global user.name 2>/dev/null || echo "$USER")"
ask GIT_EMAIL "Git のメールアドレス" "$(git config --global user.email 2>/dev/null || echo "${USER}@localhost")"
ask_yn DO_GUI      "Xfce + RDP(リモートデスクトップ)を入れますか" 1
ask_yn DO_DOCKER   "rootless Docker を入れますか" 1
ask_yn DO_KVM      "KVM(仮想マシン検証)を入れますか" 1
ask_yn DO_SERENA   "Serena(トークン節約 MCP)を入れますか" 1
ask_yn DO_PONYTAIL "ponytail(プラグイン)を入れますか" 1
ask_yn DO_GHKEY    "GitHub 用の SSH 鍵を作りますか" 1

DO_SSH_HARDEN=0
if [[ -s "$HOME/.ssh/authorized_keys" ]]; then
  ask_yn DO_SSH_HARDEN "SSH のパスワードログインを止めますか(鍵ログインが確認できている場合のみ Y)" 0
else
  info "authorized_keys が空のため、SSH のパスワードログイン停止は行いません(鍵を登録後に再実行してください)"
fi

echo
echo "  LAN のアドレス帯 : ${LAN_CIDR}"
echo "  Git              : ${GIT_NAME} <${GIT_EMAIL}>"
echo "  GUI/RDP=${DO_GUI}  Docker=${DO_DOCKER}  KVM=${DO_KVM}  Serena=${DO_SERENA}  ponytail=${DO_PONYTAIL}  GitHub 鍵=${DO_GHKEY}  SSH パスワード停止=${DO_SSH_HARDEN}"
if [[ "$ASSUME_YES" != 1 && -t 0 ]]; then
  read -r -p "この内容で構築を始めます。よろしいですか [Y/n]: " go || go=""
  case "${go,,}" in n|no) info "中止しました"; exit 0 ;; esac
fi

# ---------------------------------------------------------------- 各手順
step_base_packages() {
  info "パッケージ一覧を更新して、基本ツールを入れます(数分かかります)"
  run sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get update -qq
  run sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get upgrade -y -qq
  apt_install git curl wget gnupg ca-certificates build-essential tmux htop jq \
    ripgrep fd-find unzip ufw unattended-upgrades rsync python3 openssh-server
}

step_timezone() {
  run sudo timedatectl set-timezone Asia/Tokyo
}

step_auto_updates() {
  echo "unattended-upgrades unattended-upgrades/enable_auto_updates boolean true" | sudo debconf-set-selections
  run sudo dpkg-reconfigure -f noninteractive unattended-upgrades
}

step_ssh_hardening() {
  if [[ "$DO_SSH_HARDEN" != 1 ]]; then info "SSH のパスワードログイン停止: スキップ"; return 10; fi
  local conf=/etc/ssh/sshd_config.d/00-test-env.conf
  # sshd は「最初に出てきた値」が有効になるので、00- で先に読ませる
  printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' | sudo tee "$conf" >/dev/null
  if sudo sshd -t; then
    run sudo systemctl restart ssh
    ok "SSH のパスワードログインを停止しました(別のウィンドウで鍵ログインできることを必ず確認してください)"
  else
    sudo rm -f "$conf"
    err "sshd の設定に問題があったため、変更を取り消しました"
    return 1
  fi
}

step_gui() {
  if [[ "$DO_GUI" != 1 ]]; then info "GUI/RDP: スキップ"; return 10; fi
  # すでにデスクトップ環境で使っている PC では、起動設定(画面の自動起動)を変えない
  local was_graphical=0
  if [[ "$(systemctl get-default 2>/dev/null)" == "graphical.target" ]] && systemctl is-active --quiet display-manager 2>/dev/null; then
    was_graphical=1
  fi
  info "Xfce と xrdp を入れます(数分かかります)"
  apt_install xfce4 xfce4-terminal dbus-x11 xrdp
  # Debian は firefox-esr、Ubuntu は firefox
  local ff=firefox
  apt-cache show firefox-esr >/dev/null 2>&1 && ff=firefox-esr
  apt_install "$ff" || warn "Firefox の導入に失敗しました(後で手動で入れてください)"
  if [[ "$was_graphical" == 1 ]]; then
    info "すでにデスクトップ環境が動いているため、画面の起動設定は変更しません"
  else
    # ローカル画面は自動起動させない(コンソールはテキストのまま。RDP は別に動く)
    run sudo systemctl set-default multi-user.target
  fi
  echo "xfce4-session" >"$HOME/.xsession"
  run sudo adduser xrdp ssl-cert
  run sudo systemctl enable --now xrdp
}

step_firewall() {
  if [[ -z "$LAN_CIDR" ]]; then warn "LAN のアドレス帯が空のため、ファイアウォールの設定をスキップします"; return 10; fi
  info "ファイアウォールを設定します(LAN ${LAN_CIDR} からの SSH と RDP だけ許可)"
  run sudo ufw default deny incoming
  run sudo ufw default allow outgoing
  run sudo ufw allow from "$LAN_CIDR" to any port 22 proto tcp
  if [[ "$DO_GUI" == 1 ]]; then
    run sudo ufw allow from "$LAN_CIDR" to any port 3389 proto tcp
  fi
  # いま SSH で入っている場合、自分の接続元も許可して締め出しを防ぐ
  if [[ -n "${SSH_CLIENT:-}" ]]; then
    local client_ip="${SSH_CLIENT%% *}"
    run sudo ufw allow from "$client_ip" to any port 22 proto tcp
    info "現在の SSH 接続元 ${client_ip} も許可しました(不要なら後で 'sudo ufw delete' で削除)"
  fi
  run sudo ufw --force enable
}

step_dev_tools() {
  info "uv / mise / Node を入れます"
  if ! have uv; then
    run bash -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
  fi
  if ! have mise; then
    run bash -c 'curl -fsSL https://mise.run | sh'
  fi
  add_line_once "$HOME/.bashrc" 'export PATH="$HOME/.local/bin:$PATH"'
  add_line_once "$HOME/.bashrc" 'eval "$($HOME/.local/bin/mise activate bash)"'
  run "$HOME/.local/bin/mise" use -g node@lts
  info "Node: $("$HOME/.local/bin/mise" exec -- node --version 2>/dev/null || echo '確認できませんでした')"
}

step_docker() {
  if [[ "$DO_DOCKER" != 1 ]]; then info "Docker: スキップ"; return 10; fi
  info "rootless Docker を入れます(数分かかります)"
  if ! have docker; then
    run bash -c 'curl -fsSL https://get.docker.com | sudo sh'
  fi
  apt_install uidmap dbus-user-session slirp4netns
  apt_install docker-ce-rootless-extras || true
  # システム全体の Docker は止める(rootless を使うため)
  sudo systemctl disable --now docker.service docker.socket >>"$LOG" 2>&1 || true
  run sudo loginctl enable-linger "$USER"

  export XDG_RUNTIME_DIR="/run/user/$(id -u)"
  export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
  local i
  for i in $(seq 1 20); do [[ -S "${XDG_RUNTIME_DIR}/bus" ]] && break; sleep 1; done
  if [[ ! -S "${XDG_RUNTIME_DIR}/bus" ]]; then
    err "ユーザーの systemd が起動していません。一度ログアウト→ログインして、再実行してください。"
    return 1
  fi
  if ! grep -q "^${USER}:" /etc/subuid; then
    run sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 "$USER"
  fi
  if ! systemctl --user is-active --quiet docker; then
    run dockerd-rootless-setuptool.sh install
    run systemctl --user enable --now docker
  fi
  add_line_once "$HOME/.bashrc" 'export DOCKER_HOST=unix:///run/user/$(id -u)/docker.sock'
  export DOCKER_HOST="unix:///run/user/$(id -u)/docker.sock"
  if docker run --rm hello-world >>"$LOG" 2>&1; then ok "Docker の動作確認(hello-world)に成功しました"
  else warn "hello-world の実行に失敗しました。ログイン後に 'docker run --rm hello-world' を試してください"; fi
}

step_kvm() {
  if [[ "$DO_KVM" != 1 ]]; then info "KVM: スキップ"; return 10; fi
  info "KVM(仮想マシン)を入れます"
  apt_install qemu-kvm libvirt-daemon-system virtinst
  run sudo usermod -aG libvirt,kvm "$USER"
  if [[ ! -e /dev/kvm ]]; then
    warn "/dev/kvm がありません。BIOS で仮想化支援(Intel VT-x / AMD-V)が無効かもしれません"
  fi
}

step_claude_code() {
  if have claude; then
    info "Claude Code は導入済みです: $(claude --version 2>/dev/null || echo '?')"
    return 0
  fi
  info "Claude Code を入れます"
  run bash -c 'curl -fsSL https://claude.ai/install.sh | bash'
  add_line_once "$HOME/.bashrc" 'export PATH="$HOME/.local/bin:$PATH"'
  # MCP の起動が遅い場合に備えて、待ち時間を長めにする(Serena 向け)
  add_line_once "$HOME/.bashrc" 'export MCP_TIMEOUT=60000'
  hash -r
  info "Claude Code: $(claude --version 2>/dev/null || echo '確認できませんでした')"
}

step_git_setup() {
  run git config --global user.name "$GIT_NAME"
  run git config --global user.email "$GIT_EMAIL"
  run git config --global init.defaultBranch main

  if [[ "$DO_GHKEY" == 1 ]]; then
    mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
    local key="$HOME/.ssh/id_ed25519_github"
    if [[ ! -f "$key" ]]; then
      run ssh-keygen -t ed25519 -N "" -C "test-env-github" -f "$key"
    fi
    local cfg="$HOME/.ssh/config"
    if ! grep -q "IdentityFile ~/.ssh/id_ed25519_github" "$cfg" 2>/dev/null; then
      {
        echo ""
        echo "Host github.com"
        echo "  IdentityFile ~/.ssh/id_ed25519_github"
        echo "  IdentitiesOnly yes"
      } >>"$cfg"
      chmod 600 "$cfg"
    fi
  fi
}

step_serena() {
  if [[ "$DO_SERENA" != 1 ]]; then info "Serena: スキップ"; return 10; fi
  if ! have claude; then err "Claude Code が無いため、Serena を登録できません"; return 1; fi
  info "Serena を入れます"
  if ! have serena; then
    run uv tool install -p 3.13 serena-agent
  fi
  # 初期化(対話が必要な場合に止まらないよう、時間を区切る)
  timeout 90 serena init </dev/null >>"$LOG" 2>&1 || warn "'serena init' が完了しませんでした(後で手動で実行してください)"
  if claude mcp list 2>/dev/null | grep -qi serena; then
    info "Serena は MCP に登録済みです"
  else
    run claude mcp add --scope user serena -- serena start-mcp-server --context claude-code --project-from-cwd
  fi
}

step_ponytail() {
  if [[ "$DO_PONYTAIL" != 1 ]]; then info "ponytail: スキップ"; return 10; fi
  if ! have claude; then err "Claude Code が無いため、ponytail を導入できません"; return 1; fi
  if claude plugin list 2>/dev/null | grep -qi ponytail; then
    info "ponytail は導入済みです"
    return 0
  fi
  info "ponytail を入れます(配布元: DietrichGebert/ponytail)"
  # ※ 画面に確認が出た場合は、内容を読んでから回答してください
  if claude plugin marketplace add DietrichGebert/ponytail && claude plugin install ponytail@ponytail; then
    ok "ponytail を導入しました(Claude Code を再起動すると有効になります)"
  else
    err "ponytail の導入に失敗しました。Claude Code の中で次の 2 つを、別々に入力してください:"
    echo "    /plugin marketplace add DietrichGebert/ponytail"
    echo "    /plugin install ponytail@ponytail"
    return 1
  fi
}

step_templates() {
  mkdir -p "$WORK_DIR/_template/.claude/agents" "$WORK_DIR/_template/reports"

  [[ -f "$WORK_DIR/_template/CLAUDE.md" ]] || cat >"$WORK_DIR/_template/CLAUDE.md" <<'EOF'
# プロジェクト方針

## 目的
(★ 何を作る・検証するか)

## 環境
- テスト環境: Linux(Ubuntu / Debian)の専用PC、LAN 内のみ。本番とは切り離されている
- Python は uv、Node は mise、コンテナは rootless Docker
- 破壊的な操作(削除・初期化・強制 push)は事前に確認する

## 進め方
- 計画は PLAN.md、タスクは TASKS.md に書き、状態を更新する
- 各タスクには完了条件(テスト、確認手順)を付ける
- 実装者とは別のレビュー担当が差分とテスト結果を確認する
- 結果は reports/ にレポートとして残す

## 禁止
- 本番の認証情報・個人の鍵をこの環境に置かない
- main への直接 push はしない(PR を経由する)
EOF

  [[ -f "$WORK_DIR/_template/PLAN.md" ]] || printf '# 計画書\n\n## ゴール\n\n## 方針\n\n## 構成\n\n## リスク\n' >"$WORK_DIR/_template/PLAN.md"
  [[ -f "$WORK_DIR/_template/TASKS.md" ]] || printf '# タスク一覧\n\n| ID | 内容 | 担当 | 完了条件 | 状態 |\n|---|---|---|---|---|\n' >"$WORK_DIR/_template/TASKS.md"

  [[ -f "$WORK_DIR/_template/.claude/agents/implementer.md" ]] || cat >"$WORK_DIR/_template/.claude/agents/implementer.md" <<'EOF'
---
name: implementer
description: 計画書に沿ってコードを実装する担当。実装とテスト作成を行う。
model: sonnet
---
PLAN.md と TASKS.md の担当タスクに従って実装する。
完了条件のテストを自分で実行し、結果を報告する。担当範囲外のファイルは変更しない。
EOF

  [[ -f "$WORK_DIR/_template/.claude/agents/reviewer.md" ]] || cat >"$WORK_DIR/_template/.claude/agents/reviewer.md" <<'EOF'
---
name: reviewer
description: 実装の差分とテスト結果を独立した視点でレビューする担当。
model: sonnet
---
差分、テスト結果、完了条件を確認し、問題点を重要度順に報告する。
自分では修正せず、指摘のみ行う。
EOF

  [[ -f "$WORK_DIR/_template/.claude/agents/scout.md" ]] || cat >"$WORK_DIR/_template/.claude/agents/scout.md" <<'EOF'
---
name: scout
description: ログ要約、ファイル検索、既存コードの調査を行う軽量担当。
model: haiku
---
指示された範囲だけを調べ、要点を短くまとめて返す。
EOF
  ok "作業テンプレートを ${WORK_DIR}/_template に作りました(新しいプロジェクトにコピーして使います)"
}

# ---------------------------------------------------------------- 実行
STEPS=(base_packages timezone auto_updates ssh_hardening gui firewall dev_tools docker kvm claude_code git_setup serena ponytail templates)
declare -a FAILED=()

run_step() {
  local name="$1" marker="${STATE_DIR}/done.$1"
  if [[ -f "$marker" && "$FORCE" != 1 ]]; then
    info "手順 '${name}' は実行済みのため飛ばします(--force でやり直せます)"
    return 0
  fi
  title "手順: ${name}"
  local rc=0
  set +e
  ( set -Eeuo pipefail; "step_${name}" )
  rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    touch "$marker"
    ok "手順 '${name}' が完了しました"
  elif [[ "$rc" -eq 10 ]]; then
    info "手順 '${name}' は選択によりスキップしました(後で必要になったら再実行してください)"
  else
    FAILED+=("$name")
    err "手順 '${name}' が失敗しました(続きの手順は進めます)。詳細: ${LOG}"
  fi
}

for s in "${STEPS[@]}"; do
  run_step "$s"
done

# ---------------------------------------------------------------- まとめ
title "構築結果"
verify

if [[ "${#FAILED[@]}" -gt 0 ]]; then
  warn "失敗した手順: ${FAILED[*]}"
  warn "原因を直したら、もう一度このスクリプトを実行してください(成功済みの手順は飛ばされます)"
fi

PUBKEY=""
[[ -f "$HOME/.ssh/id_ed25519_github.pub" ]] && PUBKEY="$(cat "$HOME/.ssh/id_ed25519_github.pub")"
IP_NOW="$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1)"

cat <<EOF

${C_GRN}==================== 残りの作業(人の手が必要なもの) ====================${C_OFF}

 1. 再起動してください(グループの反映、ユーザーの systemd の整理のため)
      sudo reboot

 2. 再起動後、操作用の PC から SSH で入り、Claude Code にログインします
      ssh ${USER}@${IP_NOW:-<このPCのIP>}
      tmux new -s claude
      cd ~/work && claude
    → 画面の案内に従って、claude.ai のアカウントでログインします。

 3. GitHub の「Deploy keys」に、次の公開鍵を登録します(書き込みが必要なら Allow write access)
${PUBKEY:+      ${PUBKEY}}
${PUBKEY:-      (GitHub 用の鍵は作成していません)}

 4. 新しいプロジェクトを始めるとき
      cp -r ~/work/_template ~/work/<プロジェクト名>
      cd ~/work/<プロジェクト名> && git init

 5. 動作確認(いつでも)
      ./setup-test-env.sh --verify

 ※ RDP で入る場合は、${IP_NOW:-<このPCのIP>} に、ユーザー ${USER} で接続します。
 ※ ログ: ${LOG}
EOF

if [[ "${#FAILED[@]}" -gt 0 ]]; then exit 1; fi
exit 0