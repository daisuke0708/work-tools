// 出荷連絡ジェネレーター(自分のPCで動くアプリ)に、表の内容を渡す。ポートを変えているときは、ここを書き換える。
const PORT = 8000;

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && msg.type === 'push') {
    fetch(`http://127.0.0.1:${PORT}/api/sagawa_rows`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'shukka' },
      body: JSON.stringify({ rows: msg.rows }),
    })
      .then((r) => r.json().then((j) => sendResponse(r.ok ? { ok: true, count: j.count } : { ok: false, error: j.error || ('エラー ' + r.status) })))
      .catch(() => sendResponse({ ok: false, error: '出荷連絡ジェネレーター(start.bat)が起動していません。' }));
    return true; // 非同期で返事する
  }
  if (msg && msg.type === 'open' && sender.tab) {
    runJobs(sender.tab.id, msg.jobs || []);
    sendResponse({ ok: true });
    return false;
  }
  if (msg && msg.type === 'ec' && sender.tab) {
    runEc(sender.tab.id, msg.url);
    sendResponse({ ok: true });
    return false;
  }
  if (msg && msg.type === 'kstage' && sender.tab) {
    const s = stages.get(sender.tab.id);
    if (s) say(s.toolTab, { index: s.index, total: s.total, status: 'stage', text: msg.text, label: s.label, ec: !!s.ec });
    return false;
  }
  if (msg && msg.type === 'dlcheck') {
    // kintone側が「PDFがダウンロードフォルダに出たか」を聞いてくる
    fetch(`http://127.0.0.1:${PORT}/api/downloads?since=${msg.since || 0}`, { headers: { 'X-Requested-With': 'shukka' } })
      .then((r) => r.json())
      .then((j) => sendResponse({ count: (j.files || []).length }))
      .catch(() => sendResponse({ count: 0 }));
    return true;
  }
  if (msg && msg.type === 'kdone' && sender.tab) {
    const w = waiting.get(sender.tab.id);
    if (w) w(msg);
  }
});

// ---- kintone の納品書発行アプリを順番に開いて、作成ボタンを押す ----
const stages = new Map();    // kintoneのタブID → どのツールの何番目の作業か
const waiting = new Map();   // kintoneのタブID → 「押し終わった」を待つ関数
let running = false;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const say = (toolTab, data) => chrome.tabs.sendMessage(toolTab, { type: 'progress', data }).catch(() => {});

async function runJobs(toolTab, jobs) {
  if (running) { say(toolTab, { error: '前の依頼を処理中です。終わってからもう一度押してください。' }); return; }
  running = true;
  try {
    for (let i = 0; i < jobs.length; i++) {
      const job = jobs[i];
      say(toolTab, { index: i, total: jobs.length, status: 'start', label: job.label || '' });
      const since = Date.now() / 1000 - 2;
      // ふだんは裏で開く(今のタブから動かない)。作業が進まないときだけ、あとで前面に出す
      const tab = await chrome.tabs.create({ url: job.url, active: false });
      const bring = (why) => { try { chrome.tabs.update(tab.id, { active: true }); } catch (e) { /* 無視 */ } say(toolTab, { index: i, total: jobs.length, status: 'stage', text: why, label: job.label || '' }); };
      const slow = setTimeout(() => bring('kintoneの画面を前に出しました(裏だと、進みにくいため)'), 45000);
      stages.set(tab.id, { toolTab, index: i, total: jobs.length, label: job.label || '' });
      let loginSeen = false, t = null;
      const result = await new Promise((resolve) => {
        const arm = (ms) => { clearTimeout(t); t = setTimeout(() => { waiting.delete(tab.id); chrome.tabs.onUpdated.removeListener(onUpd); resolve({ ok: false, error: loginSeen ? 'kintoneにログインされなかったため、止まりました。ログインしてから、もう一度押してください。' : 'kintoneの画面の操作に時間がかかりすぎました。' }); }, ms); };
        // kintoneのログイン画面に来たら、ログインを待つ(パスワードは、ご自身で入れてください)。ログインできたら、自動で元の作業に戻る
        const onUpd = (id, info, tb) => {
          if (id !== tab.id || !info.url) return;
          const u = info.url;
          if (/cybozu\.com\/login/.test(u)) {
            loginSeen = true; arm(300000);
            say(toolTab, { index: i, total: jobs.length, status: 'stage', text: 'kintoneのログインが必要です。開いた画面で、ログインしてください(ログインすると、自動で続きます)', label: job.label || '' });
            try { chrome.tabs.update(tab.id, { active: true }); } catch (e) { /* 無視 */ }
          } else if (loginSeen && !/shukka=/.test(u)) {
            loginSeen = false; arm(120000);
            chrome.tabs.update(tab.id, { url: job.url });   // ログイン後は、最初のURLを開き直す
          }
        };
        chrome.tabs.onUpdated.addListener(onUpd);
        arm(120000);
        waiting.set(tab.id, (m) => { clearTimeout(t); chrome.tabs.onUpdated.removeListener(onUpd); waiting.delete(tab.id); resolve(m); });
      });
      clearTimeout(slow);
      if (result.ok) {   // PDFがダウンロードフォルダに出来るまで待つ(早く閉じると、作っている途中のPDFが消える)
        say(toolTab, { index: i, total: jobs.length, status: 'stage', text: 'PDFを作っています…(出来るまで、このタブは閉じません)', label: job.label || '' });
        let got = false;
        for (let k = 0; k < 90 && !got; k++) {
          await sleep(1000);
          if (k === 15 && !got) bring('PDFが出てこないので、kintoneの画面を前に出しました');
          try {
            const r = await fetch(`http://127.0.0.1:${PORT}/api/downloads?since=${since}`, { headers: { 'X-Requested-With': 'shukka' } });
            const j = await r.json();
            got = !!(j.files || j.records || j.downloads || (Array.isArray(j) ? j : [])).length;
          } catch (e) { /* ツールに届かないときは、あきらめて閉じる */ break; }
        }
        await sleep(1500);
      }
      stages.delete(tab.id);
      try { await chrome.tabs.remove(tab.id); } catch (e) { /* もう閉じている */ }
      try { await chrome.tabs.update(toolTab, { active: true }); } catch (e) { /* ツールのタブが無い */ }
      say(toolTab, { index: i, total: jobs.length, status: result.ok ? 'clicked' : 'failed', label: job.label || '', text: result.text || '', error: result.error || '', candidates: result.candidates || [] });
    }
    say(toolTab, { status: 'finished' });
  } finally {
    running = false;
  }
}


