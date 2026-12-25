// kintone の納品書発行アプリで、(必要なら)レコードを作ってから、「納品書PDF出力」ボタンを1回押す。
// 出荷連絡ジェネレーターが開いたとき(アドレスの末尾に shukka=... が付いているとき)だけ動く。普段のkintoneの操作には触れない。
//   #shukka=create&invoice=請求書番号 : 新しいレコードの画面で、請求書番号を入れて「取得」→「保存」→ そのレコードで「納品書PDF出力」
//   #shukka=1                        : 開いたレコードで「納品書PDF出力」
(function () {
  const params = new URLSearchParams((location.hash || '').replace(/^#/, ''));
  const mode = params.get('shukka');
  let pend = null;
  try { pend = JSON.parse(sessionStorage.getItem('shukka_job') || 'null'); } catch (e) { pend = null; }
  const onShow = () => /\/k\/\d+\/show/.test(location.pathname);
  if (mode !== 'create' && mode !== 'create2' && mode !== '1' && !(pend && onShow())) return;

  const btnText = params.get('btn') || (pend && pend.btn) || '';
  let re;
  try { re = new RegExp(btnText || 'PDF.*(出力|作成|ダウンロード)|納品書.*(作成|出力|ダウンロード)'); }
  catch (e) { re = /PDF.*(出力|作成|ダウンロード)/; }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const textOf = (el) => ((el.innerText || el.value || el.getAttribute('aria-label') || el.title || '') + '').replace(/\s+/g, ' ').trim();
  const done = (msg) => chrome.runtime.sendMessage({ type: 'kdone', ...msg });
  const stage = (text) => { try { chrome.runtime.sendMessage({ type: 'kstage', text }); } catch (e) { /* 無視 */ } };
  const press = (el) => {
    el.scrollIntoView({ block: 'center' });
    ['mousedown', 'mouseup', 'click'].forEach((t) => el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window })));
  };
  async function waitFor(fn, ms) { const t0 = Date.now(); while (Date.now() - t0 < ms) { const v = fn(); if (v) return v; await sleep(400); } return null; }

  // ---- レコード画面で「納品書PDF出力」を押す ----
  const SPACES = '.kintone-app-record-headermenu-space, .kintone-app-record-menubar, .gaia-app-statusbar-actionmenu';
  const clickables = (root) => [...root.querySelectorAll('button, [role="button"], input[type="button"]')].filter(visible);
  function findButton() {
    const all = [...document.querySelectorAll(SPACES)].flatMap((r) => clickables(r)).map((el) => ({ el, t: textOf(el) })).filter((x) => x.t && x.t.length <= 40);
    return { hit: all.filter((x) => re.test(x.t)).sort((a, b) => a.t.length - b.t.length)[0], all };
  }
  async function runPress() {
    stage('納品書PDF出力ボタンを探しています…');
    const r = await waitFor(() => { const f = findButton(); return f.hit ? f : null; }, 25000);
    if (!r) { const f = findButton(); return done({ ok: false, error: '納品書のPDF出力ボタンが見つかりませんでした。', candidates: f.all.map((x) => x.t).filter((v, i, a) => a.indexOf(v) === i).slice(0, 40) }); }
    await sleep(800);
    const since = Date.now() / 1000 - 2;
    stage('「' + r.hit.t + '」を押しました');
    press(r.hit.el);
    // 押したあとに確認ダイアログが出る場合がある。出るまで少し遅れることがあるので、
    // 1回だけ見て終わりにせず、PDFがダウンロードフォルダに出るまで見張る。
    // ダイアログのボタン名は「出力」「作成」だけのこともある(閉じる/キャンセルは押さない)。
    const DLG_BTN = /^(ダウンロード|PDF.*|出力|作成|実行|OK|はい|印刷)$/;
    let dlgPressed = '', seenDlg = [];
    for (let k = 0; k < 75; k++) {
      await sleep(1000);
      const dlgs = [...document.querySelectorAll('[role="dialog"], [class*="dialog"], [class*="modal"], [class*="Dialog"]')].filter(visible);
      for (const dlg of dlgs) {
        const btns = clickables(dlg).map((el) => ({ el, t: textOf(el) })).filter((x) => x.t);
        btns.forEach((x) => { if (!seenDlg.includes(x.t)) seenDlg.push(x.t); });
        if (!dlgPressed) {
          const b = btns.find((x) => DLG_BTN.test(x.t) && !/閉じる|キャンセル|戻る/.test(x.t));
          if (b) { dlgPressed = b.t; stage('確認画面の「' + b.t + '」を押しました'); press(b.el); }
        }
      }
      // PDFが出来たかは背景処理に聞く(ダウンロードフォルダを見るのはツール側)
      const got = await new Promise((res) => {
        try { chrome.runtime.sendMessage({ type: 'dlcheck', since }, (resp) => res(!!(resp && resp.count))); }
        catch (e) { res(false); }
        setTimeout(() => res(false), 3000);
      });
      if (got) return done({ ok: true, text: r.hit.t + (dlgPressed ? ' → ' + dlgPressed : '') });
    }
    // 75秒待ってもPDFが出なかった。何が見えていたかを残して、次に原因を特定できるようにする
    done({ ok: true, text: r.hit.t, candidates: seenDlg.slice(0, 20) });
  }
  function startPress() {
    if (!sessionStorage.getItem('shukka_job')) return;   // もう別のところが始めた
    sessionStorage.removeItem('shukka_job');
    runPress();
  }

  // ---- 新しいレコードを作る: 請求書番号 → 取得 → 保存 ----
  async function runCreate(invoice) {
    stage('新しいレコードの画面を開きました');
    const ctl = await waitFor(() => [...document.querySelectorAll('.control-lookup-field-gaia')].find((c) => /請求書番号/.test(c.innerText) && c.querySelector('input.input-text-cybozu') && visible(c)), 25000);
    if (!ctl) return done({ ok: false, error: '納品書発行アプリの「新しいレコード」の画面で、請求書番号の欄が見つかりませんでした。' });
    const input = ctl.querySelector('input.input-text-cybozu');
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    input.focus(); setter.call(input, invoice);
    ['input', 'change', 'keyup'].forEach((t) => input.dispatchEvent(new Event(t, { bubbles: true })));
    await sleep(500);
    const get = ctl.querySelector('button.input-lookup-gaia');
    if (!get) return done({ ok: false, error: '請求書番号の「取得」ボタンが見つかりませんでした。' });
    stage('請求書番号「' + invoice + '」を取得しています…');
    press(get);
    const ok = await waitFor(() => /参照先からデータが取得されました/.test(document.body.innerText) ||
      (/見つかりません|該当|存在しません|取得できません/.test(ctl.innerText) ? 'ng' : null), 20000);
    if (ok === null || ok === 'ng' || !/参照先からデータが取得されました/.test(document.body.innerText)) {
      return done({ ok: false, error: `請求書番号「${invoice}」を「取得」できませんでした(案件管理に、その請求書番号のレコードがない可能性があります)。` });
    }
    await sleep(1200);   // 欄が埋まるのを待つ
    const save = document.querySelector('button.gaia-ui-actionmenu-save');
    if (!save) return done({ ok: false, error: '「保存」ボタンが見つかりませんでした。' });
    stage('納品書発行アプリに保存しています…');
    sessionStorage.setItem('shukka_job', JSON.stringify({ btn: btnText }));
    press(save);
    // 保存できたら、レコード画面(show)に切り替わる。切り替わらなければ、入力エラーなど
    const moved = await waitFor(() => onShow(), 20000);
    if (moved) { await sleep(1500); startPress(); return; }
    sessionStorage.removeItem('shukka_job');
    const err = [...document.querySelectorAll('[class*="error"]')].filter(visible).map((e) => textOf(e)).filter(Boolean)[0] || '';
    done({ ok: false, error: '保存できませんでした。' + (err ? '(' + err.slice(0, 80) + ')' : '') });
  }

  // ---- 案件管理の「納品書発行」から開いた、入力済みの新規レコード画面: 中身が入るのを待って「保存」 ----
  async function runCreate2() {
    stage('案件管理の「納品書発行」の画面を開きました');
    const filled = await waitFor(() => {
      const rows = [...document.querySelectorAll('.subtable-gaia tbody tr')].filter(visible);
      const vals = [...document.querySelectorAll('.subtable-gaia input.input-text-cybozu')].filter((i) => i.value);
      return rows.length && vals.length >= 3 ? true : null;
    }, 25000);
    if (!filled) return done({ ok: false, error: '納品書の入力画面に、案件管理の内容が入りませんでした。' });
    await sleep(600);
    // 保存の前に、請求書番号の「取得」を必ず押す(押していないと、会社名などが空で、保存がエラーになる)
    let ver = ''; try { ver = chrome.runtime.getManifest().version; } catch (e) { /* 無視 */ }
    const c = [...document.querySelectorAll('.control-lookup-field-gaia')].find((x) => /請求書番号/.test(x.innerText) && visible(x));
    const get = c && (c.querySelector('button.input-lookup-gaia') || [...c.querySelectorAll('a, button, span')].find((e) => /^取得$/.test(textOf(e)) && visible(e)));
    if (!get) return done({ ok: false, error: '請求書番号の「取得」ボタンが見つかりませんでした。(拡張機能 v' + ver + ')' });
    stage('請求書番号を「取得」しています…(拡張機能 v' + ver + ')');
    press(get);
    const pending = () => /\[取得\]を押し|取得してください/.test(document.body.innerText);
    const got = await waitFor(() => /参照先からデータが取得されました/.test(document.body.innerText) || (!pending() ? 'ok' : null), 20000);
    if (!got) return done({ ok: false, error: '請求書番号を「取得」できませんでした(案件管理に、その請求書番号のレコードがない可能性があります)。' });
    await sleep(1500);
    const save = document.querySelector('button.gaia-ui-actionmenu-save');
    if (!save) return done({ ok: false, error: '「保存」ボタンが見つかりませんでした。' });
    stage('納品書発行アプリに保存しています…');
    sessionStorage.setItem('shukka_job', JSON.stringify({ btn: btnText }));
    press(save);
    const moved = await waitFor(() => onShow(), 20000);
    if (moved) { await sleep(1200); startPress(); return; }
    sessionStorage.removeItem('shukka_job');
    const err = [...document.querySelectorAll('[class*="error"]')].filter(visible).map((e) => textOf(e)).filter(Boolean)[0] || '';
    done({ ok: false, error: '保存できませんでした。' + (err ? '(' + err.slice(0, 80) + ')' : '') });
  }

  if (mode === 'create2') runCreate2();
  else if (mode === 'create') runCreate(params.get('invoice') || '');
  else if (mode === '1') { sessionStorage.setItem('shukka_job', JSON.stringify({ btn: btnText })); startPress(); }
  else startPress();   // 保存のあとの読み込み直し
})();
