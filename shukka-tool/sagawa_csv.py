"""
選んだ案件から、佐川急便 e飛伝Ⅲの「送り状データ取込」用CSVを作る。
列の並びは、佐川の見本ファイル(okurijo_torikomi_format.csv)のとおり。文字コードは Shift_JIS(cp932)。
区分値は佐川の資料による: スピード指定 000=飛脚宅配便 / 003=飛脚航空便(翌日中配達)、元着区分 1=元払い、配達指定時間帯 00=指定なし、クール便指定 001=指定なし
"""
import csv
import datetime
import io
import re
import unicodedata

HEADER = ["お届け先コード取得区分", "お届け先コード", "お届け先電話番号", "お届け先郵便番号", "お届け先住所１", "お届け先住所２", "お届け先住所３", "お届け先名称１", "お届け先名称２", "お客様管理番号", "お客様コード", "部署ご担当者コード取得区分", "部署ご担当者コード", "部署ご担当者名称", "荷送人電話番号", "ご依頼主コード取得区分", "ご依頼主コード", "ご依頼主電話番号", "ご依頼主郵便番号", "ご依頼主住所１", "ご依頼主住所２", "ご依頼主名称１", "ご依頼主名称２", "荷姿", "品名１", "品名２", "品名３", "品名４", "品名５", "荷札荷姿", "荷札品名１", "荷札品名２", "荷札品名３", "荷札品名４", "荷札品名５", "荷札品名６", "荷札品名７", "荷札品名８", "荷札品名９", "荷札品名１０", "荷札品名１１", "出荷個数", "スピード指定", "クール便指定", "配達日", "配達指定時間帯", "配達指定時間（時分）", "代引金額", "消費税", "決済種別", "保険金額", "指定シール１", "指定シール２", "指定シール３", "営業所受取", "SRC区分", "営業所受取営業所コード", "元着区分", "メールアドレス", "ご不在時連絡先", "出荷日", "お問い合せ送り状No.", "出荷場印字区分", "集約解除指定", "編集０１", "編集０２", "編集０３", "編集０４", "編集０５", "編集０６", "編集０７", "編集０８", "編集０９", "編集１０"]
COL = {n: i for i, n in enumerate(HEADER)}

NISUGATA_DEFAULT = "001"  # 箱類
# 品名(登録済みの品名)。コードは佐川側のマスタ用のメモとして持つ
PRODUCTS = {"n": ("n001", "ノートパソコン", "コード類"), "m": ("m001", "スマートフォン", "タブレット")}
PHONE_WORDS = re.compile(r"スマホ|スマートフォン|iphone|ipad|アイフォン|アイパッド|タブレット|android|アンドロイド|galaxy|pixel|xperia|aquos", re.I)
# 通常便(飛脚宅配便)で、翌日には届かない地域(佐川の「翌日配送」で届かないと出る所)。config.json の sagawa.air_prefectures で変更できます
DEFAULT_AIR = ["北海道", "福岡県", "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県"]
PREFS = ["北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県", "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県"]
AREA3 = set("011 015 017 018 019 022 023 024 025 026 027 028 029 042 043 044 045 046 047 048 049 052 053 054 055 058 059 072 073 075 076 077 078 079 082 083 084 086 087 088 089 092 093 095 096 097 098 099".split())


def full(text):
    """半角→全角(住所・名称は全角で数えるため)。"""
    out = []
    for ch in unicodedata.normalize("NFKC", text or ""):
        if ch == " ":
            out.append("　")
        elif ch in "-‐‑–—―−ー" and False:
            out.append("－")
        elif "!" <= ch <= "~":
            out.append("－" if ch == "-" else chr(ord(ch) + 0xFEE0))
        else:
            out.append(ch)
    return "".join(out)


def prefecture(address):
    a = unicodedata.normalize("NFKC", address or "").replace(" ", "")
    return next((p for p in PREFS if a.startswith(p)), "")


