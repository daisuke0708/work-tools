"""
自社EC(ECの注文一覧CSV)から、佐川の伝票を作る材料(案件のリスト)を作る。チャットワークの連絡は、しない。
できた案件は、既存の「佐川の取込CSV」(sagawa_csv.build_rows)にそのまま渡す。
ECのCSV: 「番号, 進行, 配送先氏名, 配送先会社名, 配送先郵便番号, 配送先都道府県, 配送先市区町村, 配送先住所1, 配送先住所2, 配送先電話番号, 商品名/スペック …」
"""
import csv
import datetime
import io
import json
import os
import re
import threading
import unicodedata

REQUIRED = ["番号", "進行", "配送先氏名", "配送先郵便番号", "配送先都道府県", "配送先市区町村", "配送先住所1", "配送先電話番号", "商品名/スペック"]
DESKTOP = re.compile(r"デスクトップ|ワークステーション|ゲーミング|ゲームPC|タワー|自作|BTO", re.I)
DONE_WORDS = ("完了", "キャンセル", "返品", "取消")


def decode(data):
    for enc in ("utf-8-sig", "cp932"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("cp932", "replace")


def _s(v):
    return (v or "").strip()


def _fix_tel(t):
    """Excelなどで先頭の0が消えた電話番号を戻す(戻したら、警告に出す)。→ (電話, 警告)"""
    s = unicodedata.normalize("NFKC", _s(t))
    d = re.sub(r"\D", "", s)
    if not d:
        return s, ""
    if len(d) == 10 and d[0] in "789":    # 携帯(090/080/070/050)の先頭0が消えた
        return "0" + d, "電話番号の先頭に0を足しました"
    if len(d) == 9 and d[0] in "123456":  # 固定電話の先頭0が消えた
        return "0" + d, "電話番号の先頭に0を足しました"
    return s, ""


def _fix_zip(z):
    d = re.sub(r"\D", "", unicodedata.normalize("NFKC", _s(z)))
    if len(d) == 6:
        return "0" + d, "郵便番号の先頭に0を足しました"
    return d, ("" if len(d) == 7 else "郵便番号が7桁ではありません")


def parse(data):
    """CSVのバイト列 → (行のリスト, 全体の警告)。行: 画面の表に出す1行ぶん。"""
    text = decode(data)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    if not rows:
        raise ValueError("CSVが空です")
    head = [h.strip() for h in rows[0]]
    miss = [c for c in REQUIRED if c not in head]
    if miss:
        extra = "(住所の列がない、古い形式のCSVのようです。ECの管理画面で、配送先の住所が入った形で書き出してください)" if "配送先郵便番号" in miss else ""
        raise ValueError("ECのCSVの形式が違います。足りない列: " + "、".join(miss) + extra)
    idx = {h: i for i, h in enumerate(head)}

    def g(r, name):
        i = idx.get(name)
        return _s(r[i]) if i is not None and i < len(r) else ""

    out = []
    seen = set()
    for r in rows[1:]:
        if not any(_s(c) for c in r):
            continue
        no = g(r, "番号")
        warns = []
        pref, city, a1, a2 = g(r, "配送先都道府県"), g(r, "配送先市区町村"), g(r, "配送先住所1"), g(r, "配送先住所2")
        for part in (a1, a2):
            if re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", part) or re.fullmatch(r"\d{1,2}月\d{1,2}日", part):
                warns.append(f"住所「{part}」が日付になっています(Excelで開いて保存すると、番地が日付に変わります)。住所を確認してください")
        address = pref + city + a1
        if a2:
            address += "　" + a2
        zip_, w = _fix_zip(g(r, "配送先郵便番号"))
        if w:
            warns.append(w)
        tel, w = _fix_tel(g(r, "配送先電話番号"))
        if w:
            warns.append(w)
        company, name = g(r, "配送先会社名"), g(r, "配送先氏名")
        recipient = f"{company}　{name}" if company and name else (company or name)
        if not recipient:
            warns.append("宛名(会社名・氏名)が空です")
        if not address.strip():
            warns.append("住所が空です")
        items = g(r, "商品名/スペック")
        if DESKTOP.search(items):
            warns.append("デスクトップ系の商品です。品名は「ノートパソコン」で作ります(必要なら、行の「荷物」で変えてください)")
        if re.search(r"Microsoft|Office|ソフト", items, re.I) and not re.search(r"Core|Ryzen|Celeron|メモリ|SSD|HDD|インチ|iPad|iPhone", items, re.I):
            warns.append("パソコン以外(ソフトなど)の商品のようです。品名の「ノートパソコン」を、確認してください")
        status = g(r, "進行")
        shipped = g(r, "発送日")
        include = status == "発送待ち" and not shipped and not any(w in status for w in DONE_WORDS)
        if no in seen:
            warns.append("同じ番号の行が2つあります")
        seen.add(no)
        out.append({"no": no, "date": g(r, "購入日"), "status": status, "company": company, "name": name, "recipient": recipient,
                    "zip": zip_, "address": address, "tel": tel, "items": items, "ship_date": shipped.replace("/", "-")[:10] if shipped else "",
                    "include": include, "warnings": warns})
    if not out:
        raise ValueError("注文の行が見つかりませんでした")
    return out


# ---------- 保存と更新 ----------
# 注文の一覧と、画面で決めたこと(チェック・日付・便・個口・直した宛名や住所・作成済み)を、ec_state.json に保存する。
# 「更新」でECのCSVを読み込むと、新しい注文は足し、ある注文は、ECの側の内容(進行・商品など)だけを新しくする(自分で決めたことは残す)。
CSV_FIELDS = ("date", "status", "company", "name", "recipient", "zip", "address", "tel", "items", "warnings")
USER_FIELDS = ("include", "kind", "service", "count", "ship_date", "deliver_date", "made", "is_new", "edited")
_lock = threading.Lock()


def _order_key(r):
    n = str(r.get("no", ""))
    return -int(n) if n.isdigit() else 0


def load_state(path):
    with _lock:
        try:
            with open(path, encoding="utf-8") as f:
                st = json.load(f)
            if isinstance(st.get("rows"), list):
                return st
        except (OSError, ValueError):
            pass
    return {"rows": [], "updated_at": ""}


def _write(path, st):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, path)


