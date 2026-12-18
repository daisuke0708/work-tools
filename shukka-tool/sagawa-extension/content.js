// 佐川の画面に「送る」ボタンを出す。押すと、いま表示されている検索結果の表を、出荷連絡ジェネレーターに渡す。
// 佐川の画面は読むだけ(クリック・入力はしません)。ツールバーのない別ウィンドウでも使えます。
(() => {
  if (window.top !== window) return;

  function collect() {
    const out = [];
    document.querySelectorAll('tr, [role=row]').forEach((r) => {
      const cells = [...r.children]
        .filter((c) => /^(TD|TH)$/.test(c.tagName) || /cell|columnheader/.test(c.getAttribute('role') || ''))
        .map((c) => (c.innerText || '').replace(/\s+/g, ' ').trim());
      if (cells.length > 3) out.push(cells);
    });
    return out;
  }

  let toastEl;
  function toast(text, ok) {
    if (!toastEl) {
      toastEl = document.createElement('div');
      toastEl.style.cssText = 'position:fixed;right:16px;bottom:100px;z-index:2147483647;max-width:340px;padding:10px 14px;border-radius:8px;font:13px/1.5 sans-serif;color:#fff;box-shadow:0 2px 8px rgba(0,0,0,.3)';
      document.body.appendChild(toastEl);
    }
    toastEl.style.background = ok ? '#067647' : '#b42318';
    toastEl.textContent = text;
    toastEl.style.display = 'block';
    clearTimeout(toast.t);
    toast.t = setTimeout(() => { toastEl.style.display = 'none'; }, 6000);
  }

  function ensureButton() {
    if (document.getElementById('shukka-send') || !document.body) return;
    const b = document.createElement('button');
    b.id = 'shukka-send';
    b.textContent = '出荷連絡ジェネレーターに送る';
    b.style.cssText = 'position:fixed;right:16px;bottom:56px;z-index:2147483647;padding:10px 16px;border:0;border-radius:8px;background:#2563eb;color:#fff;font:bold 14px sans-serif;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.3)';
    b.onclick = () => {
      const rows = collect();
      if (!rows.some((r) => r.join('').includes('お客様管理番号'))) {
        toast('検索結果の表が見つかりません。出荷日・発行区分「全て」で検索してから押してください。', false);
        return;
      }
      chrome.runtime.sendMessage({ type: 'push', rows }, (res) => {
        if (chrome.runtime.lastError || !res) { toast('拡張機能の通信に失敗しました。ページを再読み込みしてください。', false); return; }
        toast(res.ok ? `${res.count}件を送りました。出荷連絡ジェネレーターで「佐川の画面から入れる」を押してください。` : res.error, res.ok);
      });
    };
    document.body.appendChild(b);
  }
  ensureButton();
  setInterval(ensureButton, 2000); // 画面の切り替えでボタンが消えても出し直す
})();
