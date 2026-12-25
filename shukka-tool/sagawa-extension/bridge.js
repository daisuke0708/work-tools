// 出荷連絡ジェネレーターの画面(127.0.0.1)と、拡張機能をつなぐ。画面の「納品書を作成」の依頼を受けて、背景処理に渡す。
(function () {
  window.addEventListener('message', (e) => {
    const d = e.data;
    if (e.source !== window || !d || typeof d !== 'object') return;
    if (d.shukka === 'ping') {
      window.postMessage({ shukka: 'ack', version: '2.0' }, '*');
    } else if (d.shukka === 'ec') {
      chrome.runtime.sendMessage({ type: 'ec', url: d.url || '' });
    } else if (d.shukka === 'open') {
      chrome.runtime.sendMessage({ type: 'open', jobs: d.jobs || [] });
    }
  });
  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.type === 'progress') window.postMessage({ shukka: 'progress', ...msg.data }, '*');
  });
  window.postMessage({ shukka: 'ack', version: '2.0' }, '*');
})();
