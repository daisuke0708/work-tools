// Code.gs のロジックを、Googleスプレッドシート互換のモックで検証するテスト (node test.js)
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

/* ---------- モック ---------- */
function colNum(s) { let n = 0; for (const ch of s) n = n * 26 + ch.charCodeAt(0) - 64; return n; }
function parseA1(a) {
  const col = /^([A-Z]+):([A-Z]+)$/.exec(a);
  if (col) return [1, colNum(col[1]), 1000, colNum(col[2]) - colNum(col[1]) + 1];
  const m = /^([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$/.exec(a);
  const c1 = colNum(m[1]), r1 = +m[2];
  const c2 = m[3] ? colNum(m[3]) : c1, r2 = m[4] ? +m[4] : r1;
  return [r1, c1, r2 - r1 + 1, c2 - c1 + 1];
}
class Range {
  constructor(sh, r, c, h, w) { Object.assign(this, { sh, r, c, h, w }); }
  getSheet() { return this.sh; } getRow() { return this.r; } getColumn() { return this.c; }
  getNumRows() { return this.h; } getNumColumns() { return this.w; }
  getFormulas() {
    return Array.from({ length: this.h }, (_, i) => Array.from({ length: this.w }, (_, j) => {
      const x = this.sh.cells[(this.r + i) + ',' + (this.c + j)];
      return x && x.f ? x.f : '';
    }));
  }
  setFormulas(arr) {
    this.sh.setFormulaCalls++;
    arr.forEach((row, i) => row.forEach((f, j) => { this.sh.cells[(this.r + i) + ',' + (this.c + j)] = { f }; }));
  }
}
class Sheet {
  constructor(id, name) { this.id = id; this.name = name; this.cells = {}; this.setFormulaCalls = 0; }
  getSheetId() { return this.id; } getName() { return this.name; } getMaxRows() { return 1000; } getMaxColumns() { return 26; }
  getRange(a, c, h, w) { return a && typeof a === 'string' ? new Range(this, ...parseA1(a)) : new Range(this, a, c, h, w); }
  getDataRange() {
    const ks = Object.keys(this.cells).map(k => k.split(',').map(Number));
    if (!ks.length) return new Range(this, 1, 1, 1, 1);
    const r = ks.map(k => k[0]), c = ks.map(k => k[1]);
    return new Range(this, 1, 1, Math.max(...r), Math.max(...c));
  }
  put(a1, content) { const [r, c] = parseA1(a1); this.cells[r + ',' + c] = content[0] === '=' ? { f: content } : { v: content }; }
  get(a1) { const [r, c] = parseA1(a1); const x = this.cells[r + ',' + c]; return x ? (x.f || x.v) : ''; }
  // ユーザー操作(貼り付け/削除)を再現し、onEdit を発火させる
  userPaste(a1, grid) {
    const [r, c] = parseA1(a1);
    grid.forEach((row, i) => row.forEach((v, j) => {
      this.cells[(r + i) + ',' + (c + j)] = v === '' ? undefined : (String(v)[0] === '=' ? { f: v } : { v });
      if (v === '') delete this.cells[(r + i) + ',' + (c + j)];
    }));
    ctx.handleEdit({ range: new Range(this, r, c, grid.length, grid[0].length) });
  }
}
const store = {};
const s1 = new Sheet(11, 'Sheet1'), s2 = new Sheet(22, 'Sheet2');
const all = [s1, s2];
const ctx = {
  console,
  PropertiesService: { getDocumentProperties: () => ({
    getProperty: k => (k in store ? store[k] : null),
    setProperty: (k, v) => { store[k] = v; },
    deleteProperty: k => { delete store[k]; },
    setProperties: (o) => Object.assign(store, o),
  }) },
  LockService: { getDocumentLock: () => ({ waitLock() {}, tryLock: () => true, releaseLock() {} }) },
  SpreadsheetApp: { getActive: () => ({ getSheets: () => all, getSheetByName: n => all.find(s => s.name === n), toast() {} }), getUi: () => { throw new Error('no ui'); } },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('Code.gs', 'utf8'), ctx);
const run = code => vm.runInContext(code, ctx);
run("FP.TARGETS = [{ sheet: '*', range: null }]");   // 旧テストは全範囲対象

/* ---------- 初期データ ---------- */
for (let i = 1; i <= 5; i++) { s1.put('A' + i, String(i * 10)); s1.put('B' + i, `=A${i}*2`); }
s1.put('C1', '=SUM(B1:B5)'); s1.put('D1', 'メモ');
s2.put('E1', '=Sheet1!C1'); s2.put('A1', '入力欄');
const before1 = JSON.stringify(s1.cells), beforeS2 = JSON.stringify(s2.cells);

assert.strictEqual(run('registerProtection()'), 7);
assert.strictEqual(JSON.stringify(s1.cells), before1, '登録でシートが変化してはならない');
assert.strictEqual(JSON.stringify(s2.cells), beforeS2);

let n = 0; const ok = name => console.log('PASS ' + (++n) + '. ' + name);

// 1 単一セル上書き
s1.userPaste('B3', [['999']]);
assert.strictEqual(s1.get('B3'), '=A3*2'); ok('関数セルへの値の上書きが復元される');

// 2 削除
s1.userPaste('C1', [['']]);
assert.strictEqual(s1.get('C1'), '=SUM(B1:B5)'); ok('関数セルの削除が復元される');

// 3 別の関数での上書き
s1.userPaste('B2', [['=A1+1']]);
assert.strictEqual(s1.get('B2'), '=A2*2'); ok('別の関数での上書きが元の関数に戻る');

// 4 複数セル一括「値のみ貼り付け」 A1:D5 (入力セルと関数セルが混在)
s1.setFormulaCalls = 0;
const grid = Array.from({ length: 5 }, (_, i) => [`新${i + 1}`, String(i), `x${i}`, `y${i}`]);
s1.userPaste('A1', grid);
for (let i = 1; i <= 5; i++) assert.strictEqual(s1.get('B' + i), `=A${i}*2`);
assert.strictEqual(s1.get('C1'), '=SUM(B1:B5)');
assert.strictEqual(s1.get('A1'), '新1'); assert.strictEqual(s1.get('A5'), '新5');
assert.strictEqual(s1.get('D1'), 'y0'); assert.strictEqual(s1.get('C3'), 'x2');
ok('複数セル貼り付け: セルごとの正しい関数が復元され、入力セルは貼り付け値のまま');
console.log('   (setFormulas呼び出し: ' + s1.setFormulaCalls + ' 回 / 復元セル 6 個)');

// 5 ずれたコピー (B1:B5 をコピーして B2 に貼る想定)
s1.userPaste('B2', [['=A2*2'], ['=A3*2'], ['=A4*2'], ['=A5*2'], ['=A6*2']]);
assert.strictEqual(s1.get('B2'), '=A2*2'); assert.strictEqual(s1.get('B5'), '=A5*2');
assert.strictEqual(s1.get('B6'), '=A6*2'); // 非保護セルなので貼り付けた内容のまま
ok('ずれた貼り付けでも保護セルは自セルの関数に戻り、保護外セルは影響を受けない');

// 6 通常入力セル
s1.userPaste('A1', [['自由入力']]); assert.strictEqual(s1.get('A1'), '自由入力');
s2.userPaste('A1', [['編集OK']]); assert.strictEqual(s2.get('A1'), '編集OK');
ok('通常の入力セルは従来どおり編集できる');

// 7 別シートの関数
s2.userPaste('E1', [['0']]); assert.strictEqual(s2.get('E1'), '=Sheet1!C1');
ok('別シートの関数も復元される');

// 8 onEdit が発火しない変更 → スイープで復元
s1.cells['2,2'] = { v: 'silent' };
run('sweepAll()'); assert.strictEqual(s1.get('B2'), '=A2*2');
ok('onEdit 未発火の変更も定期スイープで復元される');

// 9 一時停止
run('pauseProtection()');
s1.userPaste('B4', [['=A4*3']]); assert.strictEqual(s1.get('B4'), '=A4*3');
run('resumeProtection()');
s1.userPaste('B4', [['5']]); assert.strictEqual(s1.get('B4'), '=A4*3');
ok('一時停止中は編集でき、再開後は新しい関数が基準になる');

// 10 行挿入でスナップショット再取得
s1.cells = Object.fromEntries(Object.entries(s1.cells).map(([k, v]) => {
  const [r, c] = k.split(',').map(Number); return [(r >= 2 ? r + 1 : r) + ',' + c, v];
}));
ctx.handleChange({ changeType: 'INSERT_ROW' });
s1.userPaste('B3', [['0']]); assert.strictEqual(s1.get('B3'), '=A4*3'.replace('A4*3', 'A2*2'));
ok('行挿入後は位置を再記録し、誤った関数で上書きしない (見た目の位置の式を復元)');

/* ---------- 追加: 全シートのM列 + 今後作るシート ---------- */
run("FP.TARGETS = [{ sheet: '*', range: 'M:M' }]");
const t1 = new Sheet(31, '2026.10月5回目資料'), t2 = new Sheet(32, '2026.10月4回目資料');
all.length = 0; all.push(t1, t2);
Object.keys(store).forEach(k => delete store[k]);
for (const sh of [t1, t2]) { for (let i = 9; i <= 12; i++) { sh.put('J' + i, '35000'); sh.put('K' + i, '5'); sh.put('M' + i, `=J${i}*K${i}`); } sh.put('M7', '=SUM(M9:M12)'); sh.put('O7', '=1+1'); sh.put('M8', '合計金額'); }
run('registerProtection()');
t1.userPaste('M10', [['0']]); assert.strictEqual(t1.get('M10'), '=J10*K10');
t2.userPaste('M7', [['']]); assert.strictEqual(t2.get('M7'), '=SUM(M9:M12)');
t1.userPaste('O7', [['x']]); assert.strictEqual(t1.get('O7'), 'x');
t1.userPaste('J9', [['99']]); assert.strictEqual(t1.get('J9'), '99');
ok('全シートのM列の関数だけ保護され、M列以外・見出し・入力セルは編集できる');

t1.userPaste('M8', [['見出し変更']]); assert.strictEqual(t1.get('M8'), '見出し変更');
t1.userPaste('J9', [['1'], ['2'], ['3'], ['4']]);
t1.userPaste('L9', [['a', '1', 'b']]); assert.strictEqual(t1.get('L9'), 'a');
t2.userPaste('M9', [['=J9*K9*100'], ['0'], ['0'], ['']]);
assert.deepStrictEqual([9, 10, 11, 12].map(i => t2.get('M' + i)), [9, 10, 11, 12].map(i => `=J${i}*K${i}`));
ok('M列を含む複数セル貼り付けでも、行ごとに正しい式へ復元される');

// 新シート(複製): 複製直後に onChange で自動登録
const t3 = new Sheet(33, '2026.11月1回目資料');
for (let i = 9; i <= 12; i++) { t3.put('J' + i, '1'); t3.put('K' + i, '1'); t3.put('M' + i, `=J${i}*K${i}`); }
all.push(t3);
ctx.handleChange({ changeType: 'INSERT_GRID' });
t3.userPaste('M11', [['5']]); assert.strictEqual(t3.get('M11'), '=J11*K11');
ok('複製・追加したシートは INSERT_GRID で自動的に保護対象になる');

// 空の新規シートに後から関数を入力 → 編集時に取り込まれ、その後は保護される
const t4 = new Sheet(34, '2026.11月2回目資料'); all.push(t4);
ctx.handleChange({ changeType: 'INSERT_GRID' });
t4.userPaste('M9', [['=J9*K9']]); assert.strictEqual(t4.get('M9'), '=J9*K9');
t4.userPaste('M9', [['0']]); assert.strictEqual(t4.get('M9'), '=J9*K9');
ok('空のシートに後から入力したM列の関数も、入力後は保護される');

// onEdit も onChange も発火しなかった場合 → スイープで取り込み
const t5 = new Sheet(35, '2026.11月3回目資料'); all.push(t5);
t5.put('M9', '=J9*K9');
run('sweepAll()');
t5.userPaste('M9', [['0']]); assert.strictEqual(t5.get('M9'), '=J9*K9');
ok('トリガー未発火の新シートも定期スイープで取り込まれる');

// 取り込みは既存の記録を上書きしない
t1.cells['10,13'] = { f: '=999' };            // 無通知で改ざん
run('sweepAll()'); assert.strictEqual(t1.get('M10'), '=J10*K10');
ok('新規取り込みが、記録済みの式を改ざん後の内容で上書きしない');

// シート削除 → 記録の掃除
all.splice(all.indexOf(t5), 1); ctx.handleChange({ changeType: 'REMOVE_GRID' });
assert.ok(!(String(t5.id) in JSON.parse(ctx.PropertiesService.getDocumentProperties().getProperty('FP_SNAPSHOT_0'))));
ok('削除されたシートの記録は掃除される');

console.log('\n全テスト合格 (' + n + ' 件)');
