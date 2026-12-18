# -*- coding: utf-8 -*-
# 自己完結の kintone 取得 + スペック解析 CLI（shukka-tool サーバー不要）
#   python kin_cli.py cases "<会社名キーワード>"
#   python kin_cli.py items <レコードid>
#   python kin_cli.py parse        （標準入力の品名テキストを解析）
# 設定は同じフォルダの _kintone.json を読む: {"domain","username","password","api_token","app_id"}
import sys, os, re, json, base64, urllib.request, urllib.parse, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import spec_parser  # 同梱

# ===== 筐体名・メーカー（app.py の基本ロジックを抜き出し）=====
MODEL_TOKENS = 3
MAKERS = [
    ("NEC", ["NEC", "日本電気"]),
    ("Fujitsu", ["Fujitsu", "Fujitus", "Fuijitsu", "Fujitu", "富士通"]),
    ("HP", ["HP", "Hewlett-Packard", "ヒューレット・パッカード", "ヒューレットパッカード"]),
    ("Dell", ["Dell", "デル"]),
    ("Lenovo", ["Lenovo", "レノボ"]),
    ("Panasonic", ["Panasonic", "パナソニック"]),
    ("dynabook", ["dynabook", "Toshiba", "東芝"]),
    ("ASUS", ["ASUS", "エイスース"]),
    ("Acer", ["Acer", "エイサー"]),
    ("Apple", ["Apple", "アップル"]),
    ("Microsoft", ["Microsoft", "マイクロソフト"]),
    ("VAIO", ["VAIO", "バイオ"]),
    ("Epson", ["Epson", "エプソン"]),
    ("iiyama", ["iiyama", "イイヤマ"]),
    ("Sharp", ["Sharp", "シャープ"]),
    ("MSI", ["MSI"]),
]
SERIES = ["VersaPro", "LIFEBOOK", "ProBook", "EliteBook", "ZBook", "ThinkPad", "ThinkBook", "IdeaPad", "Latitude",
          "Inspiron", "Vostro", "Surface", "MacBook", "VAIO", "dynabook", "Aspire", "TravelMate", "Satellite",
          "OptiPlex", "ProDesk", "EliteDesk", "ESPRIMO", "LIFEBOOK", "ThinkCentre", "Pavilion", "Spectre"]
SERIES_MAP = {s.lower(): s for s in SERIES}
EXCLUDE_RE = re.compile(r"値引|割引|出精|特別|サービス|送料|手数料|小計|合計|消費税|保証|キャンペーン|無料|クーポン|ポイント|返品|セットアップ|キッティング|費用|料金|代金|請求|交換|対応$|作業料")
SPEC_LABEL = re.compile(r"^[【\[]?(?:cpu|os|ssd|hdd)(?![a-z])|^[【\[]?(?:メモリ|モニター|ディスプレイ|解像度|画面|カメラ|テンキー|wi-?fi|無線|有線|備考|付属品|容量|ストレージ|office)", re.I)
LABEL_PREFIX = re.compile(r"^(?:[【\[](?:メーカー|機種|型番|モデル|品名|商品名)[】\]]|(?:メーカー|機種|型番|モデル|品名|商品名)\s*[:：])\s*")
PAREN = re.compile(r"[（(][^）)]*[）)]")
GENERIC = {"ノートPC", "ノートパソコン", "パソコン", "PC", "ノート", "デスクトップ", "デスクトップPC", "ノートブック"}
SPEC_RE = re.compile(
    r"^(?:cpu|core|celeron|pentium|ryzen|athlon|intel|amd|xeon|windows|win\d*$|office|ms-?office|ssd|hdd|emmc|メモリ|液晶|中古|新品|"
    r"リユース|再生品|整備品|美品|wi-?fi|dvd|bluetooth|テンキー|i[3579](?:-|$)|第\d+世代|"
    r"\d+(?:\.\d+)?(?:gb|tb|mb|g|t)(?![a-z0-9])|\d+(?:\.\d+)?(?:型|インチ|inch|台))",
    re.I,
)
MAKER_BY_MODEL = [
    (r"lifebook|esprimo", "Fujitsu"), (r"versapro|\bmate\b|\blavie\b", "NEC"), (r"let[’']?s\s*note|レッツノート", "Panasonic"),
    (r"latitude|optiplex|inspiron|vostro|precision", "Dell"),
    (r"probook|prodesk|elitebook|elitedesk|zbook|\b450\s*g|\b630\s*g|\b830\s*g", "HP"),
    (r"thinkpad|thinkcentre|thinkbook|ideapad|x1\s*carbon", "Lenovo"), (r"surface", "Microsoft"),
    (r"^g\d{2}\b|dynabook|satellite", "dynabook"), (r"vaio", "VAIO"),
]

