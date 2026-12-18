#!/bin/sh
# 統合印刷スクリプト（キュー名=PRN）: TYPE=pcl/lpd/raw/ipp, IP=, PAGE=A4/A5/A6
LOG=/tmp/kensa_print.log
echo '--- print start ---' > "$LOG"
IP=; TYPE=pcl; PAGE=A4; PCLDRV="gutenprint.5.3://brother-hl-2250dn/expert"
for cf in /run/kensa-cfg/printer.txt /run/live/medium/kensa/printer.txt; do
  if [ -f "$cf" ]; then
    v=$(grep -i '^IP=' "$cf"|head -1|cut -d= -f2|tr -d ' \r\n'); [ -n "$v" ] && IP="$v"
    t=$(grep -i '^TYPE=' "$cf"|head -1|cut -d= -f2|tr -d ' \r\n'); [ -n "$t" ] && TYPE=$(echo "$t"|tr 'A-Z' 'a-z')
    pg=$(grep -i '^PAGE=' "$cf"|head -1|cut -d= -f2|tr -d ' \r\n'); [ -n "$pg" ] && PAGE=$(echo "$pg"|tr 'a-z' 'A-Z')
    dv=$(grep -i '^PCLDRV=' "$cf"|head -1|cut -d= -f2|tr -d ' \r\n'); [ -n "$dv" ] && PCLDRV="$dv"
    [ -n "$v" ] && break
  fi
done
case "$PAGE" in A4) ORI="--orientation Landscape"; MG=10;; A5) ORI=""; MG=7;; A6) ORI=""; MG=3;; *) PAGE=A4; ORI="--orientation Landscape"; MG=10;; esac
echo "printer IP=$IP TYPE=$TYPE PAGE=$PAGE" >> "$LOG"
if ! ping -c1 -W2 "$IP" >/dev/null 2>&1; then echo "ERR: プリンターへ到達できません($IP)" >> "$LOG"; exit 2; fi
echo "printer reachable" >> "$LOG"
for i in 1 2 3 4 5; do timeout 4 lpstat -r >/dev/null 2>&1 && break; sleep 1; done
wake(){ ping -c2 -W1 "$IP" >/dev/null 2>&1; }
timeout 8 lpadmin -x PRN >/dev/null 2>&1
case "$TYPE" in
  pcl)
      GP=/usr/lib/cups/driver/gutenprint.5.3
      rm -f /tmp/prn.ppd
      # PPDを事前生成して -P で登録（新CUPSの -m ドライバ非推奨エラー回避）
      timeout 15 "$GP" cat "$PCLDRV" > /tmp/prn.ppd 2>>"$LOG"
      [ -s /tmp/prn.ppd ] || timeout 15 "$GP" cat "gutenprint.5.3://pcl-g_5/expert" > /tmp/prn.ppd 2>>"$LOG"
      [ -s /tmp/prn.ppd ] || timeout 15 "$GP" cat "gutenprint.5.3://pcl-4/expert" > /tmp/prn.ppd 2>>"$LOG"
      if [ -s /tmp/prn.ppd ]; then
        timeout 12 lpadmin -p PRN -v socket://$IP:9100 -P /tmp/prn.ppd -E -o printer-error-policy=abort-job >>"$LOG" 2>&1
      fi
      # それでも作れなければ everywhere(IPP) を試し、最後に raw
      timeout 5 lpstat -v PRN >/dev/null 2>&1 || timeout 12 lpadmin -p PRN -E -v ipp://$IP/ipp/print -m everywhere -o printer-error-policy=abort-job >>"$LOG" 2>&1
      timeout 5 lpstat -v PRN >/dev/null 2>&1 || timeout 12 lpadmin -p PRN -E -v socket://$IP:9100 -o printer-error-policy=abort-job >>"$LOG" 2>&1
      ;;
  raw) timeout 12 lpadmin -p PRN -E -v socket://$IP:9100 -o printer-error-policy=abort-job >>"$LOG" 2>&1 ;;
  lpd) timeout 12 lpadmin -p PRN -E -v lpd://$IP/ -m everywhere -o printer-error-policy=abort-job >>"$LOG" 2>&1 \
        || timeout 12 lpadmin -p PRN -E -v lpd://$IP/ -m raw -o printer-error-policy=abort-job >>"$LOG" 2>&1 ;;
  ipp) for u in "ipp://$IP/ipp/print" "ipps://$IP/ipp/print"; do timeout 8 lpadmin -x PRN >/dev/null 2>&1; timeout 8 lpadmin -p PRN -E -v "$u" -m everywhere -o printer-error-policy=abort-job >>"$LOG" 2>&1 && timeout 5 lpstat -v PRN >/dev/null 2>&1 && break; done ;;
