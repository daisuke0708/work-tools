/**
 * 関数セル保護スクリプト (Google Apps Script)
 *
 * 仕組み:
 *  1. 保護対象範囲にある「関数セル」を、シートID + 行列番号をキーにスナップショットとして
 *     ドキュメントプロパティに保存する (シート・セルは一切変更しない)。
 *  2. 編集されるたび (インストール型 onEdit トリガー) に、編集範囲と保護セルが重なる部分を
 *     スナップショットと比較し、違っていればセルごとに元の関数を書き戻す。
 *  3. 念のため、定期スイープ (時間主導型トリガー) で全保護セルを検証・復元する。
 *  4. 行・列の挿入/削除でセル位置がずれた場合は、誤復元を避けるためスナップショットを再取得する。
 *
 * 通常の入力セル (関数が入っていないセル) には一切干渉しません。
 */

const FP = {
  // 保護対象。sheet: シート名 ('*' で全シート) / range: A1表記 (null で使用中の全範囲)
  // 例) { sheet: '売上', range: 'D2:F500' }, { sheet: '*', range: null }
  TARGETS: [
    { sheet: '*', range: 'M:M' },   // 全シートのM列の関数を保護 (今後追加・複製したシートも自動で対象)
    // シートを限定する場合: { sheet: '2026.10月5回目資料', range: 'M:M' }
  ],
  SNAP_KEY: 'FP_SNAPSHOT',
  PAUSE_KEY: 'FP_PAUSED',
  CHUNK_SIZE: 8000,     // プロパティ1件あたり9KB制限のため分割
  SWEEP_MINUTES: 5,     // 定期スイープ間隔 (1,5,10,15,30 のいずれか)
};

/* ===================== メニュー ===================== */

function onOpen() {
  SpreadsheetApp.getUi().createMenu('関数保護')
    .addItem('① 保護を登録/更新 (現在の関数を記録)', 'registerProtection')
    .addItem('② トリガーを設定', 'setupTriggers')
    .addSeparator()
    .addItem('一時停止 (関数を意図的に編集したいとき)', 'pauseProtection')
    .addItem('再開 (現在の関数を再記録して再開)', 'resumeProtection')
    .addItem('状態を確認', 'showStatus')
    .addToUi();
}

/* ===================== 登録・設定 ===================== */

/** 現在の関数セルを記録する。関数を追加・変更した後にもう一度実行すると更新される。 */
function registerProtection() {
  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    const res = captureSnapshot_();
    saveSnapshot_(res.snap);
    const total = countCells_(res.snap);
    let msg = '保護登録が完了しました。保護対象の関数セル: ' + total + ' 個';
    if (res.warnings.length) msg += '\n\n注意:\n' + res.warnings.join('\n');
    notify_(msg);
    return total;
  } finally {
    lock.releaseLock();
  }
}

/** 必要なトリガーを (重複なく) 作成する。最初に一度だけ実行。 */
function setupTriggers() {
  const ss = SpreadsheetApp.getActive();
  const mine = ['handleEdit', 'handleChange', 'sweepAll'];
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (mine.indexOf(t.getHandlerFunction()) >= 0) ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('handleEdit').forSpreadsheet(ss).onEdit().create();
  ScriptApp.newTrigger('handleChange').forSpreadsheet(ss).onChange().create();
  ScriptApp.newTrigger('sweepAll').timeBased().everyMinutes(FP.SWEEP_MINUTES).create();
  notify_('トリガーを設定しました (onEdit / onChange / ' + FP.SWEEP_MINUTES + '分ごとのスイープ)');
}

function pauseProtection() {
  PropertiesService.getDocumentProperties().setProperty(FP.PAUSE_KEY, '1');
  notify_('保護を一時停止しました。関数を編集後、「再開」を実行してください。');
}

function resumeProtection() {
  registerProtection();
  PropertiesService.getDocumentProperties().deleteProperty(FP.PAUSE_KEY);
  notify_('保護を再開しました (現在の関数を新しい基準として記録済み)。');
}

function showStatus() {
  const snap = loadSnapshot_();
  const paused = PropertiesService.getDocumentProperties().getProperty(FP.PAUSE_KEY) === '1';
  const triggers = ScriptApp.getProjectTriggers().map(function (t) { return t.getHandlerFunction(); });
  notify_('保護セル数: ' + countCells_(snap) + '\n状態: ' + (paused ? '一時停止中' : '有効') +
    '\nトリガー: ' + (triggers.join(', ') || 'なし'));
}

/* ===================== トリガー本体 ===================== */

