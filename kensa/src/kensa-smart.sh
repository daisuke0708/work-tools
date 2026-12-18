#!/bin/sh
# kensa-smart.sh : 内蔵ディスクのSMARTを読み、使用時間と健康状態(正常/注意/異常)を出力
#  出力 /tmp/kensa-smart.txt : 1行1台  "SSD|<hours>|<正常|注意|異常>"  または "HDD|..."
#  使用時間は 3回読み・多数決 で確定（まれな取りこぼし値を排除）。必ず数字を出す。
#  診断用に smartctl 生出力を /run/kensa-cfg/smart-log.txt へ（Windowsで読める）
SD=$(dirname "$0")
WD=/tmp/ksm; mkdir -p "$WD"
cp -f "$SD/smartctl" "$WD/smartctl" 2>/dev/null; chmod 0755 "$WD/smartctl" 2>/dev/null
SMART="$WD/smartctl"
OUT=/tmp/kensa-smart.txt; : > "$OUT"
LOG=/run/kensa-cfg/smart-log.txt
( : >> "$LOG" ) 2>/dev/null || LOG=/tmp/kensa-smart-log.txt
echo "==== $(date '+%Y-%m-%d %H:%M:%S') kensa-smart ====" >> "$LOG"

# 使用時間を1つのsmartctl出力から取り出す（機種差に強く・RAW値を狙う）
extract_hours(){
  # $1 = smartctl 出力
  # ① NVMe: "Power On Hours: 28,000"
  h=$(printf '%s\n' "$1" | awk -F: 'tolower($0) ~ /power on hours/{v=$2; gsub(/[^0-9]/,"",v); if(v!=""){print v; exit}}')
  # ② ATA 属性9: "... Power_On_Hours ... RAW_VALUE"。属性名の8つ後ろがRAW_VALUE
  [ -z "$h" ] && h=$(printf '%s\n' "$1" | awk '{for(i=1;i<=NF;i++) if($i=="Power_On_Hours"){raw=$(i+8); sub(/[^0-9].*$/,"",raw); if(raw ~ /^[0-9]+$/){print raw; exit}}}')
  # ③ 汎用保険: power on hours を含む行の最後の整数
  [ -z "$h" ] && h=$(printf '%s\n' "$1" | awk 'tolower($0) ~ /power.?on.?hours/{for(i=NF;i>=1;i--){t=$i; gsub(/,/,"",t); if(t ~ /^[0-9]+$/){print t; exit}}}')
  echo "$h"
}

# 内蔵ディスク列挙（USB/リムーバブル/eMMC boot領域を除外）
for d in /sys/block/*; do
  dev=$(basename "$d")
  case "$dev" in loop*|ram*|sr*|zram*|md*|dm-*) continue;; esac
  case "$dev" in mmcblk*boot*|mmcblk*rpmb) continue;; esac
  rem=$(cat "$d/removable" 2>/dev/null); [ "$rem" = "1" ] && continue
  real=$(readlink -f "$d"); echo "$real" | grep -q "/usb" && continue
  sz=$(cat "$d/size" 2>/dev/null); [ -z "$sz" ] || [ "$sz" -le 0 ] 2>/dev/null && continue

  rot=$(cat "$d/queue/rotational" 2>/dev/null)
  TYPE=SSD; [ "$rot" = "1" ] && TYPE=HDD

  echo "----- /dev/$dev ($TYPE) -----" >> "$LOG"
  # 3回（必要なら+2回）読み、使用時間の多数決をとる
  LAST_A=""; cand=""
  n=0
  while [ "$n" -lt 5 ]; do
    n=$((n+1))
    A=$($SMART -H -A -i -d auto "/dev/$dev" 2>/dev/null)
    [ -n "$A" ] && LAST_A="$A"
    h=$(extract_hours "$A")
    echo "read#$n hours=[$h]" >> "$LOG"
    [ -n "$h" ] && cand="$cand $h"
    # 3回読んだ時点で2回以上一致があれば確定
    if [ "$n" -ge 3 ]; then
      top=$(printf '%s\n' $cand | sort | uniq -c | sort -rn | head -1)
      cnt=$(echo "$top" | awk '{print $1}')
      val=$(echo "$top" | awk '{print $2}')
      [ "${cnt:-0}" -ge 2 ] 2>/dev/null && break
    fi
  done
  # 確定値： 最多出現（同数なら先）。候補が無ければ "-"
  if [ -n "$cand" ]; then
    hrs=$(printf '%s\n' $cand | sort | uniq -c | sort -rn | head -1 | awk '{print $2}')
  else
    hrs="-"
  fi
  echo "=> decided hours=[$hrs] from{$cand}" >> "$LOG"

  # 健康状態は最後の有効出力から判定
  A="$LAST_A"
  echo "$A" >> "$LOG"
  st=正常
  printf '%s\n' "$A" | grep -iqE "overall-health.*(FAIL|失敗)" && st=異常
  cw=$(printf '%s\n' "$A" | awk -F: '/Critical Warning/{gsub(/ /,"",$2); print $2; exit}')
  [ -n "$cw" ] && [ "$cw" != "0x00" ] && [ "$cw" != "0" ] && st=異常
  ral=$(printf '%s\n' "$A" | awk '/Reallocated_Sector_Ct/{print $NF; exit}')
  pend=$(printf '%s\n' "$A" | awk '/Current_Pending_Sector/{print $NF; exit}')
  unc=$(printf '%s\n' "$A" | awk '/Offline_Uncorrectable|Reported_Uncorrect/{print $NF; exit}')
  num(){ echo "$1" | grep -qE '^[0-9]+$' && echo "$1" || echo 0; }
  ral=$(num "$ral"); pend=$(num "$pend"); unc=$(num "$unc")
  [ "$unc" -gt 0 ] 2>/dev/null && st=異常
  if [ "$st" = "正常" ]; then
    { [ "$ral" -gt 0 ] 2>/dev/null || [ "$pend" -gt 0 ] 2>/dev/null; } && st=注意
  fi
  pu=$(printf '%s\n' "$A" | awk -F: '/Percentage Used/{gsub(/[ %]/,"",$2); print $2; exit}')
  if [ -n "$pu" ] && echo "$pu" | grep -qE '^[0-9]+$'; then
    [ "$pu" -ge 90 ] 2>/dev/null && [ "$st" = "正常" ] && st=注意
  fi
  life=$(printf '%s\n' "$A" | awk '/(Wear_Leveling_Count|Media_Wearout_Indicator|Percent_Life|SSD_Life_Left|Remaining_Life)/{print $4; exit}')
  if [ -n "$life" ] && echo "$life" | grep -qE '^[0-9]+$'; then
    [ "$life" -le 10 ] 2>/dev/null && [ "$st" = "正常" ] && st=注意
  fi
  printf '%s\n' "$A" | grep -q "FAILING_NOW" && st=異常

  echo "$TYPE|$hrs|$st" >> "$OUT"
  echo "=> $TYPE|$hrs|$st" >> "$LOG"
done
exit 0
