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
  // 取消要素の形式パターン: button-disabled（既定）/ a-class / aria
  const cancelHtml = it => {
    if (opts.cancelKind === "a-class") {
      return `<a class="cancel btn btn-danger${it.reserved ? "" : " disabled"}" data-no="${it.no}">取消</a>`;
    }
    if (opts.cancelKind === "aria") {
      return `<button class="cancel" data-no="${it.no}" aria-disabled="${it.reserved ? "false" : "true"}">取消</button>`;
    }
    return `<button class="cancel" data-no="${it.no}" ${it.reserved ? "" : "disabled"}>取消</button>`;
  };
  const rowsHtml = items.map(it => `
    <tr>
      <td><input type="checkbox"></td>
      <td></td>
      <td><img></td>
      <td>B <a href="/JOA20/JOA20102?opend=20261222&dexhno=${it.no}">${it.no}</a></td>
      <td>セット</td><td>6</td><td>NO</td><td>NEC</td><td>NTPCセット</td>
      <td class="yoyaku">${it.reserved ? it.reserved + ",000" : ""}</td>
      <td><button class="reserve" data-no="${it.no}">予約</button>
          ${cancelHtml(it)}</td>
    </tr>`).join("");
  const html = `<!DOCTYPE html><html><body>
    <table><thead><tr><th></th><th>自社</th><th>画像</th><th>出品番号</th>
      <th>構成</th><th>総数</th><th>状態</th><th>メーカー</th><th>商品名</th>
      <th>予約</th><th>予約操作</th></tr></thead>
      <tbody>${rowsHtml}</tbody></table>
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
        if (cancel) {
          cancel.disabled = false;
          cancel.removeAttribute('disabled');
          cancel.removeAttribute('aria-disabled');
          cancel.classList.remove('disabled');
          var cell = cancel.closest('td').previousElementSibling;
          if (cell) cell.textContent = price + ',000';
        }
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

  // 異常: 1件目がすでに予約済み → その件だけ×にして2件目を登録する
  {
    const dom = mockPage([{ no: 3661, reserved: 50 }, { no: 3663 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("予約済み: 全体は完了まで進む", job.status, "done");
    eq("予約済み: 1件目は×", job.results[3661] && job.results[3661].status, "failed");
    check("予約済み: 理由あり", /予約済み/.test(job.results[3661].msg || ""));
    eq("予約済み: 2件目は登録される", dom.window.__registered,
      [{ no: 3663, price: "84" }]);
    eq("予約済み: 2件目は○", job.results[3663] && job.results[3663].status, "done");
  }

  // 異常: モーダルの番号不一致 → 入力せず、その件だけ×
  {
    const dom = mockPage([{ no: 3661 }], { modalNoOverride: true });
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("番号不一致: 全体は完了まで進む", job.status, "done");
    eq("番号不一致: その件は×", job.results[3661] && job.results[3661].status, "failed");
    eq("番号不一致: 登録なし", dom.window.__registered, []);
  }

  // 異常: 登録後に反映されない → その件だけ×にして次へ進む（再試行しない）
  {
    const dom = mockPage([{ no: 3661 }, { no: 3663 }], { neverReflect: true });
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("反映なし: 全体は完了まで進む", job.status, "done");
    eq("反映なし: 1件目は×", job.results[3661] && job.results[3661].status, "failed");
    check("反映なし: 理由あり", /確認できません/.test(job.results[3661].msg || ""));
    eq("反映なし: 2件目も処理される", dom.window.__registered.length, 2);
    eq("反映なし: submitting解除", job.submitting, null);
  }

  // 異常: 行が無い（絞り込み後も無い想定 navigatedFor 済み）→ その件だけ×
  {
    const dom = mockPage([{ no: 3661 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 9999, yen: 10000, thousand: 10 }],
      index: 0, results: {}, status: "running", navigatedFor: 9999,
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("行なし: 全体は完了まで進む", job.status, "done");
    eq("行なし: その件は×", job.results[9999] && job.results[9999].status, "failed");
    check("行なし: 理由あり", /見つかりません/.test(job.results[9999].msg || ""));
  }

  // 異常: 1件目が見つからない → ×にして2件目を登録する
  {
    const dom = mockPage([{ no: 3663 }]);
    const core = dom.window.JoaCore;
    const job = {
      items: [{ no: 9999, yen: 10000, thousand: 10 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running", navigatedFor: 9999,
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("行なし→次へ: 全体は完了まで進む", job.status, "done");
    eq("行なし→次へ: 1件目は×", job.results[9999] && job.results[9999].status, "failed");
    eq("行なし→次へ: 2件目は登録される", dom.window.__registered,
      [{ no: 3663, price: "84" }]);
    eq("行なし→次へ: 2件目は○", job.results[3663] && job.results[3663].status, "done");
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

  // 誤判定対策: 取消要素の形式が違っても、未予約は未予約と判定する
  for (const kind of ["a-class", "aria", "button-disabled"]) {
    const dom = mockPage([{ no: 3661 }, { no: 3663 }], { cancelKind: kind });
    const core = dom.window.JoaCore;
    check(`未予約判定(${kind}): 予約済みでない`,
      core.isAlreadyReserved(core.findRow(3661)) === false);
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq(`未予約判定(${kind}): 2件とも登録`, dom.window.__registered,
      [{ no: 3661, price: "54" }, { no: 3663, price: "84" }]);
    eq(`未予約判定(${kind}): 全件完了`, job.status, "done");
  }

  // 誤判定対策: 予約列が空欄なら、取消が有効に見えても未予約を優先
  {
    const dom = mockPage([{ no: 3661, reserved: 50 }], { cancelKind: "a-class" });
    const core = dom.window.JoaCore;
    const row = core.findRow(3661);
    row.querySelector("td.yoyaku").textContent = "";
    check("予約列空欄優先: 未予約と判定", core.isAlreadyReserved(row) === false);
    const d = core.reservedDetail(row);
    check("詳細記録: tag/class/予約列を含む",
      d.text.includes("tag=A") && d.text.includes("予約列="), d.text);
  }

  // 予約済み（取消有効＋予約列金額）: ×記録して次へ進む（a要素形式でも）
  {
    const dom = mockPage([{ no: 3661, reserved: 50 }, { no: 3663 }],
      { cancelKind: "a-class" });
    const core = dom.window.JoaCore;
    check("予約済み判定(a-class): 予約済み",
      core.isAlreadyReserved(core.findRow(3661)) === true);
    const job = {
      items: [{ no: 3661, yen: 54000, thousand: 54 }, { no: 3663, yen: 84000, thousand: 84 }],
      index: 0, results: {}, status: "running",
    };
    await core.storageSet(job);
    await core.runJob(job);
    eq("予約済み(a-class): 1件目は×", job.results[3661] && job.results[3661].status, "failed");
    check("予約済み(a-class): 詳細が残る",
      /tag=A/.test(job.results[3661].msg || "") &&
      /予約列=/.test(job.results[3661].msg || ""), job.results[3661].msg);
    eq("予約済み(a-class): 2件目は登録", dom.window.__registered,
      [{ no: 3663, price: "84" }]);
  }


  // 自己再読み込み: ディスク上の版が新しければ reload する
  {
    const dom = mockPage([{ no: 3661 }]);
    const core = dom.window.JoaCore;
    let reloaded = 0, guardVal = null;
    const deps = {
      currentVersion: "1.2",
      fetchVersion: () => Promise.resolve("1.3"),
      isRunning: () => Promise.resolve(false),
      reload: () => { reloaded++; },
      guard: { get: () => guardVal, set: v => { guardVal = v; } },
    };
    eq("自己再読み込み: 新しい版でreload", await core.checkForUpdate(deps), true);
    eq("自己再読み込み: reload1回", reloaded, 1);
    check("自己再読み込み: ガード記録", /^1\.3@\d+$/.test(guardVal || ""), guardVal);
    // 同じ版への再試行はガードで止まる（無限ループ防止）
    eq("自己再読み込み: 同じ版は繰り返さない",
      await core.checkForUpdate(deps), false);
    eq("自己再読み込み: reloadは増えない", reloaded, 1);
  }

  // 自己再読み込み: 版が同じなら reload しない
  {
    const dom = mockPage([{ no: 3661 }]);
    const core = dom.window.JoaCore;
    let reloaded = 0;
    const r = await core.checkForUpdate({
      currentVersion: "1.2",
      fetchVersion: () => Promise.resolve("1.2"),
      isRunning: () => Promise.resolve(false),
      reload: () => { reloaded++; },
      guard: { get: () => null, set: () => {} },
    });
    eq("自己再読み込み: 同じ版はfalse", r, false);
    eq("自己再読み込み: 同じ版はreloadなし", reloaded, 0);
  }

  // 自己再読み込み: 実行中ジョブがある間は見送る
  {
    const dom = mockPage([{ no: 3661 }]);
    const core = dom.window.JoaCore;
    let reloaded = 0;
    const r = await core.checkForUpdate({
      currentVersion: "1.2",
      fetchVersion: () => Promise.resolve("1.3"),
      isRunning: () => Promise.resolve(true),
      reload: () => { reloaded++; },
      guard: { get: () => null, set: () => {} },
    });
    eq("自己再読み込み: 実行中はfalse", r, false);
    eq("自己再読み込み: 実行中はreloadなし", reloaded, 0);
  }

  // 自己再読み込み: version.json が読めなければ何もしない
  {
    const dom = mockPage([{ no: 3661 }]);
    const core = dom.window.JoaCore;
    let reloaded = 0;
    const r = await core.checkForUpdate({
      currentVersion: "1.2",
      fetchVersion: () => Promise.reject(new Error("no file")),
      isRunning: () => Promise.resolve(false),
      reload: () => { reloaded++; },
      guard: { get: () => null, set: () => {} },
    });
    eq("自己再読み込み: 取得失敗はfalse", r, false);
    eq("自己再読み込み: 取得失敗はreloadなし", reloaded, 0);
    eq("版比較: 1.10 > 1.9", core.compareVersion("1.10", "1.9"), 1);
    eq("版比較: 1.2 = 1.2.0", core.compareVersion("1.2", "1.2.0"), 0);
  }

  console.log("\n" + pass + " passed, " + fail + " failed");
  process.exit(fail ? 1 : 0);
}

main().catch(e => { console.error(e); process.exit(1); });
