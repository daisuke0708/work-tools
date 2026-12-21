// JOA予約自動入力 テスト（モックDOM）
// 実行: npm install jsdom した環境で  node tests/test.js
// 実サイトへの登録は一切しない。
"use strict";
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const EXT = path.join(__dirname, "..");
const parse = require(path.join(EXT, "parse.js"));

let pass = 0, fail = 0;
function check(name, cond, extra) {
  if (cond) { pass++; console.log("OK  " + name); }
  else { fail++; console.log("NG  " + name + (extra ? "  " + extra : "")); }
}
function eq(name, got, want) {
  check(name, JSON.stringify(got) === JSON.stringify(want),
    "got=" + JSON.stringify(got) + " want=" + JSON.stringify(want));
}

// ---------- parse: 金額変換 ----------
eq("54000円→54", parse.parseAmount("54000"), { yen: 54000, thousand: 54, unit: "円" });
eq("54→54000円(千円単位)", parse.parseAmount("54"), { yen: 54000, thousand: 54, unit: "千円" });
eq("84,000円→84", parse.parseAmount("84,000円").thousand, 84);
check("割り切れない金額はエラー", !!parse.parseAmount("54500").error);
check("0円はエラー", !!parse.parseAmount("0").error);
check("数字でない金額はエラー", !!parse.parseAmount("abc").error);

// ---------- parse: 貼り付け ----------
{
  const r = parse.parsePasted("3661 54000\nNo.3663 84,000円");
  eq("貼り付け2件", r.items.map(i => [i.no, i.thousand]), [[3661, 54], [3663, 84]]);
  eq("貼り付けエラーなし", r.errors, []);
}
{
  const r = parse.parsePasted("3661 54000\n3661 60000");
  check("重複番号はエラー", r.errors.length === 1 && r.items.length === 1);
}

// ---------- parse: CSV ----------
{
  // ヘッダーあり・列順が逆
  const { rows } = parse.toRows("予約価格,出品番号,機種名\n54000,3661,NTPC\n84000,3663,NTPC");
  const g = parse.guessColumns(rows);
  eq("CSV列自動判定(逆順)", [g.noCol, g.amountCol, g.header], [1, 0, true]);
  const r = parse.extractItems(rows, g.noCol, g.amountCol, g.header);
  eq("CSV抽出", r.items.map(i => [i.no, i.yen]), [[3661, 54000], [3663, 84000]]);
}
{
  // ヘッダーなし2列・千円単位
  const { rows } = parse.toRows("3661,54\n3663,84");
  const g = parse.guessColumns(rows);
  const r = parse.extractItems(rows, g.noCol, g.amountCol, g.header);
  eq("CSV千円単位", r.items.map(i => [i.no, i.yen, i.unit]),
    [[3661, 54000, "千円"], [3663, 84000, "千円"]]);
}
{
  // 金額カンマ区切りがCSV区切りと混ざる
  const { rows } = parse.toRows("出品番号,予約価格\n3663,84,000");
  const g = parse.guessColumns(rows);
  const r = parse.extractItems(rows, g.noCol, g.amountCol, g.header);
  eq("CSV金額カンマ救済", r.items.map(i => [i.no, i.yen]), [[3663, 84000]]);
}
{
  // TSV（Excelコピペ）
  const { rows } = parse.toRows("出品番号\t入札額\t台数\n3661\t54000\t6");
  const g = parse.guessColumns(rows);
  const r = parse.extractItems(rows, g.noCol, g.amountCol, g.header);
  eq("TSV抽出", r.items.map(i => [i.no, i.thousand]), [[3661, 54]]);
}