/** インストール型 onEdit。単一セル・複数セルの貼り付け/削除すべてに対応。 */
function handleEdit(e) {
  if (!e || !e.range) return;
  if (isPaused_()) return;
  const r = e.range;
  const sheet = r.getSheet();
  const top = r.getRow(), left = r.getColumn();
  const bottom = top + r.getNumRows() - 1, right = left + r.getNumColumns() - 1;

  const snap = loadSnapshot_();
  const cells = snap[String(sheet.getSheetId())] || [];
  const hit = cells.filter(function (c) {
    return c[0] >= top && c[0] <= bottom && c[1] >= left && c[1] <= right;
  });
  const touches = touchesTarget_(sheet, top, left, bottom, right);
  if (!hit.length && !touches) return;           // 保護と無関係な編集 → 何もしない

  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    if (hit.length) {
      const fixes = findFixes_(hit, top, left, r.getFormulas());
      applyFixes_(sheet, fixes);
      if (fixes.length) toast_('関数セル ' + fixes.length + ' 個を自動復元しました');
    }
    // 対象範囲に新しく入力された関数を保護対象に追加 (復元後に実行)
    if (touches && adoptSheet_(sheet, snap)) saveSnapshot_(snap);
  } finally {
    lock.releaseLock();
  }
}

/** 行・列の挿入/削除でセル位置がずれた場合はスナップショットを取り直す。 */
function handleChange(e) {
  if (!e || isPaused_()) return;
  if (e.changeType === 'INSERT_GRID' || e.changeType === 'REMOVE_GRID') {   // シートの追加・複製・削除
    const lk = LockService.getDocumentLock();
    lk.waitLock(30000);
    try {
      if (adoptAll_()) toast_('シートの変更を検知し、関数の保護対象を更新しました');
    } finally {
      lk.releaseLock();
    }
    return;
  }
  const structural = ['INSERT_ROW', 'REMOVE_ROW', 'INSERT_COLUMN', 'REMOVE_COLUMN'];
  if (structural.indexOf(e.changeType) < 0) return;
  const lock = LockService.getDocumentLock();
  lock.waitLock(30000);
  try {
    saveSnapshot_(captureSnapshot_().snap);
    toast_('行/列の変更を検知したため、関数の記録位置を更新しました');
  } finally {
    lock.releaseLock();
  }
}

/** 定期スイープ: onEdit が発火しない変更 (API/他スクリプト等) の取りこぼしを補う。 */
function sweepAll() {
  if (isPaused_()) return;
  const snap = loadSnapshot_();
  const ss = SpreadsheetApp.getActive();
  const lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) return;
  try {
    let restored = 0;
    ss.getSheets().forEach(function (sheet) {
      const cells = snap[String(sheet.getSheetId())];
      if (!cells || !cells.length) return;
      let t = Infinity, l = Infinity, b = 0, rr = 0;
      cells.forEach(function (c) {
        t = Math.min(t, c[0]); b = Math.max(b, c[0]);
        l = Math.min(l, c[1]); rr = Math.max(rr, c[1]);
      });
      const h = Math.min(b, sheet.getMaxRows()) - t + 1;
      const w = Math.min(rr, sheet.getMaxColumns()) - l + 1;
      if (h < 1 || w < 1) return;
      const current = sheet.getRange(t, l, h, w).getFormulas();
      const fixes = findFixes_(cells, t, l, current);
      applyFixes_(sheet, fixes);
      restored += fixes.length;
    });
    adoptAll_();   // 新しいシート・新しい関数を取り込む (復元の後に実行)
    if (restored) toast_('定期チェックで関数セル ' + restored + ' 個を復元しました');
  } finally {
    lock.releaseLock();
  }
}

/* ===================== コアロジック ===================== */

/**
 * cells: [[row, col, formula], ...] (保護セル)
 * (top,left): current 配列の左上セルの行・列 / current: getFormulas() の結果
 * 戻り値: 復元が必要なセルの [{row, col, formula}]
 * セルごとに「そのセル自身の」記録済み関数を返すため、貼り付けでずれた式も正しく戻る。
 */
function findFixes_(cells, top, left, current) {
  const fixes = [];
  cells.forEach(function (c) {
    const i = c[0] - top, j = c[1] - left;
    if (i < 0 || j < 0 || i >= current.length || j >= current[0].length) return;
    if (current[i][j] !== c[2]) fixes.push({ row: c[0], col: c[1], formula: c[2] });
  });
  return fixes;
}

/** 同じ行で連続するセルをまとめて書き戻す (API呼び出し回数を抑える)。他のセルには触れない。 */
function applyFixes_(sheet, fixes) {
  if (!fixes.length) return;
  fixes.sort(function (a, b) { return a.row - b.row || a.col - b.col; });
  let i = 0;
  while (i < fixes.length) {
    let j = i;
    while (j + 1 < fixes.length && fixes[j + 1].row === fixes[i].row &&
           fixes[j + 1].col === fixes[j].col + 1) j++;
    const row = [];
    for (let k = i; k <= j; k++) row.push(fixes[k].formula);
    sheet.getRange(fixes[i].row, fixes[i].col, 1, row.length).setFormulas([row]);
    i = j + 1;
  }
}

/* ===================== スナップショット保存 ===================== */

/** そのシートに適用される保護対象範囲 (Range) の一覧 */
function targetRangesFor_(sheet) {
  const name = sheet.getName();
  const out = [];
  FP.TARGETS.forEach(function (t) {
    if (t.sheet !== '*' && t.sheet !== name) return;
    out.push(t.range ? sheet.getRange(t.range) : sheet.getDataRange());
  });
  return out;
}

