"""
佐川急便 スマートクラブ(e飛伝Ⅲ)の「送り状印刷一覧」から、送り状番号(お問い合わせ送り状No.)を読み取る。
読み取り専用(検索して表を読むだけ)。

動き:  まず検索を試す → ログイン画面に飛ばされたら ログインして もう一度試す(ログインは1回だけ)
Chrome を自動操作します(playwright が必要: install_sagawa.bat を一度実行)。
一度ログインしたあとは、このアプリを閉じるまでログイン状態が続きます。
"""
import datetime
import os
import queue
import re
import threading
import unicodedata
import urllib.parse

LIST_URL = "https://e-hiden3.sagawa-exp.co.jp/a/nsx/web/invoice/print/list"
# 法人のお客さま用ログイン(スマートクラブ for business)
LOGIN_URL = "https://www.e-service.sagawa-exp.co.jp/portal/do/login/show?fr=bs"
HERE = os.path.dirname(os.path.abspath(__file__))
DEBUG_DIR = os.path.join(HERE, "sagawa_debug")


class SagawaError(Exception):
    pass


def norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


_CORP = re.compile(r"株式会社|有限会社|合同会社|一般社団法人|一般財団法人|公益社団法人|公益財団法人|医療法人社団|医療法人財団|医療法人|社会福祉法人|学校法人|特定非営利活動法人|\(株\)|\(有\)|㈱|㈲")


def core_name(name):
    """会社名から法人格と、末尾の「様・殿・御中」を除いた形(照合用)。"""
    return re.sub(r"(?:様|殿|御中)+$", "", _CORP.sub("", norm(name)))


_NUM_START = re.compile(r"[0-9\-－ー−]|[一二三四五六七八九十百〇ニ]+(?:丁目|丁|番地|番|号)")  # 「ニ丁目」(カタカナ)も数字扱い


def town_key(addr):
    """住所の「町名まで」(都道府県を除き、番地が始まる手前まで)。「二丁目一番」と「2-1」の書き方の違いに左右されないため。
    「四街道市」「五泉市」のように地名に漢数字が入っていても、丁目・番・号が続かなければ切らない。"""
    a = re.sub(r"^.{2,3}?[都道府県]", "", norm(addr))
    m = _NUM_START.search(a)
    key = a[:m.start()] if m else a
    return key if len(key) >= 3 else a[:8]


_ELLIPSIS = re.compile(r"[…・]{1,3}$|\.{2,3}$")


def _truncated(text):
    """画面側で「…」で省略された文字なら、省略前の部分だけを返す(省略されていなければ None)。"""
    t = norm(text)
    if _ELLIPSIS.search(t):
        return _ELLIPSIS.sub("", t)
    return None


def match_rows(item, rows):
    """kintone側の1ブロック(customer/address/invoice)に合う、佐川の行を探す。
    ・お客様管理番号に請求書番号が入っていれば、それで一致
    ・なければ お届け先名称に会社名(法人格を除いた先頭)が含まれ、住所も合う行
    ※ 佐川の画面が「…」で省略した文字でも、前の部分が合っていれば一致とする"""
    inv, addr = norm(item.get("invoice")), norm(item.get("address"))
    # 名称は、CSVに書いたものと同じ決め方(出荷管理の顧客名・宛名)。決められなければ顧客名で探す
    try:
        import sagawa_csv
        n1, n2, _o, _u = sagawa_csv.label_names(item.get("customer"), item.get("recipient"))
        name = core_name(n1.rstrip("　") + n2)
    except Exception:  # noqa: BLE001
        name = ""
    name = name or core_name(item.get("customer"))
    addr_key = town_key(addr)
    out = []
    for r in rows:
        if inv and inv in norm(r.get("mgmt")):
            out.append(r)
            continue
        rn, ra = core_name(r.get("name")), norm(r.get("address"))  # 法人格(株式会社など)の位置が違っても合うよう、両方から除いて比べる
        name_ok = False
        if name:
            name_ok = name[:8] in rn
            cut = _truncated(r.get("name"))
            if not name_ok and cut is not None:
                core = core_name(cut)
                name_ok = len(core) >= 3 and name.startswith(core[:8])
        ra_nopref = re.sub(r"^.{2,3}?[都道府県]", "", ra)
        addr_ok = bool(addr_key) and (addr_key in ra_nopref or (len(addr_key) >= 4 and addr_key[:6] in ra_nopref))
        cut_a = _truncated(r.get("address"))
        if not addr_ok and cut_a is not None and addr_key:
            c = re.sub(r"^.{2,3}?[都道府県]", "", cut_a)
            addr_ok = len(c) >= 3 and addr_key.startswith(c)
        if (name_ok and (addr_ok or not ra)) or (not name and addr_ok):
            out.append(r)
    if not out and addr_key and len(addr_key) >= 5:
        # 名前では見つからないが、町名まで同じ住所の行が1つだけなら、それを採用(名称の書き方が違うだけの場合)
        only = [r for r in rows if addr_key in re.sub(r"^.{2,3}?[都道府県]", "", norm(r.get("address")))]
        if len(only) == 1:
            out.append(only[0])
    return out


