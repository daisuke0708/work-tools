#!/usr/bin/env bash
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "sudo bash install.sh で実行してください"; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
id osdeploy >/dev/null 2>&1 || useradd --system --home /opt/osdeploy-monitor --shell /usr/sbin/nologin osdeploy
groupadd -f deployops
usermod -aG deployops osdeploy
install -d -o osdeploy -g osdeploy -m 750 /opt/osdeploy-monitor
install -d -o root -g osdeploy -m 750 /etc/osdeploy
install -d -o osdeploy -g osdeploy -m 750 /var/lib/osdeploy-monitor
install -d -o osdeploy -g deployops -m 2770 /var/log/osdeploy
cp "$SRC/app.py" "$SRC/fog_client.py" "$SRC/requirements.txt" /opt/osdeploy-monitor/
rm -rf /opt/osdeploy-monitor/templates /opt/osdeploy-monitor/static
cp -r "$SRC/templates" "$SRC/static" /opt/osdeploy-monitor/
chown -R osdeploy:osdeploy /opt/osdeploy-monitor

if [ ! -f /etc/osdeploy/monitor.env ]; then
  cp "$SRC/monitor.env.example" /etc/osdeploy/monitor.env
  chmod 640 /etc/osdeploy/monitor.env
  chown root:osdeploy /etc/osdeploy/monitor.env
  echo "作成: /etc/osdeploy/monitor.env"
fi

cp "$SRC/osdeploy-monitor.service" /etc/systemd/system/osdeploy-monitor.service
systemctl daemon-reload

# 設定未完了のまま自動起動されないよう、検証前は必ず停止・無効化する。
systemctl disable --now osdeploy-monitor 2>/dev/null || true

if ! (
  set -a
  # /etc/osdeploy/monitor.env は管理者が作成する shell-compatible な KEY=VALUE 形式。
  # shellcheck disable=SC1091
  . /etc/osdeploy/monitor.env
  set +a
  exec /usr/bin/python3 /opt/osdeploy-monitor/app.py --check-config
); then
  echo "設定未完了: Token・対象セル・MONITOR_HOSTS・WEB_BINDを実値化してください。"
  echo "サービスは disabled/stopped のままです。設定後に sudo bash install.sh を再実行してください。"
  exit 0
fi

# --check-config 合格後だけ自動起動を許可する。
systemctl enable osdeploy-monitor
systemctl restart osdeploy-monitor
systemctl --no-pager --full status osdeploy-monitor || true
