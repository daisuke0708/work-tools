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
    // 祖先が display:none の場合も不可視（非表示の重複モーダル対策）
    for (var node = el; node && node.nodeType === 1; node = node.parentElement) {
      var style = window.getComputedStyle(node);
      if (style.display === "none" || style.visibility === "hidden") return false;
    }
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

  // 要素が無効化されているか。
  // 実サイトの「取消」は button 要素とは限らず（a要素等）、disabled
  // プロパティが undefined のことがある。その場合 !undefined=true で
  // 常に「有効」と誤判定するため、属性・aria・class も含めて判定する。
  function isDisabled(el) {
    if (!el) return true;
    if (el.disabled === true) return true;
    if (el.hasAttribute && el.hasAttribute("disabled")) return true;
    if (el.getAttribute && el.getAttribute("aria-disabled") === "true") return true;
    var cls = (el.className && el.className.baseVal !== undefined)
      ? el.className.baseVal : (el.className || "");
    if (/(^|\s)(disabled|btn-disabled|is-disabled)(\s|$)/.test(cls)) return true;
    return false;
  }

  // 「予約」列のセルを探す。
  // 1) テーブルヘッダーで列名「予約」の位置を特定する
  // 2) 見つからなければ、「予約」「取消」ボタンのセルの直前のセル
  //    （実サイトの列順は …予約｜予約操作… のため）
  // 3) それも無ければ class に yoyaku を含むセル（モック用フォールバック）
  function findReserveCell(row) {
    var table = row.closest ? row.closest("table") : null;
    if (table) {
      var headers = table.querySelectorAll("thead th, thead td, tr:first-child th");
      for (var i = 0; i < headers.length; i++) {
        if (textOf(headers[i]) === "予約") {
          var cells = row.querySelectorAll("td, th");
          if (cells[i]) return cells[i];
          break;
        }
      }
    }
    var btn = findButton(row, "取消") || findButton(row, "予約");
    if (btn) {
      var td = btn.closest ? btn.closest("td, th") : null;
      if (td && td.previousElementSibling) return td.previousElementSibling;
    }
    return row.querySelector("td.yoyaku, td[class*='yoyaku']");
  }

  // 予約列の金額表示（なければ null）。「54,000」「54000円」等を想定。
  function reserveAmountText(row) {
    var cell = findReserveCell(row);
    if (!cell) return null;
    var t = textOf(cell);
    if (!t) return "";
    return /\d/.test(t) ? t : null;
  }

  // 予約状態の詳細（誤判定時の原因調査用に結果メッセージへ残す）
  function reservedDetail(row) {
    var cancel = findButton(row, "取消");
    var amount = reserveAmountText(row);
    var detail = {
      cancelTag: cancel ? cancel.tagName : "(なし)",
      cancelClass: cancel ? String(cancel.className || "") : "",
      cancelDisabled: cancel ? String(cancel.disabled) : "(なし)",
      cancelAriaDisabled: cancel && cancel.getAttribute
        ? String(cancel.getAttribute("aria-disabled")) : "(なし)",
      cancelIsDisabled: cancel ? isDisabled(cancel) : null,
      reserveText: amount === null ? "(特定できず)" : amount,
    };
    detail.text = "[取消: tag=" + detail.cancelTag +
      " class=\"" + detail.cancelClass + "\"" +
      " disabled=" + detail.cancelDisabled +
      " aria-disabled=" + detail.cancelAriaDisabled +
      " / 予約列=\"" + detail.reserveText + "\"]";
    return detail;
  }

  // すでに予約済みか。
  // 予約列が特定できて空欄なら未予約を優先する（取消要素の形式に
  // よる誤判定を避けるため）。予約列に金額があれば予約済み。
  // 予約列が特定できない場合のみ、取消ボタンの有効/無効で判定する。
  function isAlreadyReserved(row) {
    var amount = reserveAmountText(row);
    if (amount === "") return false;
    if (amount) return true;
    var cancel = findButton(row, "取消");
    return !!(cancel && !isDisabled(cancel));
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


  // ---- 自己再読み込み（自動更新の反映）----
  // 自動更新でファイルが新しくなっても、Chromeは拡張機能を再読み込み
  // するまで古い版を使い続ける。ディスク上の version.json が manifest
  // より新しければ、自分で再読み込みして反映する。
  // 実行中ジョブがある間は見送る（登録の途中で止めないため）。
  // 再読み込みしても版が合わない場合の無限ループ防止に、同じ版への
  // 試行は sessionStorage に記録して一定時間繰り返さない。
  function compareVersion(a, b) {
    var pa = String(a || "").split("."), pb = String(b || "").split(".");
    for (var i = 0; i < Math.max(pa.length, pb.length); i++) {
      var na = parseInt(pa[i], 10) || 0, nb = parseInt(pb[i], 10) || 0;
      if (na !== nb) return na < nb ? -1 : 1;
    }
    return 0;
  }

  function checkForUpdate(deps) {
    deps = deps || {};
    var currentVersion = deps.currentVersion;
    if (!currentVersion) {
      try { currentVersion = chrome.runtime.getManifest().version; }
      catch (e) { return Promise.resolve(false); }
    }
    var fetchVersion = deps.fetchVersion || function () {
      var url = chrome.runtime.getURL("version.json") + "?t=" + Date.now();
      return fetch(url, { cache: "no-store" })
        .then(function (r) { if (!r.ok) throw new Error("http " + r.status); return r.json(); })
        .then(function (j) { return j && j.version; });
    };
    var isRunning = deps.isRunning || function () {
      return storageGet().then(function (job) {
        return !!(job && job.status === "running");
      });
    };
    var guard = deps.guard || {
      get: function () {
        try { return window.sessionStorage.getItem("joaSelfReload"); }
        catch (e) { return null; }
      },
      set: function (v) {
        try { window.sessionStorage.setItem("joaSelfReload", v); } catch (e) {}
      },
    };
    var reload = deps.reload || function () {
      chrome.runtime.reload();
      // 新しい content.js を効かせるためページも再読み込みする。
      // 拡張機能の再読み込みでこのタイマーが止まる場合は、
      // 次のページ読み込み・遷移で新しい版が効く。
      setTimeout(function () { location.reload(); }, 500);
    };
    return Promise.resolve()
      .then(fetchVersion)
      .then(function (diskVersion) {
        if (!diskVersion || compareVersion(diskVersion, currentVersion) <= 0) {
          return false;
        }
        var last = guard.get();
        if (last) {
          var parts = String(last).split("@");
          if (parts[0] === diskVersion &&
              Date.now() - (parseInt(parts[1], 10) || 0) < 5 * 60 * 1000) {
            return false; // 同じ版への再読み込みを繰り返さない
          }
        }
        return Promise.resolve(isRunning()).then(function (running) {
          if (running) return false;
          guard.set(diskVersion + "@" + Date.now());
          reload();
          return true;
        });
      })
      .catch(function () { return false; }); // 失敗時は従来動作のまま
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
      var detail = reservedDetail(row);
      if (typeof console !== "undefined" && console.log) {
        console.log("[JOA予約自動入力] No." + item.no + " 予約済み判定 " + detail.text);
      }
      return recordError(job, item,
        "すでに予約済みのため登録しませんでした（上書きしません）" + detail.text);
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

        // 反映確認: モーダルが閉じたこと＋予約状態（予約列の金額表示
        // または取消の有効化）の両方を確認する。取消要素の形式による
        // 誤判定で未登録を成功扱いしないため、どちらか一方では確定しない。
        // モーダルが閉じてから一定時間たっても予約状態にならなければ
        // 反映未確認としてエラー記録する（次件へ進む）。
        var modalClosedAt = null;
        return waitFor(function () {
          var m = findModal();
          var r = findRow(item.no);
          if (!m && modalClosedAt === null) modalClosedAt = Date.now();
          if (!m && r && isAlreadyReserved(r)) return true;
          if (modalClosedAt !== null && Date.now() - modalClosedAt > 3000) {
            return "unconfirmed";
          }
          return null;
        }, CLOSE_TIMEOUT_MS).then(function (ok) {
          if (ok !== true) {
            var r2 = findRow(item.no);
            var detail2 = r2 ? reservedDetail(r2).text : "";
            if (typeof console !== "undefined" && console.log) {
              console.log("[JOA予約自動入力] No." + item.no +
                " 登録後の反映未確認 " + detail2);
            }
            return recordError(job, item,
              "登録後の反映が確認できませんでした" +
              "（確認ダイアログが出ていないか画面を確認してください）" + detail2);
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
    isDisabled: isDisabled,
    findReserveCell: findReserveCell,
    reservedDetail: reservedDetail,
    setInputValue: setInputValue,
    processItem: processItem,
    runJob: runJob,
    storageGet: storageGet,
    storageSet: storageSet,
    compareVersion: compareVersion,
    checkForUpdate: checkForUpdate,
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

    // まず自己再読み込みを確認する。実行中ジョブがある間は見送られ、
    // そのまま自動再開に進む。再読み込みする場合はここで終わる。
    checkForUpdate().then(function (reloaded) {
      if (reloaded) return;
      // 絞り込みURLへ遷移した直後など、running状態なら自動で続きを実行
      storageGet().then(function (job) {
        if (job && job.status === "running" && !job.stopRequested) {
          setTimeout(function () { runJob(job); }, 800);
        }
      });
    });
  }
})();
