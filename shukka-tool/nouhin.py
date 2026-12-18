"""
納品書PDFを、アプリの中で作る(kintoneの「納品書PDF出力」ボタンと同じ見た目)。
HTMLで見た目を作り、お使いのPCの Google Chrome(画面を出さない印刷機能)でPDFに変換します。追加のインストールは不要です。
"""
import base64
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

# 会社情報(config.json の "nouhin" で上書きできます)
COMPANY = {
    "name": "株式会社未来クリエイト",
    "zip": "105-0013",
    "address": "東京都港区浜松町2-2-15ダイヤビルディング2F",
    "tel": "0475-47-3266",
    "invoice_reg": "T8010401140758",   # 適格請求書発行事業者の登録番号
    "footer": ["◆商品の納品後、{warranty}間のサポート(無償保証)が付きます。",
               "※サポート期日中は不具合があった場合は無償で商品を交換いたします。",
               "※但し、天災や自損を除きます。"],
}
MIN_ROWS = 6  # 明細は、空の行も含めて最低この行数ぶん表示


def yen(n):
    return f"{int(n):,}"


def _esc_lines(text):
    return "<br>".join(html.escape(ln) for ln in str(text or "").replace("\r", "").split("\n"))


def calc(rows, tax_rate=10, totals=None):
    """rows=[{name, qty, price}] → 明細に金額を付け、小計・消費税(切り捨て)・合計を計算する。"""
    out, sub = [], 0
    for r in rows:
        try:
            qty = float(str(r.get("qty") or 0).replace(",", ""))
            price = float(str(r.get("price") or 0).replace(",", ""))
        except ValueError:
            qty, price = 0, 0
        amount = int(round(qty * price))
        if str(r.get("amount") or "").strip() not in ("", "None"):
            try:
                amount = int(float(r["amount"]))   # kintoneに保存された金額をそのまま使う
            except ValueError:
                pass
        sub += amount
        out.append({"name": r.get("name", ""), "qty": r.get("qty", ""), "price": price, "amount": amount})
    tax = sub * tax_rate // 100 if sub >= 0 else -((-sub) * tax_rate // 100)
    if totals and all(t is not None for t in totals):
        return out, totals[0], totals[1], totals[2]   # kintoneに保存された 小計・消費税・合計
    return out, sub, tax, sub + tax


