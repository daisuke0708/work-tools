// 自社ECの管理画面(注文一覧)で、「CSVダウンロード」ボタンを1回押す。
// 出荷連絡ジェネレーターが開いたとき(アドレスの末尾に #shukka=ec が付いているとき)だけ動く。普段のECの操作には触れない。
(function () {
  const params = new URLSearchParams((location.hash || '').replace(/^#/, ''));
  if (params.get('shukka') !== 'ec') return;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const textOf = (el) => ((el.innerText || el.value || el.getAttribute('aria-label') || el.title || '') + '').replace(/\s+/g, ' ').trim();
  const done = (msg) => chrome.runtime.sendMessage({ type: 'kdone', ...msg });
  const stage = (text) => { try { chrome.runtime.sendMessage({ type: 'kstage', text }); } catch (e) { /* 無視 */ } };
  async function waitFor(fn, ms) { const t0 = Date.now(); while (Date.now() - t0 < ms) { const v = fn(); if (v) return v; await sleep(400); } return null; }
  const find = () => [...document.querySelectorAll('button, a, input[type="button"], input[type="submit"], [role="button"]')]
    .filter((el) => visible(el) && /CSV\s*ダウンロード/.test(textOf(el))).sort((a, b) => textOf(a).length - textOf(b).length)[0];
  (async () => {
    stage('ECの注文一覧で「CSVダウンロード」を探しています…');
    const btn = await waitFor(find, 20000);
    if (!btn) return done({ ok: false, error: '「CSVダウンロード」のボタンが見つかりませんでした(ECの管理画面に、ログインしていますか?)' });
    await sleep(600);
    btn.scrollIntoView({ block: 'center' });
    ['mousedown', 'mouseup', 'click'].forEach((t) => btn.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window })));
    stage('「CSVダウンロード」を押しました。CSVを待っています…');
    done({ ok: true, text: textOf(btn) });
  })();
})();
