// JOA予約自動入力 content script
// 下見検索リストで、出品1件ずつ「予約」モーダルを開いて予約価格を入力・登録する。
// 状態は chrome.storage.local に保存し、絞り込みURLへの遷移後も続きから再開する。
(function () {
  "use strict";

  var STORAGE_KEY = "joaBidJob";
  var DELAY_MS = 900;          // 1件ごとの間隔
  var MODAL_TIMEOUT_MS = 8000; // モーダル出現待ち
  var CLOSE_TIMEOUT_MS = 10000; // 登録後の反映待ち

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function isVisible(el) {
    if (!el) return false;
    var style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    // jsdom等レイアウトのない環境では offsetParent が常に null になるため、
    // サイズが取れる環境でのみ判定に使う
    if (el.offsetWidth === 0 && el.offsetHeight === 0 && el.getClientRects().length === 0) {
      return el.ownerDocument && el.ownerDocument.documentElement &&
        el.ownerDocument.documentElement.clientWidth > 0 ? false : true;
    }
    return true;
  }

  function textOf(el) { return (el && el.textContent || "").replace(/\s+/g, " ").trim(); }

  // 出品番号の行を探す。dexhno=番号 のリンクを最優先、なければリンクテキスト一致。
  function findRow(no) {
    var links = document.querySelectorAll("a[href]");
    var fallback = null;
    for (var i = 0; i < links.length; i++) {
      var href = links[i].getAttribute("href") || "";
      var m = href.match(/[?&]dexhno=(\d+)/) || href.match(/[?&]number=(\d+)/);
      if (m && parseInt(m[1], 10) === no) {
        var tr = links[i].closest("tr");
        if (tr) return tr;
      }
      if (!fallback && textOf(links[i]) === String(no)) {
        var tr2 = links[i].closest("tr");
        if (tr2) fallback = tr2;
      }
    }
    return fallback;
  }

  function findButton(scope, label) {
    var els = scope.querySelectorAll("button, input[type=button], input[type=submit], a");
    var found = null;
    for (var i = 0; i < els.length; i++) {
      var t = els[i].tagName === "INPUT" ? (els[i].value || "") : textOf(els[i]);
      if (t === label && isVisible(els[i])) { found = els[i]; break; }
    }
    return found;
  }

  // すでに予約済みか: 「取消」ボタンが有効、または予約列に金額表示
  function isAlreadyReserved(row) {
    var cancel = findButton(row, "取消");
    if (cancel && !cancel.disabled) return true;
    return false;
  }

  // モーダル「予約登録」を探す（可視の「予約登録」ボタンを含む最小の祖先）
  function findModal() {
    var btn = findButton(document, "予約登録");
    if (!btn) return null;
    var el = btn;
    for (var depth = 0; depth < 8 && el.parentElement; depth++) {
      el = el.parentElement;
      if (textOf(el).indexOf("予約価格") >= 0) return el;
    }
    return btn.closest("div, form, table") || btn.parentElement;
  }

  function modalItemNo(modal) {
    // 設定番号テキストボックス（value=出品番号）を最優先
    var inputs = modal.querySelectorAll("input");
    for (var i = 0; i < inputs.length; i++) {
      var name = inputs[i].getAttribute("name") || "";
      if (/SettingNo/i.test(name) && /^\d+$/.test(inputs[i].value || "")) {
        return parseInt(inputs[i].value, 10);
      }
    }
    // ラベル「出品番号」の隣のセル
    var cells = modal.querySelectorAll("td, th, dt, dd, label, span, div");
    for (var j = 0; j < cells.length; j++) {
      if (textOf(cells[j]) === "出品番号" || textOf(cells[j]) === "出品番号:") {
        var sib = cells[j].nextElementSibling;
        if (sib) {
          var m = textOf(sib).match(/\d+/);
          if (m) return parseInt(m[0], 10);
        }
        var parentText = textOf(cells[j].parentElement);
        var m2 = parentText.match(/出品番号[:：]?\s*[A-Za-z]?\s*(\d+)/);
        if (m2) return parseInt(m2[1], 10);
      }
    }
    // 「出品番号: B3661」形式のテキスト
    var m3 = textOf(modal).match(/出品番号[:：]?\s*[A-Za-z]?\s*(\d+)/);
    return m3 ? parseInt(m3[1], 10) : null;
  }

  function findPriceInput(modal) {
    // ラベル「予約価格」を含む行の中の入力欄
    var rows = modal.querySelectorAll("tr");
    for (var i = 0; i < rows.length; i++) {
      if (textOf(rows[i]).indexOf("予約価格") >= 0 &&
          textOf(rows[i]).indexOf("自動取消") < 0) {
        var input = rows[i].querySelector(
          "input[type=number], input[type=text], input:not([type])");
        if (input) return input;
      }
    }
    // フォールバック: モーダル内の number 入力
    return modal.querySelector("input[type=number]");
  }

  function setInputValue(input, value) {
    var proto = window.HTMLInputElement && window.HTMLInputElement.prototype;
    var desc = proto && Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) desc.set.call(input, value);
    else input.value = value;
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
    input.dispatchEvent(new window.Event("change", { bubbles: true }));
    input.dispatchEvent(new window.KeyboardEvent("keyup", { bubbles: true }));
  }

  function waitFor(fn, timeoutMs, intervalMs) {
    var start = Date.now();
    return new Promise(function (resolve) {
      (function check() {
        var v = null;
        try { v = fn(); } catch (e) { v = null; }
        if (v) return resolve(v);
        if (Date.now() - start > timeoutMs) return resolve(null);
        setTimeout(check, intervalMs || 200);
      })();
    });
  }

  // ---- ジョブ状態 ----
  // job: {items:[{no,yen,thousand}], index, results:{no:{status,msg}},
  //       status:'running'|'stopped'|'done', stopReason, navigatedFor,
  //       submitting: 登録ボタンを押した（押す直前の）出品番号。
  //       登録でページが再読み込みされても、再開時に「自分が登録した件」と
  //       分かるように、クリック前に保存しておく}
  function storageGet() {
    return new Promise(function (resolve) {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        chrome.storage.local.get(STORAGE_KEY, function (data) {
          resolve(data && data[STORAGE_KEY] || null);
        });
      } else resolve(window.__joaJob || null);
    });
  }
  function storageSet(job) {
    return new Promise(function (resolve) {
      window.__joaJob = job;
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        var obj = {}; obj[STORAGE_KEY] = job;
        chrome.storage.local.set(obj, function () { resolve(); });
      } else resolve();
    });
  }

  function currentOpend() {
    var m = location.search.match(/[?&]opend=(\d{8})/);
    return m ? m[1] : null;
  }

  function navigateToItem(no) {
    var opend = currentOpend();
    var url = location.origin + "/JOA20/JOA20101?kywd=" +
      (opend ? "&opend=" + opend : "") + "&nf=" + no + "&nt=" + no;
    location.href = url;
  }

  function countResults(job) {
    var done = 0, failed = 0;
    job.items.forEach(function (it) {
      var r = job.results[it.no];
      if (r && r.status === "done") done++;
      else if (r && r.status === "failed") failed++;
    });
    return { done: done, failed: failed, pending: job.items.length - done - failed };
  }

  function summaryText(job) {
    var c = countResults(job);
    return "○" + c.done + "件完了／×" + c.failed + "件エラー／未処理" + c.pending + "件";
  }

  var overlay = null;
  function showOverlay(job, message) {
    if (typeof document === "undefined" || !document.body) return;
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.id = "joa-bid-overlay";
      overlay.style.cssText =
        "position:fixed;right:12px;bottom:12px;z-index:999999;background:#1f2937;" +
        "color:#fff;padding:12px 14px;border-radius:8px;font-size:13px;" +
        "font-family:sans-serif;max-width:340px;box-shadow:0 4px 16px rgba(0,0,0,.35)";
      document.body.appendChild(overlay);
    }
    var counts = countResults(job);
    var current = job.items[job.index];
    overlay.innerHTML = "";
    var title = document.createElement("div");
    title.textContent = "JOA予約自動入力";
    title.style.fontWeight = "bold";
    var body = document.createElement("div");
    body.style.margin = "6px 0";
    body.style.whiteSpace = "pre-line";
    body.textContent = message ||
      (summaryText(job) +
        (current && job.status === "running" ? "\n現在: No." + current.no : ""));
    overlay.appendChild(title);
    overlay.appendChild(body);
    if (counts.failed > 0 && job.status !== "running") {
      var errList = document.createElement("div");
      errList.style.cssText = "margin:6px 0;font-size:12px;white-space:pre-line";
      errList.textContent = job.items.filter(function (it) {
        return job.results[it.no] && job.results[it.no].status === "failed";
      }).map(function (it) {
        return "× No." + it.no + " " + job.results[it.no].msg;
      }).join("\n");
      overlay.appendChild(errList);
    }
    if (job.status === "running") {
      var stopBtn = document.createElement("button");
      stopBtn.textContent = "停止";
      stopBtn.onclick = function () {
        job.stopRequested = true;
        storageSet(job);
        body.textContent = "停止しています…";
      };
      overlay.appendChild(stopBtn);
    }
    var closeBtn = document.createElement("button");
    closeBtn.textContent = "閉じる";
    closeBtn.style.marginLeft = "8px";
    closeBtn.onclick = function () { overlay.remove(); overlay = null; };
    overlay.appendChild(closeBtn);
  }

  // 開いたままのモーダルを閉じる（エラー件の次へ進む前に画面を戻す）
  function closeModal() {
    var modal = findModal();
    if (!modal) return Promise.resolve();
    var btn = findButton(modal, "閉じる") || findButton(document, "閉じる") ||
      findButton(modal, "Close") || findButton(document, "Close");
    if (btn) btn.click();
    return waitFor(function () { return findModal() ? null : true; }, 2000)
      .then(function () { return null; });
  }

  // 1件単位のエラー: その件だけ×として記録し、次の件へ進む（全体は止めない）。
  // 番号不一致・反映未確認など二重登録の恐れがある件も、ここで確定させて
  // 再試行しない（indexを進めるので「続きから再開」でもやり直さない）。
  function recordError(job, item, reason) {
    job.results[item.no] = { status: "failed", msg: reason };
    job.index++;
    job.navigatedFor = null;
    // この件の登録中フラグは解除する。次件の登録で上書きされるまで
    // 残すと、再読み込み時に別件と取り違える恐れがあるため。
    // 反映未確認の件自体は index が進んでいるので再登録されない。
    if (job.submitting === item.no) job.submitting = null;
    return closeModal().then(function () {
      return storageSet(job);
    }).then(function () {
      showOverlay(job);
      return "failed";
    });
  }

  // 1件処理。戻り値: 'done' | 'failed'（その件だけエラー、次へ進む） | 'navigating'
  function processItem(job, item) {
    var row = findRow(item.no);
    if (!row) {
      if (job.navigatedFor === item.no) {
        return recordError(job, item, "リストに見つかりません（絞り込み後も無し）");
      }
      job.navigatedFor = item.no;
      return storageSet(job).then(function () {
        showOverlay(job, "No." + item.no + " を表示するため移動します…");
        navigateToItem(item.no);
        return "navigating";
      });
    }
    job.navigatedFor = null;

    if (isAlreadyReserved(row)) {
      if (job.submitting === item.no) {
        // 自分が登録ボタンを押した件。登録でページが再読み込みされ、
        // index更新が間に合わなかったケース。再登録せず完了として次へ進む。
        job.results[item.no] = {
          status: "done",
          msg: item.yen.toLocaleString() + "円で予約登録（再読み込み後に確認）",
        };
        job.index++;
        job.submitting = null;
        return storageSet(job).then(function () { return "done"; });
      }
      return recordError(job, item, "すでに予約済みのため登録しませんでした（上書きしません）");
    }
    var reserveBtn = findButton(row, "予約");
    if (!reserveBtn) {
      return recordError(job, item, "「予約」ボタンが見つかりません");
    }
    reserveBtn.click();

    return waitFor(findModal, MODAL_TIMEOUT_MS).then(function (modal) {
      if (!modal) {
        return recordError(job, item, "予約モーダルが開きませんでした");
      }
      var modalNo = modalItemNo(modal);
      if (modalNo !== item.no) {
        return recordError(job, item,
          "モーダルの出品番号が一致しません（モーダル: " + modalNo + " / 対象: " + item.no + "）");
      }
      var priceInput = findPriceInput(modal);
      if (!priceInput) {
        return recordError(job, item, "予約価格の入力欄が見つかりません");
      }
      setInputValue(priceInput, String(item.thousand));
      if (String(priceInput.value) !== String(item.thousand)) {
        return recordError(job, item, "予約価格の入力が反映されませんでした");
      }
      var submitBtn = findButton(modal, "予約登録") || findButton(document, "予約登録");
      if (!submitBtn) {
        return recordError(job, item, "「予約登録」ボタンが見つかりません");
      }
      // 登録でページが再読み込みされる場合に備え、クリック前に
      // 「この件を登録中」であることを保存してから押す
      job.submitting = item.no;
      return storageSet(job).then(function () {
        submitBtn.click();

        // 反映確認: モーダルが閉じる、または行の「取消」が有効になる
        return waitFor(function () {
        var m = findModal();
        var r = findRow(item.no);
        if (!m) return true;
        if (r && isAlreadyReserved(r)) return true;
        return null;
      }, CLOSE_TIMEOUT_MS).then(function (ok) {
        if (!ok) {
          return recordError(job, item,
            "登録後の反映が確認できませんでした（確認ダイアログが出ていないか画面を確認してください）");
        }
        // モーダルが閉じても取消が有効にならない場合は反映未確認として止める
        // （少し待ってから判定。行が再描画される場合があるため）
        return sleep(600).then(function () {
          var r2 = findRow(item.no);
          if (r2 && !isAlreadyReserved(r2) && !findModal()) {
            return recordError(job, item,
              "登録後に予約状態（取消ボタン有効）が確認できませんでした");
          }
          job.results[item.no] = {
            status: "done",
            msg: item.yen.toLocaleString() + "円で予約登録",
          };
          job.index++;
          job.submitting = null;
          return storageSet(job).then(function () { return "done"; });
        });
        });
      });
    });
  }

  function runJob(job) {
    job.status = "running";
    job.stopRequested = false;
    showOverlay(job);
    function step() {
      return storageGet().then(function (stored) {
        if (stored && stored.stopRequested && stored.status === "running") {
          job = stored;
          job.status = "stopped";
          job.stopReason = "ユーザー操作で停止しました";
          return storageSet(job).then(function () {
            showOverlay(job, "停止しました。再開はポップアップからできます。\n" + summaryText(job));
            return job;
          });
        }
        // すでに結果が付いている件（完了／エラー）はやり直さない
        while (job.index < job.items.length &&
               job.results[job.items[job.index].no]) {
          job.index++;
        }
        if (job.index >= job.items.length) {
          job.status = "done";
          job.stopReason = null;
          if (job.submitting != null &&
              job.results[job.submitting]) job.submitting = null;
          return storageSet(job).then(function () {
            showOverlay(job, "処理が終わりました。\n" + summaryText(job));
            return job;
          });
        }
        var item = job.items[job.index];
        showOverlay(job);
        return processItem(job, item).then(function (result) {
          // 1件エラーでも全体は止めず、次の件へ進む
          if (result === "done" || result === "failed") {
            return sleep(DELAY_MS).then(step);
          }
          return job; // navigating（遷移後に自動再開）
        });
      });
    }
    return step();
  }

  // テスト・再開用に公開
  var api = {
    findRow: findRow,
    findButton: findButton,
    findModal: findModal,
    modalItemNo: modalItemNo,
    findPriceInput: findPriceInput,
    isAlreadyReserved: isAlreadyReserved,
    setInputValue: setInputValue,
    processItem: processItem,
    runJob: runJob,
    storageGet: storageGet,
    storageSet: storageSet,
    STORAGE_KEY: STORAGE_KEY,
    _setDelay: function (ms) { DELAY_MS = ms; },
  };
  if (typeof window !== "undefined") window.JoaCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;

  // 実ブラウザでのみ: メッセージ受信と、遷移後の自動再開
  if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.onMessage) {
    chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
      if (msg && msg.type === "joa-start") {
        var job = {
          items: msg.items, index: 0, results: {},
          status: "running", stopReason: null, navigatedFor: null, submitting: null,
          startedAt: new Date().toISOString(),
        };
        storageSet(job).then(function () { runJob(job); });
        sendResponse({ ok: true });
      } else if (msg && msg.type === "joa-resume") {
        storageGet().then(function (job) {
          if (job) {
            // 未処理の件から続ける。エラーになった件は再試行しない
            // （番号不一致・反映未確認の件を二重登録しないため）。
            // 旧版で「失敗した件」で止まっていた場合も、その件は飛ばして次へ進む。
            while (job.index < job.items.length &&
                   job.results[job.items[job.index].no]) {
              job.index++;
            }
            if (job.submitting != null && job.results[job.submitting]) {
              job.submitting = null;
            }
            job.navigatedFor = null;
            runJob(job);
          }
        });
        sendResponse({ ok: true });
      } else if (msg && msg.type === "joa-stop") {
        storageGet().then(function (job) {
          if (job) { job.stopRequested = true; storageSet(job); }
        });
        sendResponse({ ok: true });
      }
      return true;
    });

    // 絞り込みURLへ遷移した直後など、running状態なら自動で続きを実行
    storageGet().then(function (job) {
      if (job && job.status === "running" && !job.stopRequested) {
        setTimeout(function () { runJob(job); }, 800);
      }
    });
  }
})();