def _maker_pattern(alias):
    if re.search(r"[ァ-ヴー]", alias):
        return r"(?<![ァ-ヴー])%s(?![ァ-ヴー])" % re.escape(alias)
    return r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(alias)

MAKER_RES = [(name, re.compile("|".join(_maker_pattern(a) for a in aliases), re.I)) for name, aliases in MAKERS]

def find_maker(line):
    best = None
    for name, rx in MAKER_RES:
        m = rx.search(line)
        if m and (best is None or m.start() < best[2]):
            best = (name, m.end(), m.start())
    return (best[0], best[1]) if best else None

def model_tokens(text, limit):
    toks = []
    for t in re.split(r"[\s　,、，]+", text.strip(" 　:：-－・/／|｜()（）[]【】")):
        t = t.strip("()（）[]【】「」『』,、。")
        if not t or re.fullmatch(r"[/／|｜\-－・:：]+", t):
            continue
        if SPEC_RE.match(t):
            break
        if t in GENERIC:
            continue
        toks.append(SERIES_MAP.get(t.lower(), t))
        if len(toks) >= limit:
            break
    return toks

def pick_title(lines):
    body = []
    for i, ln in enumerate(lines):
        b = re.split(r"[【\[]?付属品", ln)[0].strip()
        if b:
            body.append((i, b))
    for i, b in body:
        if "不問" in b or SPEC_LABEL.match(b):
            continue
        clean = PAREN.sub("", b)
        mk = find_maker(clean)
        if mk:
            name, end = mk
            return " ".join([name] + model_tokens(clean[end:], MODEL_TOKENS)), i
    for i, b in body:
        if EXCLUDE_RE.search(b) or SPEC_LABEL.match(b):
            continue
        if "不問" in b:
            return re.sub(r"[\s　]+", " ", PAREN.sub("", b)).strip(), i
        b2 = LABEL_PREFIX.sub("", b).strip()
        toks = model_tokens(b2, MODEL_TOKENS)
        if toks:
            return " ".join(toks), i
        if b2 and not SPEC_RE.match(b2):
            return b2[:30], i
    return "", -1

def _display_maker(model_text):
    for pat, mk in MAKER_BY_MODEL:
        if re.search(pat, model_text or "", re.I):
            return mk
    return ""

def title_maker(text):
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    title, _idx = pick_title(lines)
    mk = find_maker(title) if title else None
    maker = mk[0] if mk else _display_maker(title)
    return (title or None), (maker or None)

def spec_of(text):
    s = spec_parser.parse_spec(text)
    t, mk = title_maker(text)
    s["model"] = t
    s["maker"] = mk
    return s

# ===== kintone =====
def load_cfg():
    # PowerShell が書く UTF-8(BOM付き) を許容するため utf-8-sig で読む
    with open(os.path.join(HERE, "_kintone.json"), encoding="utf-8-sig") as fh:
        return json.load(fh)

def kheaders(cfg):
    if cfg.get("api_token"):
        return {"X-Cybozu-API-Token": cfg["api_token"]}
    cred = base64.b64encode(("%s:%s" % (cfg["username"], cfg["password"])).encode()).decode()
    return {"X-Cybozu-Authorization": cred}

