#!/usr/bin/env bash
umask 0007
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "sudo bash install.sh で実行してください"; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
APP_DIR=/opt/osdeploy-master; ETC_DIR=/etc/osdeploy-master; KEY_DIR=/etc/osdeploy/keys; LOG_DIR=/var/log/osdeploy; STATE_DIR=/var/lib/osdeploy-master; JOB_ROOT=/srv/deploy/05_Logs/MasterUpdate
groupadd -f deployops
id osdeploy >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin osdeploy
usermod -aG deployops osdeploy
if id deployadmin >/dev/null 2>&1; then usermod -aG deployops deployadmin; fi
install -d -o osdeploy -g deployops -m 0750 "$APP_DIR"
install -d -o root -g deployops -m 0750 "$ETC_DIR"
install -d -o root -g deployops -m 0750 "$KEY_DIR"
install -d -o osdeploy -g deployops -m 2770 "$LOG_DIR" "$STATE_DIR" "$JOB_ROOT"
install -d -o root -g deployops -m 2770 /srv/deploy/04_Config
cp "$SRC/app.py" "$SRC/fog_client.py" "$SRC/workflow.py" "$APP_DIR/"
rm -rf "$APP_DIR/templates" "$APP_DIR/static"; cp -r "$SRC/templates" "$SRC/static" "$APP_DIR/"
chown -R osdeploy:deployops "$APP_DIR"
if [ ! -f "$ETC_DIR/master_update.env" ]; then cp "$SRC/master_update.env.example" "$ETC_DIR/master_update.env"; fi
chown root:deployops "$ETC_DIR/master_update.env"; chmod 0640 "$ETC_DIR/master_update.env"
cp "$SRC/osdeploy-master.service" /etc/systemd/system/osdeploy-master.service
systemctl daemon-reload; systemctl enable osdeploy-master; systemctl restart osdeploy-master; systemctl --no-pager --full status osdeploy-master || true
echo 'precheck.json配置先: /srv/deploy/05_Logs/MasterUpdate/<JOB_ID>/ (group deployops, setgid 2770)。777は使用しません。'
echo 'rsyncを使う場合: /etc/osdeploy/keys/server_b_ed25519=0640 root:deployops、known_hosts=0644 root:deployops。秘密鍵の実値はZIPに含めません。'
