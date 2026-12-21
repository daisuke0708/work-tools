// JOA予約自動入力 popup
(function () {
  "use strict";
  var P = window.JoaParse;
  var currentItems = [];
  var currentRows = null; // CSV読み込み時の生データ
  var STORAGE_KEY = "joaBidJob";

  function $(id) { return document.getElementById(id); }

  // バージョン表示（更新が反映されたか確認できるように）
  try {
    var v = chrome.runtime.getManifest().version;
    var showVersion = function () {
      var el = $("version");
      if (el) el.textContent = "v" + v;
    };
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", showVersion);
    } else {
      showVersion();
    }
  } catch (e) { /* テスト環境等では表示しない */ }

  // ---- 自己再読み込み（自動更新の反映）----
  // ディスク上の version.json が manifest より新しければ、自分で
  // 再読み込みする（ポップアップは閉じるので、開き直すと新しい版）。
  // 実行中ジョブがある間は見送る。失敗時は何もしない。
  function compareVersion(a, b) {
    var pa = String(a || "").split("."), pb = String(b || "").split(".");
    for (var i = 0; i < Math.max(pa.length, pb.length); i++) {
      var na = parseInt(pa[i], 10) || 0, nb = parseInt(pb[i], 10) || 0;
      if (na !== nb) return na < nb ? -1 : 1;
    }
    return 0;
  }
  function checkForUpdate() {
    var current;
    try { current = chrome.runtime.getManifest().version; }
    catch (e) { return; }
    fetch(chrome.runtime.getURL("version.json") + "?t=" + Date.now(),
          { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("http " + r.status); return r.json(); })
      .then(function (j) {
        if (!j || !j.version || compareVersion(j.version, current) <= 0) return;
        try {
          var last = window.sessionStorage.getItem("joaSelfReload");
          if (last) {
            var parts = String(last).split("@");
            if (parts[0] === j.version &&
                Date.now() - (parseInt(parts[1], 10) || 0) < 5 * 60 * 1000) return;
          }
        } catch (e) {}
        chrome.storage.local.get(STORAGE_KEY, function (data) {
          var job = data && data[STORAGE_KEY];
          if (job && job.status === "running") return;
          try {
            window.sessionStorage.setItem(
              "joaSelfReload", j.version + "@" + Date.now());
          } catch (e) {}
          chrome.runtime.reload();
        });
      })
      .catch(function () { /* 失敗時は従来動作のまま */ });
  }
  checkForUpdate();

  function yen(n) { return n.toLocaleString() + "円"; }

  // ---- ファイル読み込み（UTF-8 / Shift_JIS 両対応）----
  function decodeBuffer(buf) {
    var bytes = new Uint8Array(buf);
    // BOM付きUTF-8
    if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
      return new TextDecoder("utf-8").decode(buf);
    }
    try {
      return new TextDecoder("utf-8", { fatal: true }).decode(buf);
    } catch (e) {
      return new TextDecoder("shift_jis").decode(buf);
    }
  }

  function loadFile(file) {
    file.arrayBuffer().then(function (buf) {
      var text = decodeBuffer(buf);
      var parsed = P.toRows(text);
      currentRows = parsed.rows;
      var guess = P.guessColumns(currentRows);
      setupColumnPicker(guess);
      applyColumns();
    }).catch(function (e) {
      showErrors(["ファイルの読み込みに失敗しました: " + e.message]);
    });
  }

  function columnLabel(rows, col, header) {
    var head = header && rows[0] ? rows[0][col] : "";
    var sample = "";
    for (var i = header ? 1 : 0; i < rows.length; i++) {
      if (rows[i][col]) { sample = rows[i][col]; break; }
    }
    return (col + 1) + "列目" + (head ? "「" + head + "」" : "") +
      (sample ? " 例:" + sample : "");
  }

  function setupColumnPicker(guess) {
    var width = Math.max.apply(null, currentRows.map(function (r) { return r.length; }));
    ["noCol", "amountCol"].forEach(function (id) {
      var sel = $(id);
      sel.innerHTML = "";
      for (var c = 0; c < width; c++) {
        var opt = document.createElement("option");
        opt.value = c;
        opt.textContent = columnLabel(currentRows, c, guess.header);
        sel.appendChild(opt);
      }
    });
    $("noCol").value = guess.noCol;
    $("amountCol").value = guess.amountCol;
    $("hasHeader").checked = guess.header;
    $("colPicker").style.display = "";
  }

  function applyColumns() {
    if (!currentRows) return;
    var result = P.extractItems(
      currentRows,
      parseInt($("noCol").value, 10),
      parseInt($("amountCol").value, 10),
      $("hasHeader").checked
    );
    showConfirm(result);
  }

  // ---- 確認表示 ----
  function showErrors(errors) {
    $("errors").textContent = errors.length ? errors.join("\n") : "";
  }

  function showConfirm(result) {
    currentItems = result.items;
    showErrors(result.errors);
    var area = $("confirmArea");
    area.innerHTML = "";
    $("ack").checked = false;
    updateStartButton(result.errors.length === 0 && currentItems.length > 0);

    if (!currentItems.length) {
      area.innerHTML = "<p class='note'>読み取れる行がありませんでした。列の選択を確認してください。</p>";
      $("ackRow").style.display = "none";
      return;
    }
    var total = currentItems.reduce(function (s, it) { return s + it.yen; }, 0);
    var thousandUnit = currentItems.filter(function (it) { return it.unit === "千円"; });

    var summary = document.createElement("div");
    summary.className = "total";
    summary.textContent = currentItems.length + "件 / 合計 " + yen(total);
    area.appendChild(summary);

    if (thousandUnit.length) {
      var warn = document.createElement("div");
      warn.className = "warn";
      warn.textContent = "注意: " + thousandUnit.length +
        "件は金額が1,000未満のため「千円単位」として読み取りました" +
        "（例: " + thousandUnit[0].rawAmount + " → " + yen(thousandUnit[0].yen) + "）。" +
        "円単位のつもりならCSVを直してください。";
      area.appendChild(warn);
    }

    var table = document.createElement("table");
    table.innerHTML = "<tr><th>出品番号</th><th>元の金額</th><th>予約価格</th><th>入力値</th></tr>";
    currentItems.forEach(function (it) {
      var tr = document.createElement("tr");
      [("No." + it.no), String(it.rawAmount), yen(it.yen), (it.thousand + "（千円）")]
        .forEach(function (v) {
          var td = document.createElement("td");
          td.textContent = v;
          tr.appendChild(td);
        });
      table.appendChild(tr);
    });
    area.appendChild(table);
    $("ackRow").style.display = "";
  }

  function updateStartButton(valid) {
    $("startBtn").disabled = !(valid && $("ack").checked);
    $("startBtn").dataset.valid = valid ? "1" : "";
  }

  // ---- 実行 ----
  function sendToActiveTab(msg, onFail) {
    chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) {
      if (!tabs || !tabs.length) { onFail("タブが見つかりません"); return; }
      chrome.tabs.sendMessage(tabs[0].id, msg, function (resp) {
        if (chrome.runtime.lastError || !resp || !resp.ok) {
          onFail("JOAの下見検索画面（joac.jupiter.ac）を開いてから押してください。" +
            "開いている場合はページを再読み込みしてから試してください。");
        }
      });
    });
  }

  // ---- 進捗表示 ----
  function renderProgress(job) {
    var el = $("progress");
    if (!job || !job.items) {
      el.textContent = "まだ実行していません。";
      $("resumeBtn").style.display = "none";
      $("stopBtn").style.display = "none";
      return;
    }
    var done = 0, failed = 0;
    var lines = job.items.map(function (it) {
      var r = job.results[it.no];
      if (r && r.status === "done") { done++; return "○ No." + it.no + " " + yen(it.yen) + " 登録済み"; }
      if (r && r.status === "failed") { failed++; return "× No." + it.no + " " + yen(it.yen) + " " + r.msg; }
      return "・ No." + it.no + " " + yen(it.yen) + " 未処理";
    });
    var pending = job.items.length - done - failed;
    var head = "○" + done + "件完了／×" + failed + "件エラー／未処理" + pending + "件";
    if (job.status === "running") head += "（実行中…）";
    if (job.status === "stopped") head += "（停止: " + (job.stopReason || "") + "）";
    if (job.status === "done") head += failed ? "（処理終了・エラーあり）" : "（全件完了）";
    el.textContent = head + "\n" + lines.join("\n");
    $("resumeBtn").style.display = job.status === "stopped" ? "" : "none";
    $("stopBtn").style.display = job.status === "running" ? "" : "none";
  }

  function refreshProgress() {
    chrome.storage.local.get(STORAGE_KEY, function (data) {
      renderProgress(data && data[STORAGE_KEY]);
    });
  }

  // ---- イベント ----
  $("file").addEventListener("change", function (e) {
    if (e.target.files[0]) loadFile(e.target.files[0]);
  });
  var drop = $("drop");
  ["dragover", "dragenter"].forEach(function (ev) {
    drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.remove("over"); });
  });
  drop.addEventListener("drop", function (e) {
    var f = e.dataTransfer.files[0];
    if (f) loadFile(f);
  });
  ["noCol", "amountCol", "hasHeader"].forEach(function (id) {
    $(id).addEventListener("change", applyColumns);
  });
  $("parsePasteBtn").addEventListener("click", function () {
    currentRows = null;
    $("colPicker").style.display = "none";
    showConfirm(P.parsePasted($("paste").value));
  });
  $("ack").addEventListener("change", function () {
    updateStartButton($("startBtn").dataset.valid === "1");
  });
  $("startBtn").addEventListener("click", function () {
    var items = currentItems.map(function (it) {
      return { no: it.no, yen: it.yen, thousand: it.thousand };
    });
    sendToActiveTab({ type: "joa-start", items: items }, function (msg) {
      showErrors([msg]);
    });
  });
  $("resumeBtn").addEventListener("click", function () {
    sendToActiveTab({ type: "joa-resume" }, function (msg) { showErrors([msg]); });
  });
  $("stopBtn").addEventListener("click", function () {
    sendToActiveTab({ type: "joa-stop" }, function () {});
  });
  $("copyBtn").addEventListener("click", function () {
    navigator.clipboard.writeText($("progress").textContent).then(function () {
      $("copyBtn").textContent = "コピーしました";
      setTimeout(function () { $("copyBtn").textContent = "結果をコピー"; }, 1500);
    });
  });
  $("clearBtn").addEventListener("click", function () {
    chrome.storage.local.remove(STORAGE_KEY, refreshProgress);
  });

  if (chrome.storage && chrome.storage.onChanged) {
    chrome.storage.onChanged.addListener(function (changes, areaName) {
      if (areaName === "local" && changes[STORAGE_KEY]) {
        renderProgress(changes[STORAGE_KEY].newValue);
      }
    });
  }
  refreshProgress();
})();
