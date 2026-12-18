#!/bin/sh
# kensa-netdate.sh : LAN接続時に正しい現在時刻を取得して本体時計を補正（リアルタイム優先）。
#   取得順: ①NTP ②インターネットHTTP Date ③プリンターHTTP Date。どれも取れなければRTCのまま。
#   時刻はUTCで設定し、表示側(バイナリ)が TZ=JST-9 でJSTに直す。
#   成功したら /tmp/kensa-netdate.ok を作成（C側が存在チェックで再試行をスキップ）。
#   診断は /run/kensa-cfg/netdate-log.txt （Windowsで読める）へ。
BB=busybox
LOG=/run/kensa-cfg/netdate-log.txt
( : >> "$LOG" ) 2>/dev/null || LOG=/tmp/netdate-log.txt
echo "==== $(date '+%Y-%m-%d %H:%M:%S') netdate ====" >> "$LOG"
[ -f /tmp/kensa-netdate.ok ] && { echo "already synced; skip" >> "$LOG"; exit 0; }

ok(){ : > /tmp/kensa-netdate.ok; echo "clock set: now=$(date -u '+%Y-%m-%d %H:%M:%S') UTC ($1)" >> "$LOG"; exit 0; }

# ① NTP（最優先・最も正確）。ntpd / busybox ntpd のどちらかがあれば使う。
for ns in ntp.nict.jp time.google.com time.cloudflare.com; do
  if command -v ntpd >/dev/null 2>&1; then
    timeout 8 ntpd -n -q -p "$ns" >>"$LOG" 2>&1 && ok "NTP $ns"
  fi
  timeout 8 $BB ntpd -nq -p "$ns" >>"$LOG" 2>&1 && ok "busybox-NTP $ns"
done
echo "NTP unavailable/failed; fallback to HTTP Date" >> "$LOG"

# プリンターIP（printer.txt: CFG優先→ESP）
PIP=""
for pf in /run/kensa-cfg/printer.txt /run/live/medium/kensa/printer.txt /lib/live/mount/medium/kensa/printer.txt; do
  [ -f "$pf" ] || continue
  PIP=$(grep -oE '[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+' "$pf" 2>/dev/null | head -1)
  [ -n "$PIP" ] && break
done
echo "printer ip=${PIP:-none}" >> "$LOG"

get_date(){ $BB wget -q -S -O /dev/null -T 4 "$1" 2>&1 | sed -n 's/^[[:space:]]*[Dd]ate:[[:space:]]*//p' | head -1; }

DH=""
# ②インターネット（204/301応答でもDateヘッダは返る）
for url in http://connectivitycheck.gstatic.com/generate_204 http://www.google.com/ http://www.cloudflare.com/; do
  DH=$(get_date "$url"); [ -n "$DH" ] && { echo "got from net $url: $DH" >> "$LOG"; break; }
done
# ③プリンターのWeb応答
if [ -z "$DH" ] && [ -n "$PIP" ]; then
  DH=$(get_date "http://$PIP/"); [ -n "$DH" ] && echo "got from printer $PIP: $DH" >> "$LOG"
fi
[ -z "$DH" ] && { echo "no date source reachable; keep RTC" >> "$LOG"; exit 0; }

# 例: "Fri, 27 Nov 2026 00:12:34 GMT" → TZ語を除去しUTCとして設定
DS=$(echo "$DH" | sed 's/[[:space:]]*GMT.*//; s/[[:space:]]*UTC.*//')
if date -u -D "%a, %d %b %Y %H:%M:%S" -s "$DS" >> "$LOG" 2>&1; then
  ok "HTTP-Date"
else
  echo "date parse failed: [$DS]" >> "$LOG"
fi
exit 0