def split_address(address):
    """住所 → (住所１, 住所２, 住所３, 溢れた文字)。各16文字(全角)。
    1=都道府県+市区町村、残り(番地・建物・階・部署など)は、言葉(空白の区切り)ごとに住所2→住所3へ詰める。一語も省かない。"""
    a = full(address).strip()
    toks = [t for t in re.split(r"[　]+", a) if t]
    if not toks:
        return "", "", "", ""
    first = toks[0]
    m = re.match(r"^(.{2,3}?[都道府県])(.+?(?:郡.+?[町村]|市(?:[^市区町村]{1,4}?区)?|[区町村]))(.*)$", first)
    if m:
        a1, rest = m.group(1) + m.group(2), m.group(3)
    else:
        a1, rest = first[:16], first[16:]
    if len(a1) > 16:
        rest, a1 = a1[16:] + rest, a1[:16]
    words = ([rest] if rest else []) + toks[1:]
    lines, cur = [], ""
    for w in words:
        while w:
            if not cur and len(w) > 16:  # 1語が16文字を超える: 16文字ずつ
                lines.append(w[:16]); w = w[16:]
                continue
            if cur and len(cur) + 1 + len(w) <= 16:
                cur += "　" + w; w = ""
            elif not cur and len(w) <= 16:
                cur = w; w = ""
            else:
                lines.append(cur); cur = ""
    if cur:
        lines.append(cur)
    if len(lines) > 2:  # 言葉の区切りでは3行に収まらない → 区切りを無視して、16文字ずつ詰められるだけ詰める(1文字も省かない)
        dense = "　".join(toks)
        chunks = [dense[k:k + 16] for k in range(0, len(dense), 16)]
        chunks = [x for x in chunks]
        return (chunks + ["", "", ""])[0], (chunks + ["", "", ""])[1], (chunks + ["", "", ""])[2], "".join(chunks[3:])
    a2 = lines[0] if len(lines) > 0 else ""
    a3 = lines[1] if len(lines) > 1 else ""
    return a1, a2, a3, ""


def fmt_tel(t):
    s = unicodedata.normalize("NFKC", t or "").strip()
    if "-" in s or not s:
        return s
    d = re.sub(r"\D", "", s)
    if len(d) == 11 and d[:3] in ("090", "080", "070", "050"):
        return f"{d[:3]}-{d[3:7]}-{d[7:]}"
    if len(d) == 10:
        if d[:2] in ("03", "06"):
            return f"{d[:2]}-{d[2:6]}-{d[6:]}"
        if d[:3] in AREA3:
            return f"{d[:3]}-{d[3:6]}-{d[6:]}"
        return f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return d or s


def fmt_zip(z):
    d = re.sub(r"\D", "", unicodedata.normalize("NFKC", z or ""))
    return f"{d[:3]}-{d[3:]}" if len(d) == 7 else (z or "")


_CORP = re.compile(r"株式会社|有限会社|合同会社|一般社団法人|公益社団法人|一般財団法人|公益財団法人|医療法人社団|医療法人財団|医療法人|社会福祉法人|\(株\)|\(有\)|[\s　]")


def _core(t):
    return _CORP.sub("", unicodedata.normalize("NFKC", t or ""))


def second_line(customer, recipient, dept, contact):
    """名称2: 宛名・部署・担当者から、会社名と重なるものや同じ言葉の繰り返しを除いてつなぐ。"""
    cc = _core(customer)
    seen, out = set(), []
    for part in (recipient, dept, contact):
        for tok in re.split(r"[\s　]+", unicodedata.normalize("NFKC", part or "").strip()):
            k = _core(tok)
            if not k or k in seen or (cc and (k == cc or k in cc)):
                continue
            seen.add(k)
            out.append(tok)
    return full("　".join(out))


_LEGAL = re.compile(r"(株式会社|有限会社|合同会社|一般社団法人|公益社団法人|一般財団法人|公益財団法人|医療法人社団|医療法人財団|医療法人|社会福祉法人|学校法人|特定非営利活動法人|宗教法人|独立行政法人)")