def build_html(d, company=None):
    """d={invoice_no, issue_date, customer, honorific, subject, rows, note, warranty}"""
    c = {**COMPANY, **(company or {})}
    rows, sub, tax, total = calc(d.get("rows") or [], totals=d.get("totals"))
    body = []
    for r in rows:
        qty = r["qty"]
        try:
            qty = int(float(qty)) if float(qty) == int(float(qty)) else qty
        except (TypeError, ValueError):
            pass
        body.append(f'<tr><td>{_esc_lines(r["name"])}</td><td class="num mid">{html.escape(str(qty))}</td>'
                    f'<td class="num mid">{yen(r["price"])}</td><td class="num mid">{yen(r["amount"])}</td></tr>')
    for _ in range(max(0, MIN_ROWS - len(rows))):
        body.append('<tr class="blank"><td></td><td></td><td></td><td></td></tr>')
    stamp = ""
    sp = os.path.join(HERE, "stamp.png")
    if os.path.exists(sp):
        stamp = '<img class="stamp" src="data:image/png;base64,' + base64.b64encode(open(sp, "rb").read()).decode() + '">'
    footer = "".join(f"<div>{html.escape(t.format(warranty=d.get('warranty') or '1年'))}</div>" for t in c["footer"])
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><title>納品書</title><style>
@import url("https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@400;500;700&display=swap");
@page {{ size: A4; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
html {{ height: 296mm; overflow: hidden; }}
body {{ width: 210mm; height: 296mm; overflow: hidden; padding: 19mm 14mm 6mm 16mm; font-family: "Noto Sans JP","Noto Sans CJK JP","Yu Gothic","Meiryo",sans-serif; font-weight: 400; font-size: 8pt; color: #222; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.title {{ border: 1.3px solid #1f3d99; text-align: center; font-size: 13pt; font-weight: 700; color: #1f3d99; padding: 2.6mm 0 2.4mm; }}
.meta {{ text-align: right; margin-top: 3.5mm; line-height: 1.75; font-size: 7.3pt; }}
.meta span.l {{ display: inline-block; min-width: 14mm; }}
.head {{ position: relative; display: flex; justify-content: space-between; margin-top: 3mm; }}
.cust {{ width: 55%; border-bottom: 1px solid #1f3d99; font-size: 10pt; padding: 3mm 0 .8mm 5mm; height: 9mm; align-self: flex-start; white-space: nowrap; }}
.cust .h {{ margin-left: 8mm; }}
.me {{ width: 40%; font-size: 7.3pt; line-height: 1.85; position: relative; padding-left: 1mm; }}
.stamp {{ position: absolute; right: 2mm; top: 17mm; width: 14mm; mix-blend-mode: multiply; opacity: .88; }}
.greet {{ margin-top: -2mm; line-height: 1.85; font-size: 7.3pt; }}
.box {{ width: 66%; border: 1.3px solid #1f3d99; border-collapse: collapse; margin-top: 3mm; }}
.box td {{ border: 1px solid #1f3d99; text-align: center; padding: 2mm 2mm; font-size: 7.8pt; }}
.box td.k {{ width: 30%; background: #a9ccf2; font-weight: 700; letter-spacing: .25em; }}
.box .amt {{ font-size: 9.5pt; }}
.box .amt small {{ font-size: 7pt; }}
table.items {{ width: 100%; border-collapse: collapse; margin-top: 3.5mm; border: 1.3px solid #1f3d99; table-layout: fixed; }}
table.items th {{ background: #a9ccf2; border: 1px solid #1f3d99; padding: 1.4mm; font-size: 7.8pt; font-weight: 700; letter-spacing: .1em; }}
table.items td {{ border: 1px solid #1f3d99; padding: 1mm 1.6mm; vertical-align: top; font-size: 7.8pt; line-height: 1.5; }}
table.items td.num {{ text-align: right; }}
table.items td.mid {{ vertical-align: middle; }}
table.items tr.blank td {{ height: 6.4mm; }}
table.items th:nth-child(1) {{ width: 60%; }} table.items th:nth-child(2) {{ width: 10%; }} table.items th:nth-child(3), table.items th:nth-child(4) {{ width: 15%; }}
table.sum {{ width: 100%; border-collapse: collapse; border: 1.3px solid #1f3d99; border-top: 0; table-layout: fixed; }}
table.sum td {{ border: 1px solid #1f3d99; padding: 1.3mm 2mm; font-size: 7.5pt; }}
table.sum td.l {{ width: 15%; background: #a9ccf2; text-align: center; letter-spacing: .15em; }}
table.sum td.v {{ width: 15%; text-align: right; }}
table.sum td.e {{ border: 0; }}
table.note {{ width: 100%; border-collapse: collapse; border: 1.3px solid #1f3d99; margin-top: 3mm; table-layout: fixed; }}
table.note td {{ border: 1px solid #1f3d99; padding: 2.2mm 3mm; font-size: 7.5pt; }}
table.note td.k {{ width: 19%; background: #a9ccf2; text-align: center; font-weight: 700; letter-spacing: .3em; }}
.foot {{ margin-top: 3.5mm; font-size: 7.3pt; line-height: 1.8; }}
</style></head><body>
<div class="title">納品書</div>
<div class="meta"><div>No. {html.escape(d.get("invoice_no", ""))}</div>
<div><span class="l">発行日</span>　{html.escape(d.get("issue_date", ""))}</div>
<div>適格請求書番号:{html.escape(c["invoice_reg"])}</div></div>
<div class="head">
<div class="cust">{html.escape(d.get("customer", ""))}<span class="h">{html.escape(d.get("honorific", "御中"))}</span></div>
<div class="me">〒{html.escape(c["zip"])}<br>{html.escape(c["address"])}<br>{html.escape(c["name"])}<br>TEL:{html.escape(c["tel"])}{stamp}</div>
</div>
<div class="greet">平素より格別のお引き立てを賜わり厚くお申し上げます。<br>下記の通り納品いたしますのでご査収ください。</div>
<table class="box"><tr><td class="k">納 品 件 名</td><td>{html.escape(d.get("subject", ""))}</td></tr>
<tr><td class="k">納 品 金 額</td><td><div class="amt">¥{yen(total)} <small>(税込)</small></div><div style="font-size:7pt">内消費税 ¥{tax}</div></td></tr></table>
<table class="items"><tr><th>品名・摘要</th><th>数量</th><th>単価</th><th>金額</th></tr>{"".join(body)}</table>
<table class="sum"><tr><td class="e"></td><td class="l">小　計</td><td class="v">{yen(sub)}</td></tr>
<tr><td class="e"></td><td class="l">消費税(10%)</td><td class="v">{yen(tax)}</td></tr>
<tr><td class="e"></td><td class="l">合　計</td><td class="v">{yen(total)}</td></tr></table>
<table class="note"><tr><td class="k">備　考</td><td>{_esc_lines(d.get("note", ""))}&nbsp;</td></tr></table>
<div class="foot">{footer}</div>
</body></html>"""


def find_chrome(extra=None):
    cands = [extra, os.environ.get("SAGAWA_CHROME"), os.environ.get("NOUHIN_CHROME"),
             r"C:\Program Files\Google\Chrome\Application\chrome.exe",
             r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
             os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
             r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
             shutil.which("google-chrome"), shutil.which("chrome"), shutil.which("chromium"), shutil.which("msedge")]
    return next((c for c in cands if c and os.path.exists(c)), None)


def render_pdf(html_text, chrome_path=None, timeout=60):
    """HTML → PDF(Chrome の画面を出さない印刷機能)。"""
    chrome = find_chrome(chrome_path)
    if not chrome:
        raise RuntimeError("PDFを作るための Google Chrome(または Edge)が見つかりません。config.json の nouhin に chrome_path を書いてください。")
    with tempfile.TemporaryDirectory() as tmp:
        src, out = os.path.join(tmp, "n.html"), os.path.join(tmp, "n.pdf")
        with open(src, "w", encoding="utf-8") as f:
            f.write(html_text)
        args = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--hide-scrollbars", "--virtual-time-budget=8000",
                f"--user-data-dir={os.path.join(tmp, 'prof')}", "--no-first-run", "--no-default-browser-check",
                f"--print-to-pdf={out}", "file:///" + src.replace("\\", "/").lstrip("/")]
        if sys.platform.startswith("linux"):
            args.insert(1, "--no-sandbox")  # 検証用の環境(root)でのみ必要
        subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
        if not os.path.exists(out):
            raise RuntimeError("PDFを作れませんでした(Chromeの印刷に失敗)。")
        with open(out, "rb") as f:
            return f.read()


def pdf_filename(d):
    """kintoneの納品書と同じ保存名: 「20261020 納品書 会社名.pdf」"""
    import datetime
    digits = re.sub(r"\D", "", d.get("issue_date") or "")[:8] or datetime.date.today().strftime("%Y%m%d")
    cust = re.sub(r'[\\/:*?"<>|\r\n]', "", d.get("customer") or "").strip()
    return f"{digits} 納品書 {cust}".strip() + ".pdf"
