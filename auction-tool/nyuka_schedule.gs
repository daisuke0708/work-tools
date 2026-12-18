/**
 * 入荷スケジュール書き込み用 Apps Script
 * 【方式A: シートのメニューから(おすすめ・公開設定いらない)】
 *   スプレッドシートの [拡張機能] → [Apps Script] に貼り付けて保存 → シートを開き直す
 *   → メニュー「入荷スケジュール」→「アプリのデータを貼り付けて書き込む」(初回は権限の許可が必要)
 * 【方式B: アプリから直接(ウェブアプリ公開が必要)】
 *   SECRET を決める → [デプロイ] → [新しいデプロイ] → 「ウェブアプリ」
 *   次のユーザーとして実行: 自分 / アクセスできるユーザー: 全員 → 表示されたURLをアプリに貼る
 */
const SECRET = 'REDACTED';  // アプリの「合言葉」と同じ文字にする          // アプリの「合言葉」と同じ文字にする
const DAY_ROWS = [1, 8];                       // 日付(1,2,3…)が並んでいる行の範囲
const DAY_FIRST_COL = 7;                       // 日付が始まる列(G列=7)
const LABEL_COLS = 6;                          // 「第1/第2/第3」を探す列の範囲(A～F列)
const LABEL_ROWS = [8, 30];                    // 「第1/第2/第3」を探す行の範囲

function doGet() { return out({ ok: true, message: '入荷スケジュール連携は動いています' }); }

function doPost(e) {
  try {
    const d = JSON.parse(e.postData.contents);
    if (d.secret !== SECRET) return out({ ok: false, error: '合言葉が違います' });
    return out(writeEntry_(d));
  } catch (err) {
    return out({ ok: false, error: String(err) });
  }
}

/* ---- シートのメニューから使う方式(ウェブアプリの公開が不要) ---- */
function onOpen() {
  SpreadsheetApp.getUi().createMenu('入荷スケジュール').addItem('アプリのデータを貼り付けて書き込む', 'showPaste_').addToUi();
}
function showPaste_() {
  const html = HtmlService.createHtmlOutput(
    '<div style="font-family:sans-serif;font-size:13px">アプリの「シート用データをコピー」で コピーした内容を貼り付けてください<br>' +
    '<textarea id="t" style="width:100%;height:170px;margin:6px 0"></textarea>' +
    '<div><button onclick="run(true)">書き込み先を確認</button> <button onclick="run(false)">書き込む</button></div>' +
    '<p id="m" style="font-weight:bold"></p></div>' +
    '<script>function run(dry){var m=document.getElementById("m");m.textContent="処理中…";' +
    'google.script.run.withSuccessHandler(function(r){m.textContent=r.ok?((dry?"書き込み先: ":"書き込みました: ")+r.where):("失敗: "+r.error)})' +
    '.withFailureHandler(function(e){m.textContent="失敗: "+e}).writeFromText(document.getElementById("t").value,dry)}</script>')
    .setWidth(460).setHeight(330);
  SpreadsheetApp.getUi().showModelessDialog(html, '入荷スケジュール');
}
function writeFromText(text, dry) {
  try { const d = JSON.parse(text); d.dryRun = !!dry; return writeEntry_(d); }
  catch (err) { return { ok: false, error: '貼り付けた内容を読み取れません: ' + err }; }
}

function writeEntry_(d) {
  const p = String(d.date).split('-').map(Number);           // yyyy-mm-dd
  const month = p[1], day = p[2];
  const sh = SpreadsheetApp.getActive().getSheetByName(month + '月スケジュール');
  if (!sh) return { ok: false, error: month + '月スケジュール のシートが見つかりません' };
  const dayCols = findDayCols_(sh, day);
  if (!dayCols) return { ok: false, error: month + '月' + day + '日 の列が見つかりません' };
  const facRows = findFactoryRows_(sh, Number(d.factory));
  if (!facRows) return { ok: false, error: '第' + d.factory + ' の行が見つかりません' };
  let target = null;                                         // 空きマス: 左→右、上→下
  for (let r = facRows.first; r < facRows.first + facRows.n && !target; r++) {
    for (let c = dayCols.first; c < dayCols.first + dayCols.n; c++) {
      if (String(sh.getRange(r, c).getValue()).trim() === '') { target = sh.getRange(r, c); break; }
    }
  }
  if (!target) return { ok: false, error: month + '月' + day + '日 第' + d.factory + ' の空きマスがありません' };
  const where = month + '月スケジュール 第' + d.factory + '工場 ' + day + '日 ' + target.getA1Notation();
  if (d.dryRun) return { ok: true, where: where };
  const color = String(d.kind).indexOf('サプライ') >= 0 ? sh.getRange('A2').getBackground() : sh.getRange('A1').getBackground();
  target.setValue(d.label).setNote(d.text).setBackground(color)
        .setFontSize(9).setHorizontalAlignment('center').setVerticalAlignment('middle').setWrap(true);
  return { ok: true, where: where };
}

function dayNum_(v) {
  if (v instanceof Date) return v.getDate();
  const m = String(v).match(/^\s*(\d{1,2})\s*日?\s*$/);
  return m ? Number(m[1]) : null;
}
function findDayCols_(sh, day) {
  const lastCol = sh.getLastColumn();
  for (let r = DAY_ROWS[0]; r <= DAY_ROWS[1]; r++) {
    const vals = sh.getRange(r, DAY_FIRST_COL, 1, lastCol - DAY_FIRST_COL + 1).getValues()[0];
    for (let i = 0; i < vals.length; i++) {
      if (dayNum_(vals[i]) === day) {
        const c = DAY_FIRST_COL + i, mr = sh.getRange(r, c).getMergedRanges();
        return { first: mr.length ? mr[0].getColumn() : c, n: mr.length ? mr[0].getNumColumns() : 2 };
      }
    }
  }
  return null;
}
function findFactoryRows_(sh, n) {
  const re = new RegExp('^\\s*第\\s*' + n + '\\s*$');
  const vals = sh.getRange(LABEL_ROWS[0], 1, LABEL_ROWS[1] - LABEL_ROWS[0] + 1, LABEL_COLS).getValues();
  for (let i = 0; i < vals.length; i++) for (let j = 0; j < vals[i].length; j++) {
    if (re.test(String(vals[i][j]).replace(/[１-３]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0xFEE0)))) {
      const r = LABEL_ROWS[0] + i, mr = sh.getRange(r, j + 1).getMergedRanges();
      return { first: mr.length ? mr[0].getRow() : r, n: mr.length ? mr[0].getNumRows() : 2 };
    }
  }
  return null;
}
function out(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