/** 編集範囲が、そのシートの保護対象範囲に触れているか */
function touchesTarget_(sheet, top, left, bottom, right) {
  return targetRangesFor_(sheet).some(function (rg) {
    const t = rg.getRow(), l = rg.getColumn();
    return top <= t + rg.getNumRows() - 1 && bottom >= t &&
           left <= l + rg.getNumColumns() - 1 && right >= l;
  });
}

/** シートの対象範囲にある関数を map[sheetId]["r,c"] = formula に書き出す */
function captureSheetInto_(sh, map) {
  const id = String(sh.getSheetId());
  targetRangesFor_(sh).forEach(function (rg) {
    const top = rg.getRow(), left = rg.getColumn();
    const h = Math.min(rg.getNumRows(), sh.getMaxRows() - top + 1);
    const w = Math.min(rg.getNumColumns(), sh.getMaxColumns() - left + 1);
    if (h < 1 || w < 1) return;
    const f = sh.getRange(top, left, h, w).getFormulas();
    const m = map[id] || (map[id] = {});
    for (let i = 0; i < h; i++) {
      for (let j = 0; j < w; j++) {
        if (f[i][j] && f[i][j].charAt(0) === '=') m[(top + i) + ',' + (left + j)] = f[i][j];
      }
    }
  });
}

function mapToSnap_(map) {
  const snap = {};
  Object.keys(map).forEach(function (id) {
    snap[id] = Object.keys(map[id]).map(function (k) {
      const p = k.split(',');
      return [Number(p[0]), Number(p[1]), map[id][k]];
    });
  });
  return snap;
}

function captureSnapshot_() {
  const ss = SpreadsheetApp.getActive();
  const map = {};
  const warnings = [];
  FP.TARGETS.forEach(function (t) {
    if (t.sheet !== '*' && !ss.getSheetByName(t.sheet)) warnings.push('シート「' + t.sheet + '」が見つかりません');
  });
  ss.getSheets().forEach(function (sh) { captureSheetInto_(sh, map); });
  return { snap: mapToSnap_(map), warnings: warnings };
}

/**
 * 記録にまだ無い関数セル (新しく作ったシート・新しく入力した関数) を保護対象に取り込む。
 * 既に記録済みのセルは上書きしない (改ざんを正としないため)。変更があれば true。
 */
function adoptSheet_(sh, snap) {
  const id = String(sh.getSheetId());
  const map = {};
  captureSheetInto_(sh, map);
  const found = map[id];
  if (!found) return false;
  const have = {};
  (snap[id] || []).forEach(function (c) { have[c[0] + ',' + c[1]] = true; });
  let added = false;
  Object.keys(found).forEach(function (k) {
    if (have[k]) return;
    const p = k.split(',');
    (snap[id] = snap[id] || []).push([Number(p[0]), Number(p[1]), found[k]]);
    added = true;
  });
  return added;
}

/** 全シートを走査して新規関数を取り込み、削除済みシートの記録を掃除する。 */
function adoptAll_() {
  const snap = loadSnapshot_();
  const alive = {};
  let changed = false;
  SpreadsheetApp.getActive().getSheets().forEach(function (sh) {
    alive[String(sh.getSheetId())] = true;
    if (adoptSheet_(sh, snap)) changed = true;
  });
  Object.keys(snap).forEach(function (id) {
    if (!alive[id]) { delete snap[id]; changed = true; }
  });
  if (changed) saveSnapshot_(snap);
  return changed;
}

function saveSnapshot_(snap) {
  const props = PropertiesService.getDocumentProperties();
  const json = JSON.stringify(snap);
  const n = Math.max(1, Math.ceil(json.length / FP.CHUNK_SIZE));
  const oldN = Number(props.getProperty(FP.SNAP_KEY + '_N') || 0);
  const out = {};
  for (let i = 0; i < n; i++) out[FP.SNAP_KEY + '_' + i] = json.substr(i * FP.CHUNK_SIZE, FP.CHUNK_SIZE);
  out[FP.SNAP_KEY + '_N'] = String(n);
  props.setProperties(out, false);   // 上書き保存 (空の瞬間を作らない)
  for (let i = n; i < oldN; i++) props.deleteProperty(FP.SNAP_KEY + '_' + i);
}

function loadSnapshot_() {
  const props = PropertiesService.getDocumentProperties();
  const n = Number(props.getProperty(FP.SNAP_KEY + '_N') || 0);
  if (!n) return {};
  let json = '';
  for (let i = 0; i < n; i++) json += props.getProperty(FP.SNAP_KEY + '_' + i) || '';
  try { return JSON.parse(json); } catch (err) { return {}; }
}

/* ===================== 補助 ===================== */

function isPaused_() {
  return PropertiesService.getDocumentProperties().getProperty(FP.PAUSE_KEY) === '1';
}

function countCells_(snap) {
  return Object.keys(snap).reduce(function (s, k) { return s + snap[k].length; }, 0);
}

function toast_(msg) {
  try { SpreadsheetApp.getActive().toast(msg, '関数保護', 5); } catch (err) { /* ignore */ }
}

function notify_(msg) {
  try { SpreadsheetApp.getUi().alert(msg); } catch (err) { toast_(msg); }
}