def _tokens(seq, drop_legal=False):
    """言葉(切れ目にしてよい単位)に分ける。頭の「株式会社」は後ろの社名とセットにする。"""
    pieces = []
    for word in re.findall(r"[^　]+　*|　+", seq):
        trail = re.search(r"　*$", word).group(0)
        body = word[: len(word) - len(trail)]
        merged = []
        for chunk in [c for c in re.split(r"(?=[（「『【〈《])", body) if c] or [""]:  # 開きカッコの前は切れ目にしてよい
            parts = [x for x in _LEGAL.split(chunk) if x] or [""]
            k = 0
            while k < len(parts):
                if _LEGAL.fullmatch(parts[k]) and k + 1 < len(parts) and not _LEGAL.fullmatch(parts[k + 1]):
                    merged.append(parts[k] + parts[k + 1]); k += 2
                else:
                    merged.append(parts[k]); k += 1
        k = 0
        while k < len(merged) - 1:  # 開きカッコだけが行末に残らないよう、次とセットにする
            if merged[k][-1:] in "（「『【〈《" and merged[k][-1:]:
                merged[k:k + 2] = [merged[k] + merged[k + 1]]
            else:
                k += 1
        if drop_legal:
            merged = [_LEGAL.sub("", m) or m for m in merged]
        merged[-1] += trail
        pieces += merged
    return pieces


def _greedy(pieces):
    l1, l2 = "", ""
    for x in pieces:
        if not l2 and len(l1) + len(x.rstrip("　")) <= 16:
            l1 += x
        else:
            l2 += x
    if not l1 and l2:  # 最初の言葉だけで16文字を超える
        l1, l2 = l2[:16], l2[16:]
    return l1.rstrip("　"), l2.rstrip("　"), len(pieces)


def split_name(customer, second):
    """名称1・名称2 に分ける。→ (名称1, 名称2, 溢れた分, きれいに切れなかったか)
    佐川は 名称1+名称2 をつなげて16文字で折り返すうえ、名称1の末尾のスペースは削る(2行目の頭のスペースは残る)。
    そこで、1行目が短い分は「名称2の頭の全角スペース」で埋めて、2行目が言葉の切れ目から始まるようにする。
    埋めきれないとき: ①2社目の法人格を省く ②1行目の言葉の間を空けて16文字にする ③諦めて自然な折り返し(警告を出す)"""
    customer, second = customer or "", second or ""
    cands = [_tokens(customer) + _tokens(second)]  # 順番も文字も変えない
    if any(len(x.rstrip('　')) > 16 for x in cands[0]):  # 1語が16文字を超える: どう切っても言葉の途中
        seq = customer + second
        return seq[:16], seq[16:32], seq[32:], True
    for pieces in cands:
        l1, l2, _ = _greedy(pieces)
        if not l2:
            return l1[:16], "", "", False
        if len(l2) <= 16 and len(l2) <= len(l1):  # 頭のスペースで埋められる
            return l1, "　" * (16 - len(l1)) + l2, "", False
    pieces = cands[0]
    l1, l2, _ = _greedy(pieces)
    if len(l2) <= 16:  # ②1行目の最初の言葉のあとを空けて、16文字ちょうどにする(最後は文字で終わる)
        first = ""
        acc = ""
        for x in pieces:
            if len(acc) + len(x.rstrip("　")) <= 16 and l1.startswith(acc + x.rstrip("　")):
                acc += x
                if not first:
                    first = x.rstrip("　")
            else:
                break
        rest = l1[len(first):].lstrip("　")
        if first and rest and len(first) + len(rest) < 16:
            return first + "　" * (16 - len(first) - len(rest)) + rest, l2, "", False
    # ③自然な折り返し
    seq = (customer + second)
    return seq[:16], seq[16:32], seq[32:], True


def label_names(customer, recipient, dept="", contact=""):
    """伝票に書く名称1・名称2(CSVを作るときも、佐川の行と照合するときも、同じ決め方を使う)。
    出荷管理の宛名(recipient)を、一言一句そのまま使う(足さない・省かない・順番も変えない)。宛名が空のときだけ顧客名。
    変えるのは「全角にそろえる」(佐川の仕様)と、16文字での折り返し位置だけ。→ (n1, n2, over, ugly)"""
    text = full(recipient or "") or full(customer or "")
    return split_name(text, "")


def kind_of(items_text, forced=""):
    if forced in PRODUCTS:
        return forced
    return "m" if PHONE_WORDS.search(items_text or "") else "n"


