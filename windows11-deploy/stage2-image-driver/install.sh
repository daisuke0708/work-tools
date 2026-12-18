#!/usr/bin/env bash
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "sudo bash install.sh で実行してください"; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
id osdeploy >/dev/null 2>&1 || useradd --system --home /opt/osdeploy --shell /usr/sbin/nologin osdeploy
groupadd -f deployops
usermod -aG deployops osdeploy
# deployadminが存在する場合はCSV/Driver管理グループへ参加
if id deployadmin >/dev/null 2>&1; then usermod -aG deployops deployadmin; fi
install -d -o osdeploy -g osdeploy -m 750 /opt/osdeploy
install -d -o root -g osdeploy -m 750 /etc/osdeploy
install -d -o osdeploy -g deployops -m 2770 /var/log/osdeploy
install -d -o root -g deployops -m 2770 /srv/deploy/04_Config
install -d -o root -g deployops -m 2770 /srv/deploy/03_Drivers
cp "$SRC/app.py" "$SRC/fog_client.py" "$SRC/mapping.py" "$SRC/requirements.txt" /opt/osdeploy/
rm -rf /opt/osdeploy/templates /opt/osdeploy/static;cp -r "$SRC/templates" "$SRC/static" /opt/osdeploy/;chown -R osdeploy:osdeploy /opt/osdeploy
if [ ! -f /etc/osdeploy/osdeploy.env ]; then cp "$SRC/osdeploy.env.example" /etc/osdeploy/osdeploy.env;chmod 640 /etc/osdeploy/osdeploy.env;chown root:osdeploy /etc/osdeploy/osdeploy.env;fi
if [ ! -f /srv/deploy/04_Config/machine_image_map.csv ]; then cp "$SRC/machine_image_map.csv" /srv/deploy/04_Config/machine_image_map.csv;fi
chown root:deployops /srv/deploy/04_Config/machine_image_map.csv;chmod 664 /srv/deploy/04_Config/machine_image_map.csv
find /srv/deploy/03_Drivers -type d -exec chmod 2770 {} + 2>/dev/null || true
find /srv/deploy/03_Drivers -type f -exec chmod 660 {} + 2>/dev/null || true
cp "$SRC/osdeploy.service" /etc/systemd/system/osdeploy.service;systemctl daemon-reload;systemctl enable osdeploy;systemctl restart osdeploy;systemctl --no-pager --full status osdeploy || true