def parse_rows(raw_rows):
    """画面から読んだ行(セルの文字の並び)を、列の見出しで {no, mgmt, name, address, date} にする。
    見出しの列数とデータ行の列数がずれていても(チェック欄などで)、読めるだけ読む。"""
    head = None
    for cells in raw_rows:
        if any("お客様管理番号" in norm(c) for c in cells):
            head = [norm(c) for c in cells]
            break
    if not head:
        raise SagawaError("結果の表の見出し(お客様管理番号など)が見つかりませんでした。")

    def build_idx(h):
        def cols(prefix):
            return [i for i, x in enumerate(h) if x.startswith(prefix)]
        no_cols = cols("お問い合") or [i for i, x in enumerate(h) if "送り状No" in x and "履歴" not in x]  # 「お問い合わせ」「お問い合せ」どちらでも
        return {"no": no_cols, "mgmt": cols("お客様管理番号"), "name": cols("お届け先名称"),
                "address": cols("お届け先住所"), "date": cols("出荷日")}

    body = [c for c in raw_rows if [norm(x) for x in c] != head and not any("お客様管理番号" in norm(x) for x in c)]
    out = []
    for cells in body:
        h = head
        if len(cells) != len(head):
            # 見出しの空欄(チェック欄など)を除いた並び、先頭/末尾のずれ、の順に合わせてみる
            named = [x for x in head if x]
            if len(named) == len(cells):
                h = named
            elif len(cells) < len(head) and head[len(head) - len(cells):] and len(cells) > 3:
                h = head[len(head) - len(cells):]  # 先頭の欄が無い
            elif len(cells) > len(head):
                h = head + [""] * (len(cells) - len(head))
            else:
                continue
        idx = build_idx(h)
        pick = lambda k: " ".join(cells[i] for i in idx[k] if i < len(cells) and cells[i]).strip()  # noqa: E731
        row = {k: pick(k) for k in idx}
        # 送り状番号は12桁の数字、のはず。列がずれて日付などを拾ったときは、同じ行の中から12桁の数字を探し直す
        if not re.fullmatch(r"\d{10,14}", norm(row["no"])):
            nums = [norm(x) for x in cells if re.fullmatch(r"\d{12}", norm(x))]
            row["no"] = nums[0] if nums else ""
        if row["no"] or row["mgmt"] or row["name"]:
            out.append(row)
    return out


def table_shape(raw_rows):
    """読めなかったときの原因調べ用: 見出しの列数と、各行の列数。"""
    lens = {}
    head_len = None
    for c in raw_rows:
        if any("お客様管理番号" in norm(x) for x in c):
            head_len = len(c)
        else:
            lens[len(c)] = lens.get(len(c), 0) + 1
    return f"見出し{head_len}列 / 他の行の列数(列数:行数) {lens}"