def save_rows(path, rows):
    """画面で決めたことを保存する(CSVの項目は、画面から来たまま)。"""
    keep = CSV_FIELDS + USER_FIELDS + ("no",)
    clean = []
    for r in rows:
        if isinstance(r, dict) and str(r.get("no", "")).strip():
            clean.append({k: r[k] for k in keep if k in r})
    clean.sort(key=_order_key)
    with _lock:
        try:
            with open(path, encoding="utf-8") as f:
                at = json.load(f).get("updated_at", "")
        except (OSError, ValueError):
            at = ""
        _write(path, {"rows": clean, "updated_at": at})


def update_from_csv(path, csv_rows):
    """CSVの注文を足し込む。→ (状態, 新しい件数, 内容が変わった件数)"""
    today = datetime.date.today().isoformat()
    st = load_state(path)
    by = {str(r["no"]): r for r in st["rows"]}
    for r in st["rows"]:
        r["is_new"] = False
    added = changed = 0
    for c in csv_rows:
        no = str(c["no"])
        cur = by.get(no)
        if cur is None:
            n = {k: c.get(k) for k in CSV_FIELDS}
            n.update(no=no, include=False, kind="", service="", count=1, deliver_date="", made="", is_new=True, edited={},
                     ship_date=c.get("ship_date") or today)
            st["rows"].append(n)
            by[no] = n
            added += 1
            continue
        ed = cur.get("edited") or {}
        diff = False
        for k in CSV_FIELDS:
            if ed.get(k) or (k == "recipient" and ed.get("recipient")):
                continue
            if cur.get(k) != c.get(k):
                cur[k] = c.get(k)
                diff = True
        changed += 1 if diff else 0
    st["rows"].sort(key=_order_key)
    st["updated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with _lock:
        _write(path, st)
    return st, added, changed
