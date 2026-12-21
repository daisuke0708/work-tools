// JOA予約自動入力: CSV/貼り付けテキストの解析（popupとテストで共用）
// 金額の扱い:
//   - 1000以上の数値 = 円単位。1000で割り切れないものはエラー。
//   - 1000未満の数値 = 千円単位（54 → 54,000円）。確認表示で明示する。
(function (root) {
  "use strict";

  // CSV/TSV 1行を分割（ダブルクォート対応）
  function splitRow(line, delim) {
    var cells = [], cur = "", inQ = false;
    for (var i = 0; i < line.length; i++) {
      var c = line[i];
      if (inQ) {
        if (c === '"') {
          if (line[i + 1] === '"') { cur += '"'; i++; }
          else inQ = false;
        } else cur += c;
      } else if (c === '"') {
        inQ = true;
      } else if (c === delim) {
        cells.push(cur); cur = "";
      } else cur += c;
    }
    cells.push(cur);
    return cells.map(function (s) { return s.trim(); });
  }

  function detectDelim(lines) {
    var sample = lines.slice(0, 5).join("\n");
    var tabs = (sample.match(/\t/g) || []).length;
    var commas = (sample.match(/,/g) || []).length;
    // 金額のカンマ区切り(84,000)を区切りと誤認しないよう、タブがあればタブ優先
    if (tabs > 0) return "\t";
    return ",";
  }

  function toRows(text) {
    var lines = String(text || "")
      .replace(/^\uFEFF/, "")
      .split(/\r\n|\r|\n/)
      .filter(function (l) { return l.trim() !== ""; });
    if (!lines.length) return { rows: [], delim: "," };
    var delim = detectDelim(lines);
    var rows = lines.map(function (l) { return splitRow(l, delim); });
    // カンマ区切りで金額が 84,000 のように割れた行を救済:
    // セル数が他の行より多く、隣接セルが「数字」+「000」形式なら結合する
    if (delim === ",") {
      rows = rows.map(function (cells) {
        var out = [];
        for (var i = 0; i < cells.length; i++) {
          if (
            i + 1 < cells.length &&
            /^\d{1,3}$/.test(cells[i]) &&
            /^\d{3}(円)?$/.test(cells[i + 1]) &&
            out.length >= 1
          ) {
            out.push(cells[i] + cells[i + 1].replace(/円$/, ""));
            i++;
          } else out.push(cells[i]);
        }
        return out;
      });
    }
    return { rows: rows, delim: delim };
  }

  var NO_HINT = /(出品|番号|No\.?|no\.?|№|セット)/;
  var AMOUNT_HINT = /(予約価格|入札額|入札金額|入札単価|金額|価格|単価|円)/;

  function isHeaderRow(cells) {
    return cells.some(function (c) { return NO_HINT.test(c) || AMOUNT_HINT.test(c); }) &&
      !cells.some(function (c) { return /^\d{3,6}$/.test(c.replace(/[,\s円]/g, "")); });
  }

  // 列の自動判定。戻り値 {noCol, amountCol, header:boolean}
  function guessColumns(rows) {
    if (!rows.length) return { noCol: 0, amountCol: 1, header: false };
    var first = rows[0];
    if (isHeaderRow(first)) {
      var noCol = -1, amountCol = -1;
      first.forEach(function (c, i) {
        if (noCol < 0 && /(出品番号|出品No|番号)/.test(c)) noCol = i;
        if (amountCol < 0 && /(予約価格|入札額|入札金額|金額|価格)/.test(c)) amountCol = i;
      });
      if (noCol < 0) first.forEach(function (c, i) { if (noCol < 0 && NO_HINT.test(c)) noCol = i; });
      if (amountCol < 0) first.forEach(function (c, i) { if (amountCol < 0 && i !== noCol && AMOUNT_HINT.test(c)) amountCol = i; });
      return {
        noCol: noCol >= 0 ? noCol : 0,
        amountCol: amountCol >= 0 ? amountCol : (noCol === 0 ? 1 : 0),
        header: true,
      };
    }
    // ヘッダーなし: 2列なら [番号, 金額]。3列以上は「3〜6桁の整数が多い列」を番号列、
    // 「1000以上の数値 or 金額らしい列」を金額列と推定する
    var width = Math.max.apply(null, rows.map(function (r) { return r.length; }));
    if (width <= 2) return { noCol: 0, amountCol: 1, header: false };
    var scores = [];
    for (var col = 0; col < width; col++) {
      var noLike = 0, amtLike = 0, n = 0;
      rows.forEach(function (r) {
        var v = (r[col] || "").replace(/[,\s円¥]/g, "");
        if (!/^\d+$/.test(v)) return;
        n++;
        var num = parseInt(v, 10);
        if (v.length >= 3 && v.length <= 6 && num < 100000) noLike++;
        if (num >= 1000) amtLike++;
      });
      scores.push({ col: col, noLike: noLike, amtLike: amtLike, n: n });
    }
    var noCol2 = scores.slice().sort(function (a, b) { return b.noLike - a.noLike; })[0].col;
    var rest = scores.filter(function (s) { return s.col !== noCol2; });
    var amountCol2 = rest.slice().sort(function (a, b) { return b.amtLike - a.amtLike; })[0].col;
    return { noCol: noCol2, amountCol: amountCol2, header: false };
  }

  function parseAmount(raw) {
    var s = String(raw == null ? "" : raw).trim()
      .replace(/[¥￥\s]/g, "")
      .replace(/円$/, "")
      .replace(/,/g, "");
    if (!/^\d+$/.test(s)) return { error: "金額が数字ではありません: 「" + raw + "」" };
    var n = parseInt(s, 10);
    if (n === 0) return { error: "金額が0です" };
    if (n < 1000) {
      // 千円単位として扱う
      return { yen: n * 1000, thousand: n, unit: "千円" };
    }
    if (n % 1000 !== 0) {
      return { error: "金額 " + n.toLocaleString() + "円 は1,000円単位で割り切れません" };
    }
    return { yen: n, thousand: n / 1000, unit: "円" };
  }

  function parseItemNo(raw) {
    var s = String(raw == null ? "" : raw).trim()
      .replace(/^(No\.?|no\.?|№|#)\s*/i, "")
      .replace(/^[A-Za-z]\s+/, "") // 「B 3661」形式
      .replace(/[,\s]/g, "");
    if (!/^\d{1,6}$/.test(s)) return { error: "出品番号が数字ではありません: 「" + raw + "」" };
    return { no: parseInt(s, 10) };
  }

  // rows + 列指定 → {items:[{no, yen, thousand, unit, rawNo, rawAmount}], errors:[...]}
  function extractItems(rows, noCol, amountCol, header) {
    var items = [], errors = [], seen = {};
    var start = header ? 1 : 0;
    for (var i = start; i < rows.length; i++) {
      var cells = rows[i];
      var rawNo = cells[noCol], rawAmt = cells[amountCol];
      if ((rawNo == null || rawNo === "") && (rawAmt == null || rawAmt === "")) continue;
      var lineNo = i + 1;
      var pNo = parseItemNo(rawNo);
      if (pNo.error) { errors.push(lineNo + "行目: " + pNo.error); continue; }
      var pAmt = parseAmount(rawAmt);
      if (pAmt.error) { errors.push(lineNo + "行目 (No." + pNo.no + "): " + pAmt.error); continue; }
      if (seen[pNo.no]) {
        errors.push(lineNo + "行目: 出品番号 " + pNo.no + " が重複しています");
        continue;
      }
      seen[pNo.no] = true;
      items.push({
        no: pNo.no, yen: pAmt.yen, thousand: pAmt.thousand, unit: pAmt.unit,
        rawNo: rawNo, rawAmount: rawAmt,
      });
    }
    return { items: items, errors: errors };
  }

  // 貼り付け用: 「3661 54000」「No.3663 84,000円」等を1行ずつ解釈
  function parsePasted(text) {
    var lines = String(text || "").split(/\r\n|\r|\n/)
      .map(function (l) { return l.trim(); })
      .filter(Boolean);
    // タブ/カンマ区切りの表らしい場合はCSVとして扱う
    var tableLike = lines.some(function (l) { return l.indexOf("\t") >= 0; }) ||
      (lines.length > 1 && lines.every(function (l) { return (l.match(/,/g) || []).length >= 1; }) &&
        lines.some(function (l) { return NO_HINT.test(l) || AMOUNT_HINT.test(l); }));
    if (tableLike) {
      var t = toRows(text);
      var g = guessColumns(t.rows);
      var r = extractItems(t.rows, g.noCol, g.amountCol, g.header);
      r.guess = g;
      return r;
    }
    var items = [], errors = [], seen = {};
    lines.forEach(function (line, idx) {
      // 「84,000円」のカンマを消してから数字を拾う
      var cleaned = line.replace(/(\d),(?=\d{3}\b)/g, "$1");
      var nums = cleaned.match(/\d+/g) || [];
      if (nums.length < 2) {
        errors.push((idx + 1) + "行目: 番号と金額が読み取れません: 「" + line + "」");
        return;
      }
      var pNo = parseItemNo(nums[0]);
      var pAmt = parseAmount(nums[nums.length - 1]);
      if (pNo.error) { errors.push((idx + 1) + "行目: " + pNo.error); return; }
      if (pAmt.error) { errors.push((idx + 1) + "行目 (No." + pNo.no + "): " + pAmt.error); return; }
      if (seen[pNo.no]) {
        errors.push((idx + 1) + "行目: 出品番号 " + pNo.no + " が重複しています");
        return;
      }
      seen[pNo.no] = true;
      items.push({
        no: pNo.no, yen: pAmt.yen, thousand: pAmt.thousand, unit: pAmt.unit,
        rawNo: nums[0], rawAmount: nums[nums.length - 1],
      });
    });
    return { items: items, errors: errors };
  }

  var api = {
    toRows: toRows,
    guessColumns: guessColumns,
    extractItems: extractItems,
    parsePasted: parsePasted,
    parseAmount: parseAmount,
    parseItemNo: parseItemNo,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.JoaParse = api;
})(typeof self !== "undefined" ? self : this);