esac
timeout 5 lpstat -v PRN >/dev/null 2>&1 || { echo "ERR: プリンターのキュー作成失敗" >> "$LOG"; exit 3; }
timeout 45 wkhtmltopdf $ORI --page-size $PAGE --margin-top $MG --margin-bottom $MG --margin-left $MG --margin-right $MG --disable-smart-shrinking -q /tmp/kensa_filled.html /tmp/kensa_filled.pdf >>"$LOG" 2>&1
[ -s /tmp/kensa_filled.pdf ] || QT_QPA_PLATFORM=offscreen wkhtmltopdf $ORI --page-size $PAGE --margin-top $MG --margin-bottom $MG --margin-left $MG --margin-right $MG --disable-smart-shrinking -q /tmp/kensa_filled.html /tmp/kensa_filled.pdf >>"$LOG" 2>&1
[ -s /tmp/kensa_filled.pdf ] || { echo 'ERR: PDF未生成' >> "$LOG"; exit 1; }
echo 'PDF OK' >> "$LOG"

# 送信ファイルと形式を決定：ippは画像(JPEG)で送る（AirPrintが確実に描画）
SENDFILE=/tmp/kensa_filled.pdf; DOCFMT=""
if [ "$TYPE" = "ipp" ]; then
  rm -f /tmp/kensa_img.jpg
  timeout 25 pdftoppm -jpeg -r 150 -singlefile /tmp/kensa_filled.pdf /tmp/kensa_img >>"$LOG" 2>&1
  if [ -s /tmp/kensa_img.jpg ]; then SENDFILE=/tmp/kensa_img.jpg; DOCFMT="-o document-format=image/jpeg"; echo "send as JPEG" >>"$LOG"; fi
fi

# 実際にジョブが完了したかで成否判定（受理だけの偽成功を排除）
submit_and_verify(){
  timeout 6 cancel -a PRN >/dev/null 2>&1; timeout 6 cupsenable PRN >/dev/null 2>&1; timeout 6 cupsaccept PRN >/dev/null 2>&1
  OUT=$(timeout 15 lp -d PRN -o fit-to-page $DOCFMT "$SENDFILE" 2>>"$LOG"); echo "$OUT" >>"$LOG"
  JID=$(echo "$OUT" | grep -o 'PRN-[0-9]*' | head -1)
  [ -z "$JID" ] && { echo "no jobid" >>"$LOG"; return 1; }
  for w in $(seq 1 12); do
    sleep 1
    if timeout 5 lpstat -p PRN 2>/dev/null | grep -qi disable; then echo "printer disabled" >>"$LOG"; return 1; fi
    comp=$(timeout 5 lpstat -W completed -o PRN 2>/dev/null | grep -c "$JID")
    [ "$comp" -ge 1 ] && { echo "$JID completed" >>"$LOG"; return 0; }
    pend=$(timeout 5 lpstat -W not-completed -o PRN 2>/dev/null | grep -c "$JID")
    if [ "$pend" -eq 0 ]; then
      sleep 1; comp=$(timeout 5 lpstat -W completed -o PRN 2>/dev/null | grep -c "$JID")
      [ "$comp" -ge 1 ] && { echo "$JID completed(late)" >>"$LOG"; return 0; }
      echo "$JID aborted/gone(未完了で消失=失敗)" >>"$LOG"; return 1
    fi
  done
  echo "$JID timeout(30s未完了)" >>"$LOG"; return 1
}
r=1
for a in 1; do wake; if submit_and_verify; then r=0; break; fi; done
[ $r -ne 0 ] && echo "ERR: 印刷ジョブが完了しませんでした（受理のみ/中断）。プリンターの状態・対応形式を確認" >>"$LOG"
exit $r