def decide_service(address, ship, deliver, air_prefs, forced="auto", next_day=False):
    """('000'|'003', 説明)。着日までの日数が足りない遠い地域だけ、航空便(翌日配達)にする。"""
    if forced == "normal":
        return "000", "飛脚宅配便(指定)"
    if forced == "air":
        return "003", "飛脚航空便(指定)"
    pref = prefecture(address)
    if pref in air_prefs and ship and deliver and (deliver - ship).days < 2:
        return "003", f"飛脚航空便・翌日配送({pref}は通常便では間に合わないため)"
    if next_day and pref in air_prefs and not deliver:  # 着日を決めていない(ECなど): 翌日に届けたい前提で、通常便で翌日に届かない地域は航空便
        return "003", f"飛脚航空便({pref}は通常便では翌日に届かないため)"
    return "000", "飛脚宅配便"


def parse_date(s):
    try:
        return datetime.date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def zip_from_address(address, zip_=""):
    """住所の頭に「〒410-0801」と書いてあるとき、その郵便番号を取り出して、住所からは除く(住所の枠を〒で使わない)。
    住所の文字は、これ以外は一字も変えない。"""
    a = (address or "").strip()
    m = re.match(r"^\s*〒?\s*([0-9０-９]{3})\s*[-ー－‐−]?\s*([0-9０-９]{4})\s*(?=\S)", a) if ("〒" in a[:3] or re.match(r"^\s*[0-9０-９]{3}\s*[-ー－‐−]\s*[0-9０-９]{4}\s*[^0-9０-９]", a)) else None
    if not m:
        return a, zip_
    z = unicodedata.normalize("NFKC", m.group(1) + m.group(2))
    return a[m.end():].strip(), (zip_ if re.sub(r"\D", "", zip_ or "") else z)


