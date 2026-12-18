/**
 * シリアル記録 受信用 Web アプリ（記入先スプレッドシートに貼り付け）
 * 手順: 拡張機能→Apps Script に貼る → デプロイ→新しいデプロイ→ウェブアプリ
 *   実行:自分 / アクセス:全員 → URLをコピー → PC側ツールの「スプシURL」に貼る
 * ※コードを直したら「デプロイを管理」→編集→新バージョン→デプロイ で更新（URLは不変）
 *
 * シート名 = 案件名 + "_" + 指定日付（例: test_2026-12-11）
 * 動作     = 既にそのシートがあれば「追記」（上書きしない）。複数USBぶんが1枚に集約。
 *            同じシリアルは重複スキップ。同時送信はロックで安全。
 */
function doPost(e) {
  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(20000);
    var d = JSON.parse(e.postData.contents);
    var base = (d.name || '未分類').toString().replace(/[\\\/\?\*\[\]:]/g, '_');
    var dateStr = (d.date && /^\d{4}-\d{2}-\d{2}$/.test(d.date))
      ? d.date
      : Utilities.formatDate(new Date(), 'Asia/Tokyo', 'yyyy-MM-dd');
    var sheetName = (base + '_' + dateStr).substring(0, 95);

    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var sh = ss.getSheetByName(sheetName);
    if (!sh) { sh = ss.insertSheet(sheetName); sh.appendRow(['筐体名', 'シリアル']); }

    // 既存シリアルを集合化（重複排除用）
    var last = sh.getLastRow();
    var existing = {};
    if (last >= 2) {
      var vals = sh.getRange(2, 2, last - 1, 1).getValues();
      for (var i = 0; i < vals.length; i++) { existing[String(vals[i][0])] = true; }
    }

    var rows = d.rows || [];
    var out = [], skipped = 0;
    for (var j = 0; j < rows.length; j++) {
      var sn = String(rows[j].serial || '');
      if (sn && existing[sn]) { skipped++; continue; }
      if (sn) { existing[sn] = true; }
      out.push([ (rows[j].model || ''), sn ]);
    }
    if (out.length > 0) {
      sh.getRange(sh.getLastRow() + 1, 1, out.length, 2).setValues(out);
    }
    return ContentService
      .createTextOutput(JSON.stringify({ ok: true, sheet: sheetName, added: out.length, skipped: skipped }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService
      .createTextOutput(JSON.stringify({ ok: false, error: String(err) }))
      .setMimeType(ContentService.MimeType.JSON);
  } finally {
    try { lock.releaseLock(); } catch (e2) {}
  }
}

function doGet(e) {
  return ContentService.createTextOutput('OK: serial logger is running. Use POST.');
}