def rows_from_csv(data):
    """佐川からダウンロードしたCSV(送り状作成履歴など)を読む。見出しの名前で列を探すので、列の並びは問わない。"""
    import csv
    import io
    text = None
    for enc in ("utf-8-sig", "cp932"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise SagawaError("CSVの文字コードを読めませんでした。")
    raw = [row for row in csv.reader(io.StringIO(text)) if any(c.strip() for c in row)]
    try:
        return parse_rows(raw)
    except SagawaError:
        head = " / ".join(raw[0][:25]) if raw else "(空のファイル)"
        raise SagawaError("CSVに、お客様管理番号などの見出しが見つかりませんでした。1行目の見出し: " + head)


ROWS_JS = """() => {
  const out = [];
  document.querySelectorAll('tr, [role=row]').forEach(r => {
    const cells = [...r.children].filter(c => /^(TD|TH)$/.test(c.tagName) || /cell|columnheader/.test(c.getAttribute('role') || ''))
      .map(c => (c.innerText || '').replace(/\\s+/g, ' ').trim());
    if (cells.length > 3) out.push(cells);
  });
  return out;
}"""


class Sagawa:
    """ブラウザは専用の1本のスレッドで動かす(playwright はスレッドをまたげないため)。"""

    def __init__(self, user, password, headless=False, list_url=LIST_URL, profile=None, login_url=LOGIN_URL, chrome_path=None, port=9333):
        self.user, self.password, self.headless, self.list_url = user, password, headless, list_url
        self.login_url, self.chrome_path, self.port = login_url, chrome_path, port
        self.profile = profile or os.path.join(HERE, "sagawa_profile")
        self.jobs = queue.Queue()
        self.thread = None
        self.lock = threading.Lock()
        self.page = None
        self.pw = None
        self.app_host = urllib.parse.urlparse(list_url).netloc

    # ---- 外から呼ぶ ----
    def _call(self, kind, args=(), timeout=420):
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
            box = queue.Queue()
            self.jobs.put((kind, args, box))
            try:
                ok, val = box.get(timeout=timeout)
            except queue.Empty:
                raise SagawaError("佐川の画面の応答がありませんでした。")
            if not ok:
                raise val
            return val

    def search(self, d_from, d_to, timeout=420):
        """(自動方式)出荷日 d_from〜d_to の送り状を全部読む。ログインも自動で行う。"""
        if not (self.user and self.password):
            raise SagawaError("config.json の sagawa に id と password を入れてください。")
        return self._call("search", (d_from, d_to), timeout)

    def open_window(self):
        """佐川用のChromeの窓を開く(ログイン画面を表示。ログインはご自身で行う)。"""
        return self._call("open", (), 90)

    def read_tab(self):
        """ご自身でログインして開いた「送り状印刷一覧」の検索結果を、読むだけ(クリックや入力はしない)。"""
        return self._call("read", (), 90)

    # ---- ブラウザ側のスレッド ----
    def _run(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            # このアプリが使っているPythonに、自分で playwright を入れて、もう一度試す(別のPythonに入れてしまう行き違いの防止)
            err = None
            try:
                import subprocess
                import sys
                r = subprocess.run([sys.executable, "-m", "pip", "install", "playwright"], capture_output=True, text=True, timeout=600)
                if r.returncode != 0:
                    err = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["不明なエラー"]
                    err = err[0][:200]
                else:
                    import importlib
                    importlib.invalidate_caches()
                    from playwright.sync_api import sync_playwright  # noqa: F811
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {e}"[:200]
            if err:
                import sys
                _, _, box = self.jobs.get()
                self.thread = None
                box.put((False, SagawaError(f"playwright を自動でインストールできませんでした({err})。使っているPython: {sys.executable}")))
                return
        with sync_playwright() as p:
            self.pw = p
            while True:
                kind, args, box = self.jobs.get()
                try:
                    if kind == "open":
                        box.put((True, self._open_window()))
                    elif kind == "read":
                        box.put((True, self._read_tab()))
                    else:
                        box.put((True, self._auto_search(*args)))
                except SagawaError as e:
                    self._debug()
                    box.put((False, e))
                except Exception as e:  # noqa: BLE001
                    self._debug()
                    box.put((False, SagawaError(f"佐川の画面を操作できませんでした({type(e).__name__}): {str(e)[:200]}  sagawa_debug フォルダの launch.txt と last.png を確認してください。")))

    def _auto_search(self, d_from, d_to):
        try:
            if self.page is None or self.page.is_closed():
                self._reopen()
            return self._search(d_from, d_to)
        except SagawaError:
            raise
        except Exception as e:  # noqa: BLE001  Chromeが閉じられた等 → 開き直して1回だけやり直す
            if "closed" not in str(e).lower() and "Target" not in type(e).__name__:
                raise
            self._log(f"ブラウザが閉じられていたため開き直します: {type(e).__name__}")
            self._reopen()
            return self._search(d_from, d_to)

    # ---- 手動ログイン方式: 窓を開く / 開いているタブを読む ----
    def _endpoint(self):
        return f"http://127.0.0.1:{self.port}"

    def _chrome_alive(self):
        import urllib.request
        try:
            urllib.request.urlopen(self._endpoint() + "/json/version", timeout=1).read()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _open_window(self):
        import subprocess
        import time
        import urllib.request
        if self._chrome_alive():  # すでに開いていれば、新しいタブでログイン画面を開く
            req = urllib.request.Request(self._endpoint() + "/json/new?" + urllib.parse.quote(self.login_url, safe=":/?=&"), method="PUT")
            urllib.request.urlopen(req, timeout=5).read()
            return {"opened": True}
        chrome = self._find_chrome()
        if not chrome:
            raise SagawaError("Google Chrome が見つかりません。config.json の sagawa に chrome_path(chrome.exe の場所)を書いてください。")
        os.makedirs(DEBUG_DIR, exist_ok=True)
        errf = open(os.path.join(DEBUG_DIR, "chrome.log"), "ab")
        args = [chrome, f"--remote-debugging-port={self.port}", "--remote-debugging-address=127.0.0.1",
                f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check", self.login_url]
        self._log("Chromeを起動: " + " ".join(args))
        proc = subprocess.Popen(args, stdout=errf, stderr=errf)
        for _ in range(60):
            if self._chrome_alive():
                return {"opened": True}
            if proc.poll() is not None:
                raise SagawaError(f"Chromeがすぐ終了しました(終了コード {proc.returncode})。sagawa_debug/chrome.log を確認してください。")
            time.sleep(0.5)
        raise SagawaError("Chromeの起動を確認できませんでした。")

    def _read_tab(self):
        if not self._chrome_alive():
            raise SagawaError("佐川用のChromeの窓が開いていません。先に「佐川の窓を開く」を押して、ログイン → 送り状印刷一覧 → 検索 まで進めてください。")
        browser = self.pw.chromium.connect_over_cdp(self._endpoint())  # 毎回つなぎ直す(タブの最新のURLを見るため)
        try:
            pages = [pg for c in browser.contexts for pg in c.pages]
            tabs = [pg for pg in pages if urllib.parse.urlparse(pg.url).netloc == self.app_host and "/auth" not in pg.url]
            tab = next((pg for pg in tabs if "/invoice/print/list" in pg.url), tabs[0] if tabs else None)
            if tab is None:
                raise SagawaError("佐川用のChromeに、ログイン後の「送り状印刷一覧」のタブが見つかりません。ログインして「宅配便送り状 → 送り状印刷一覧」を開き、検索まで進めてください。")
            self.page = tab  # 失敗時の記録用
            try:
                rows = parse_rows(tab.evaluate(ROWS_JS))
            except SagawaError:
                rows = []
            if not rows:
                raise SagawaError("送り状印刷一覧に、検索結果が出ていません。「発行区分: 全て」・出荷日の範囲を確認して検索ボタンを押し、結果を表示してから、もう一度押してください。")
            return rows
        finally:
            try:
                browser.close()  # 接続を切るだけ(Chromeの窓は閉じない)
            except Exception:  # noqa: BLE001
                pass

    def _log(self, text):
        import time
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            with open(os.path.join(DEBUG_DIR, "launch.txt"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + text + "\n")
        except Exception:  # noqa: BLE001
            pass

    def _reopen(self):
        self.page = self._open_browser(self.pw)

    def _find_chrome(self):
        import shutil
        cands = [self.chrome_path, os.environ.get("SAGAWA_CHROME"),
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
                 shutil.which("google-chrome"), shutil.which("chrome")]
        return next((c for c in cands if c and os.path.exists(c)), None)

    def _open_browser(self, p):
        """普通のChromeを(専用プロフィールで)起動して接続する。自動操作用の起動だと佐川のボット対策に断られるため。
        すでに起動済みなら、それに接続する。Chromeが見つからなければ playwright 経由で起動。"""
        import subprocess
        import time
        import urllib.request
        endpoint = f"http://127.0.0.1:{self.port}"

        def alive():
            try:
                urllib.request.urlopen(endpoint + "/json/version", timeout=1).read()
                return True
            except Exception:  # noqa: BLE001
                return False

        chrome = self._find_chrome()
        if chrome and not alive():
            args = [chrome, f"--remote-debugging-port={self.port}", "--remote-debugging-address=127.0.0.1",
                    f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check", "--window-size=1280,900"]
            if self.headless:
                args.append("--headless=new")
            self._log("Chromeを起動: " + " ".join(args))
            os.makedirs(DEBUG_DIR, exist_ok=True)
            errf = open(os.path.join(DEBUG_DIR, "chrome.log"), "ab")
            proc = subprocess.Popen(args + ["about:blank"], stdout=errf, stderr=errf)
            for _ in range(60):
                if alive():
                    break
                if proc.poll() is not None:
                    self._log(f"Chromeがすぐ終了しました(終了コード {proc.returncode})")
                    break
                time.sleep(0.5)
        elif not chrome:
            self._log("Chromeが見つかりません。playwright経由で起動します")
        if alive():
            self._log("Chromeに接続します")
            browser = p.chromium.connect_over_cdp(endpoint)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        else:
            self._log("Chromeに接続できなかったため、playwright経由で起動します")
            opts = dict(headless=self.headless, viewport={"width": 1280, "height": 900}, locale="ja-JP")
            try:
                ctx = p.chromium.launch_persistent_context(self.profile, channel="chrome", **opts)
            except Exception:  # noqa: BLE001
                ctx = p.chromium.launch_persistent_context(self.profile, **opts)
        page = ctx.new_page()  # 起動直後の既存タブ(初回の案内ページなど)は使わず、新しいタブで操作する
        try:
            page.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        return page

    def _debug(self):
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            self.page.screenshot(path=os.path.join(DEBUG_DIR, "last.png"), full_page=True)
            with open(os.path.join(DEBUG_DIR, "last.txt"), "w", encoding="utf-8") as f:
                f.write(self.page.url + "\n\n" + self.page.inner_text("body"))
        except Exception:  # noqa: BLE001
            pass

    def _in_app(self):
        u = urllib.parse.urlparse(self.page.url)
        return u.netloc == self.app_host and "/auth" not in u.path

    def _login(self):
        """法人のお客さま用ログイン(スマートクラブ for business)から入り、送り状印刷一覧を開けたら成功。"""
        page = self.page
        page.goto(self.login_url, wait_until="domcontentloaded")
        self._check_denied()
        pw = page.locator("input[type=password]").first
        try:
            pw.wait_for(state="visible", timeout=15000)
        except Exception:  # noqa: BLE001  パスワード欄が出ない=すでにログイン済みの可能性
            pw = None
        if pw is not None:
            user = page.locator("input[name=username], #username, input[type=text], input[type=tel], input:not([type])").first
            user.fill(self.user)
            pw.fill(self.password)
            btn = page.locator("button[type=submit], input[type=submit], #kc-login").first
            if btn.count():
                btn.click()
            else:
                pw.press("Enter")
            page.wait_for_timeout(2500)
            try:
                page.wait_for_load_state("networkidle", timeout=15000)
            except Exception:  # noqa: BLE001
                pass
        page.goto(self.list_url, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        self._check_denied()
        if not self._in_app() or page.locator("input[type=password]").count():
            msg = ""
            try:
                msg = re.sub(r"\s+", " ", page.locator(".alert, .error, [class*=error], [class*=alert], [class*=Error]").first.inner_text())[:100]
            except Exception:  # noqa: BLE001
                pass
            raise SagawaError("佐川にログインできませんでした(ID・パスワードを確認してください)。" + (f" 画面の表示: {msg}" if msg else ""))

    def _check_denied(self):
        try:
            head = self.page.inner_text("body")[:200]
        except Exception:  # noqa: BLE001
            return
        if "Access Denied" in head:
            raise SagawaError("佐川のサイトにアクセスを断られました(Access Denied)。開いているChromeの窓で、手動でログインして送り状印刷一覧を開き、もう一度ボタンを押してください。")

    @staticmethod
    def _input_after(page, label, n):
        return page.locator(
            f"xpath=(//*[text()[contains(normalize-space(.),'{label}')]])[1]/following::input"
            "[not(@type='radio') and not(@type='checkbox') and not(@type='hidden')][" + str(n) + "]")

    def _try_search(self, d_from, d_to):
        page = self.page
        page.goto(self.list_url, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        self._check_denied()
        if not self._in_app() or page.locator("input[type=password]").count():
            raise SagawaError("login-needed")
        fmt = lambda d: d.strftime("%Y/%m/%d")  # noqa: E731
        for n, d in ((1, d_from), (2, d_to)):
            box = self._input_after(page, "出荷日", n)
            box.click()
            box.fill(fmt(d))
            box.press("Tab")
        # 発行区分を「全て」に(初期値の「未発行」だと、発行済みが出ない)
        page.locator("xpath=(//*[text()[contains(normalize-space(.),'発行区分')]])[1]/following::label[contains(normalize-space(.),'全て')][1]").click()
        page.get_by_text("検索", exact=True).first.click()
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(1200)
        return parse_rows(page.evaluate(ROWS_JS))

    def _search(self, d_from, d_to):
        """まず試す → ダメならログインして、もう一度試す。"""
        try:
            return self._try_search(d_from, d_to)
        except SagawaError as e:
            if str(e) != "login-needed":
                raise
        except Exception:  # noqa: BLE001  画面が想定と違うときも、ログイン切れの可能性があるのでログインしてやり直す
            pass
        self._login()
        try:
            return self._try_search(d_from, d_to)
        except SagawaError as e:
            if str(e) == "login-needed":
                raise SagawaError("ログイン後も送り状印刷一覧を開けませんでした。")
            raise