def build_rows(cases, air_prefs=None, manage_no=False, nisugata=None):
    """cases=[{invoice, customer, recipient, dept, contact, address, zip, tel, items, kind, ship_date, deliver_date, count, service}]
    → (行のリスト, 警告, 概要)"""
    air = air_prefs if air_prefs is not None else DEFAULT_AIR
    rows, warns, summary, merged = [], [], [], {}
    seen_same = set()
    for c in cases:
        if c.get("skip"):  # 画面でチェックを外した案件
            continue
        c = dict(c)
        c["address"], c["zip"] = zip_from_address(c.get("address"), c.get("zip"))
        label = c.get("invoice") or c.get("customer") or "?"
        same = (c.get("invoice") or "", re.sub(r"\s+", "", full(c.get("address") or "")), re.sub(r"\s+", "", full(c.get("items") or "")), full(c.get("recipient") or ""))
        if c.get("invoice") and same in seen_same:  # 同じ請求書番号・住所・内訳が2回出てきた = 重複(個口数は増やさない)
            warns.append(f"{label}: 同じ内容の案件が2つ選ばれていたので、1つだけ作りました(個口数は画面の数のまま)")
            continue
        seen_same.add(same)
        ship, dl = parse_date(c.get("ship_date")), parse_date(c.get("deliver_date"))
        if not ship:
            warns.append(f"{label}: 出荷日が入っていません"); continue
        if not (0 <= (ship - datetime.date.today()).days <= 30):
            warns.append(f"{label}: 出荷日は「今日から30日以内」でないと佐川に取り込めません({ship})")
        if not (c.get("address") or "").strip():
            warns.append(f"{label}: 住所が空です"); continue
        if not re.sub(r"\D", "", c.get("zip") or ""):
            warns.append(f"{label}: 郵便番号が空です")
        a1, a2, a3, over = split_address(c.get("address"))
        if over:
            warns.append(f"{label}: 住所が長すぎて「{over}」が入りきりません(全角48文字まで)")
        n1, n2, over_n, ugly = label_names(c.get("customer"), c.get("recipient"), c.get("dept"), c.get("contact"))
        if ugly:
            warns.append(f"{label}: お届け先名称が長く、言葉の途中で折り返される可能性があります。取込後に佐川の画面で確認してください")
        if over_n:
            warns.append(f"{label}: お届け先名称が佐川の枠(全角32文字)に入りきりません。入らなかった分「{over_n}」は佐川の画面で足してください")
        code, nm1, nm2 = PRODUCTS[kind_of(c.get("items"), c.get("kind", ""))]
        svc, why = decide_service(c.get("address"), ship, dl, air, c.get("service", "auto"), c.get("next_day", False))
        if not dl:
            if not c.get("no_deliver_warn"):
                warns.append(f"{label}: 着日が入っていません(配達日を空で作ります)")
        elif dl < ship:
            warns.append(f"{label}: 着日が出荷日より前です")
        count = max(1, int(c.get("count") or 1))
        r = [""] * len(HEADER)
        r[COL["お届け先電話番号"]] = fmt_tel(c.get("tel"))
        r[COL["お届け先郵便番号"]] = fmt_zip(c.get("zip"))
        r[COL["お届け先住所１"]], r[COL["お届け先住所２"]], r[COL["お届け先住所３"]] = a1, a2, a3
        r[COL["お届け先名称１"]], r[COL["お届け先名称２"]] = n1, n2
        if manage_no:
            r[COL["お客様管理番号"]] = re.sub(r"[^0-9A-Za-z\-_]", "", unicodedata.normalize("NFKC", c.get("invoice") or ""))[:16]
        r[COL["荷姿"]] = (nisugata or {}).get(kind_of(c.get("items"), c.get("kind", "")), NISUGATA_DEFAULT)  # 荷姿は3桁のコード: 001=箱類(002=バッグ類 003=スーツケース 004=封筒類 005=ゴルフバッグ 006=スキー 007=スノーボード 008=その他)
        r[COL["品名１"]], r[COL["品名２"]] = nm1, nm2
        r[COL["スピード指定"]] = svc
        r[COL["クール便指定"]] = "001"
        r[COL["配達日"]] = dl.strftime("%Y/%m/%d") if dl else ""
        r[COL["配達指定時間帯"]] = "00"
        r[COL["元着区分"]] = "1"
        r[COL["出荷日"]] = ship.strftime("%Y/%m/%d")
        # 同じ住所・同じ日付・同じ便・同じ品名の分は、1つの伝票にまとめる(個口数は足し算)
        key = (re.sub(r"\s+", "", full(c.get("address"))), ship, dl, svc, code, c.get("merge_key", ""))
        if key in merged:
            m = merged[key]
            m["count"] += count
            m["labels"].append(label)
        else:
            merged[key] = {"row": r, "count": count, "labels": [label], "why": why, "code": code, "nm1": nm1, "ship": ship, "dl": dl}
    for m in merged.values():
        m["row"][COL["出荷個数"]] = str(min(m["count"], 999))
        rows.append(m["row"])
        same = f"(同じ住所の{len(m['labels'])}件を1伝票にまとめました)" if len(m["labels"]) > 1 else ""
        summary.append(f"{'＋'.join(m['labels'])}: {m['why']}・{m['code']} {m['nm1']}・出荷{m['ship'].strftime('%m/%d')}→着{m['dl'].strftime('%m/%d') if m['dl'] else '未指定'}・{m['count']}個口(伝票1枚){same}")
    return rows, warns, summary


def to_csv_bytes(rows):
    """佐川の見本と同じ形(全項目をダブルクォートで囲む・Shift_JIS)。使えない文字は「?」にして知らせる。"""
    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    w.writerow(HEADER)
    w.writerows(rows)
    text = buf.getvalue()
    bad = sorted({ch for ch in text if ch.encode("cp932", "ignore") == b""})
    return text.encode("cp932", "replace"), bad


def resolve_cases(cases, air_prefs=None):
    """画面に出す「自動でどれを選んだか」: 便と品名。"""
    air = air_prefs if air_prefs is not None else DEFAULT_AIR
    out = []
    for c in cases:
        ship, dl = parse_date(c.get("ship_date")), parse_date(c.get("deliver_date"))
        svc, why = decide_service(c.get("address"), ship, dl, air, c.get("service", "auto"), c.get("next_day", False))
        code, nm1, _ = PRODUCTS[kind_of(c.get("items"), c.get("kind", ""))]
        out.append({"service": why, "air": svc == "003", "product": f"{code} {nm1}"})
    return out