// ---------- content: モックDOM ----------
function mockPage(items, opts) {
  opts = opts || {};
  const rowsHtml = items.map(it => `
    <tr>
      <td><input type="checkbox"></td>
      <td></td>
      <td><img></td>
      <td>B <a href="/JOA20/JOA20102?opend=20261222&dexhno=${it.no}">${it.no}</a></td>
      <td>セット</td><td>6</td><td>NO</td><td>NEC</td><td>NTPCセット</td>
      <td class="yoyaku">${it.reserved ? it.reserved + ",000" : ""}</td>
      <td><button class="reserve" data-no="${it.no}">予約</button>
          <button class="cancel" data-no="${it.no}" ${it.reserved ? "" : "disabled"}>取消</button></td>
    </tr>`).join("");
  const html = `<!DOCTYPE html><html><body>
    <table><tbody>${rowsHtml}</tbody></table>
    <div id="modal" style="display:none">
      <div class="dialog">
        <div>予約登録 <button id="x">×</button></div>
        <table>
          <tr><td>出品番号:</td><td id="m-no"></td></tr>
          <tr><td>機種名:</td><td>NTPCセット</td></tr>
          <tr><td>予約価格:</td><td><input type="number" id="m-price"> 000円</td></tr>
          <tr><td>スタート価格:</td><td>0円</td></tr>
          <tr><td>予約価格自動取消:</td><td><input type="checkbox" checked>5番以内に同価格で落札者がいたら自動取消</td></tr>
          <tr><td>設定番号:</td><td><input type="text" name="SettingNo" id="m-setting" readonly></td></tr>
        </table>
        <button id="m-close">閉じる</button>
        <button id="m-submit">予約登録</button>
      </div>
    </div>
    <!-- 非表示の重複ボタン（実サイトにある可能性への対策確認） -->
    <div style="display:none"><button>予約登録</button></div>
    <script>
      window.__registered = [];
      document.querySelectorAll('.reserve').forEach(function(btn){
        btn.addEventListener('click', function(){
          var no = ${opts.modalNoOverride ? "9999" : "parseInt(btn.dataset.no, 10)"};
          document.getElementById('m-no').textContent = 'B' + no;
          document.getElementById('m-setting').value = no;
          document.getElementById('m-price').value = '';
          document.getElementById('modal').style.display = 'block';
        });
      });
      document.getElementById('m-submit').addEventListener('click', function(){
        var no = parseInt(document.getElementById('m-setting').value, 10);
        var price = document.getElementById('m-price').value;
        window.__registered.push({no: no, price: price});
        ${opts.neverReflect ? "" : `
        var cancel = document.querySelector('.cancel[data-no="' + no + '"]');
        if (cancel) cancel.disabled = false;
        `}
        document.getElementById('modal').style.display = 'none';
      });
      document.getElementById('m-close').addEventListener('click', function(){
        document.getElementById('modal').style.display = 'none';
      });
    </script>
  </body></html>`;
  const dom = new JSDOM(html, {
    url: "https://joac.jupiter.ac/JOA20/JOA20101?opend=20261222",
    runScripts: "dangerously",
  });
  const src = fs.readFileSync(path.join(EXT, "content.js"), "utf8");
  dom.window.eval(src);
  dom.window.JoaCore._setDelay(10);
  return dom;
}

async function main() {
  // 正常系: 2件登録、入力値は千円単位
  {
    const dom = mockPage([{ no: 3661 }, { no: 3663 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("正常系: 全件完了", job.status, "done");
    eq("正常系: 登録内容(千円単位)", dom.window.__registered,
      [{ no: 3661, price: "54" }, { no: 3663, price: "84" }]);
  }

  // 行特定: dexhno前方一致の誤認をしない (3661 vs 36610)
  {
    const dom = mockPage([{ no: 36610 }, { no: 3661 }]);
    const core = dom.window.JoaCore;
    const row = core.findRow(3661);
    check("行特定: 3661と36610を区別",
      !!row && row.textContent.includes("3661") && !row.querySelector('a[href*="dexhno=36610"]'));
  }

  // 異常: すでに予約済み → 停止し、後続を処理しない
  {
    const dom = mockPage([{ no: 3661, reserved: 50 }, { no: 3663 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("予約済み: 停止", job.status, "stopped");
    eq("予約済み: 登録なし", dom.window.__registered, []);
    check("予約済み: 理由あり", /予約済み/.test(job.stopReason || ""));
  }

  // 異常: モーダルの番号不一致 → 入力せず停止
  {
    const dom = mockPage([{ no: 3661 }], { modalNoOverride: true });
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("番号不一致: 停止", job.status, "stopped");
    eq("番号不一致: 登録なし", dom.window.__registered, []);
  }

  // 異常: 登録後に反映されない → 停止
  {
    const dom = mockPage([{ no: 3661 }, { no: 3663 }], { neverReflect: true });
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("反映なし: 停止", job.status, "stopped");
    check("反映なし: 理由あり", /確認できません/.test(job.stopReason || ""));
    eq("反映なし: 1件目で止まる", dom.window.__registered.length, 1);
  }

  // 異常: 行が無い（絞り込み後も無い想定 navigatedFor 済み）→ 停止
  {
    const dom = mockPage([{ no: 3661 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 9999, yen: 10000, thousand: 10 }],
      index: 0, results: {}, status: "running", navigatedFor: 9999,
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("行なし: 停止", job.status, "stopped");
    check("行なし: 理由あり", /見つかりません/.test(job.stopReason || ""));
  }

  // 再開: 登録クリックで再読み込みされた想定
  // (submitting フラグあり＋1件目が予約済み → 完了として2件目へ進む)
  {
    const dom = mockPage([{ no: 3661, reserved: 54 }, { no: 3663 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running", submitting: 3661,
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("再開: 全件完了", job.status, "done");
    eq("再開: 1件目は完了扱い", job.results[3661] && job.results[3661].status, "done");
    eq("再開: 登録は2件目のみ", dom.window.__registered,
      [{ no: 3663, price: "84" }]);
    eq("再開: submitting解除", job.submitting, null);
  }

  // 再開: submitting フラグありだが未予約（登録が通っていなかった）→ 通常処理
  {
    const dom = mockPage([{ no: 3661 }, { no: 3663 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running", submitting: 3661,
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("再開(未登録): 全件完了", job.status, "done");
    eq("再開(未登録): 2件とも登録", dom.window.__registered,
      [{ no: 3661, price: "54" }, { no: 3663, price: "84" }]);
  }

  console.log("\n" + pass + " passed, " + fail + " failed");
  process.exit(fail ? 1 : 0);
}

main().catch(e => { console.error(e); process.exit(1); });