// ---- 自社ECの注文一覧を開いて「CSVダウンロード」を押し、CSVが出来るのを待つ(CSVの読み込みは、ツールの画面が行う) ----
const EC_URL = 'https://pc-smile.jp/manage/local/orders/?flush';
async function runEc(toolTab, url) {
  if (running) { say(toolTab, { ec: true, error: '前の依頼を処理中です。終わってからもう一度押してください。' }); return; }
  running = true;
  const tell = (text) => say(toolTab, { ec: true, status: 'stage', text });
  let tab = null;
  try {
    const since = Date.now() / 1000 - 2;
    tab = await chrome.tabs.create({ url: (url || EC_URL) + '#shukka=ec', active: false });
    stages.set(tab.id, { toolTab, index: 0, total: 1, label: 'EC', ec: true });
    let t = null, loginSeen = false;
    const result = await new Promise((resolve) => {
      const arm = (ms) => { clearTimeout(t); t = setTimeout(() => { waiting.delete(tab.id); chrome.tabs.onUpdated.removeListener(onUpd); resolve({ ok: false, error: 'ECの画面で「CSVダウンロード」を押せませんでした(ログインが必要かもしれません)。' }); }, ms); };
      // ログイン画面に飛ばされたら、前に出して待つ(パスワードは、ご自身で入れてください)。ログイン後は、注文一覧を開き直す
      const onUpd = (id, info) => {
        if (id !== tab.id || !info.url) return;
        if (info.url.indexOf('pc-smile.jp') >= 0 && !/shukka=ec/.test(info.url) && !loginSeen && /login|signin|auth/i.test(info.url)) {
          loginSeen = true; arm(300000);
          tell('ECにログインが必要です。開いた画面で、ログインしてください(ログインすると、自動で続きます)');
          try { chrome.tabs.update(tab.id, { active: true }); } catch (e) { /* 無視 */ }
        } else if (loginSeen && info.url.indexOf('pc-smile.jp/manage') >= 0 && !/login|signin|auth/i.test(info.url) && !/shukka=ec/.test(info.url)) {
          loginSeen = false; arm(120000);
          chrome.tabs.update(tab.id, { url: (url || EC_URL) + '#shukka=ec' });
        }
      };
      chrome.tabs.onUpdated.addListener(onUpd);
      arm(60000);
      waiting.set(tab.id, (m) => { clearTimeout(t); chrome.tabs.onUpdated.removeListener(onUpd); waiting.delete(tab.id); resolve(m); });
    });
    if (!result.ok) {
      try { chrome.tabs.update(tab.id, { active: true }); } catch (e) { /* 無視 */ }
      say(toolTab, { ec: true, status: 'failed', error: result.error || '' });
      return;
    }
    tell('CSVが出来るのを待っています…');
    let got = false;
    for (let k = 0; k < 90 && !got; k++) {
      await sleep(1000);
      try {
        const r = await fetch(`http://127.0.0.1:${PORT}/api/ec_csv?since=${since}&peek=1`, { headers: { 'X-Requested-With': 'shukka' } });
        got = !!(await r.json()).found;
      } catch (e) { break; }
    }
    await sleep(500);
    say(toolTab, got ? { ec: true, status: 'csv', since } : { ec: true, status: 'failed', error: '「CSVダウンロード」を押しましたが、ダウンロードフォルダにCSVが出ませんでした。(保存先を毎回聞く設定になっていませんか?)' });
  } finally {
    if (tab) { stages.delete(tab.id); try { await chrome.tabs.remove(tab.id); } catch (e) { /* もう閉じている */ } }
    try { await chrome.tabs.update(toolTab, { active: true }); } catch (e) { /* ツールのタブが無い */ }
    running = false;
  }
}