def _domain(cfg):
    d = str(cfg.get("domain") or "").strip()
    d = re.sub(r"(?i)^https?://", "", d)   # スキームを除去
    d = d.strip().strip("/")
    d = d.split("/")[0].split("?")[0]       # パス/クエリを除去
    d = d.replace(" ", "")
    if d and "." not in d:                   # サブドメインだけなら .cybozu.com を補う
        d = d + ".cybozu.com"
    return d

def kget(cfg, path, params):
    url = "https://%s/k/v1%s?%s" % (_domain(cfg), path, urllib.parse.urlencode(params))
    hdr = kheaders(cfg); hdr["User-Agent"] = "kin-cli"
    req = urllib.request.Request(url, headers=hdr)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def _v(rec, code):
    x = (rec.get(code) or {}).get("value")
    return "" if x is None else str(x)

def cmd_cases(cfg, kw, field="customer"):
    app = int(cfg.get("app_id") or 11)
    kw = (kw or "").strip().replace('"', "")
    fields = ["$id", "invoice_no", "customer_name", "delivery_date"]
    code = "influence_item_name" if field == "model" else "customer_name"
    if kw:
        q = '%s like "%s" order by $id desc limit 50' % (code, kw)
    else:
        q = "order by $id desc limit 50"
    params = [("app", app), ("query", q)] + [("fields[%d]" % i, f) for i, f in enumerate(fields)]
    data = kget(cfg, "/records.json", params)
    out = [{"id": int(_v(r, "$id") or 0), "name": _v(r, "customer_name"),
            "invoice": _v(r, "invoice_no"), "date": _v(r, "delivery_date")[:10]} for r in data.get("records", [])]
    return {"cases": out}

def cmd_items(cfg, rec_id):
    app = int(cfg.get("app_id") or 11)
    if not re.fullmatch(r"\d{1,12}", str(rec_id or "").strip()):
        return {"error": "id は数字で指定してください"}
    data = kget(cfg, "/record.json", [("app", app), ("id", int(rec_id))])
    rec = data.get("record") or {}
    tbl = (rec.get("influence_product_detail_table") or {}).get("value") or []
    items = []
    for i, row in enumerate(tbl):
        rv = row.get("value") or {}
        name = (rv.get("influence_item_name") or {}).get("value") or ""
        q = (rv.get("influence_quantity") or {}).get("value")
        try:
            qty = int(float(q))
        except (TypeError, ValueError):
            qty = None
        items.append({"index": i, "item_name": name, "qty": qty, "spec": (spec_of(name) if name else {})})
    return {"items": items}

def main():
    args = sys.argv[1:]
    if not args:
        print(json.dumps({"error": "usage: cases <kw> | items <id> | parse"}, ensure_ascii=False)); return
    if args[0] == "parse":
        print(json.dumps(spec_of(sys.stdin.read()), ensure_ascii=False)); return
    try:
        cfg = load_cfg()
    except Exception as e:
        print(json.dumps({"error": "_kintone.json を読めません: %s" % e}, ensure_ascii=False)); return
    try:
        if args[0] == "cases":
            kw = args[1] if len(args) > 1 else ""
            field = args[2] if len(args) > 2 else "customer"
            print(json.dumps(cmd_cases(cfg, kw, field), ensure_ascii=False))
        elif args[0] == "items":
            print(json.dumps(cmd_items(cfg, args[1] if len(args) > 1 else ""), ensure_ascii=False))
        else:
            print(json.dumps({"error": "unknown command"}, ensure_ascii=False))
    except urllib.error.HTTPError as e:
        print(json.dumps({"error": "kintone %d: %s" % (e.code, e.read().decode("utf-8", "ignore")[:300])}, ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"error": "%s: %s" % (type(e).__name__, e)}, ensure_ascii=False))

if __name__ == "__main__":
    main()
