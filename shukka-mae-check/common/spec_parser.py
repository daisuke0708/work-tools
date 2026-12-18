"""品名/指示書テキスト → スペック項目(CPU・メモリ・SSD・OS・画面・解像度・カメラ等)。標準ライブラリだけ。

使い方:  from spec_parser import parse_spec ;  parse_spec("Core i5-8350U 8GB SSD256GB Win11Pro 64bit")
書いていない項目・読めない項目は、推測せず None(null)にして、理由を warnings に入れる。

ゆるい指定の表し方
  ・「○○以上」  → op = "gte"        (メモリ・SSD。CPUの世代は gen_op)
  ・「不問」      → op = "any"、value = None
  ・「8GB/16GB混在」など複数 → op = "any"、value = None、values = [8, 16]
  ・「世代だけ指定」(型番なし) → cpu.gen_only = True
  ・「HD・FHD混在」 → resolution.values = ["HD","FHD"]、mixed = True
"""
import re
import unicodedata

RES_ORDER = ["HD", "HD+", "FHD", "WUXGA", "QHD", "4K"]
RES_PX = {(1366, 768): "HD", (1280, 720): "HD", (1600, 900): "HD+", (1920, 1080): "FHD",
          (1920, 1200): "WUXGA", (2560, 1440): "QHD", (3840, 2160): "4K"}
TB_GB = 1024  # 1TB = 1024GB として返す

OP_GTE = r"\s*(?:以上|↑|以降|より上|\+|＋|~|〜|～)"
OP_LTE = r"\s*以下"
ANY_WORD = r"(?:不問|問わず|問いません|指定なし|指定無し|どれでも|何でも)"
POS = r"(?:有り?|あり|付き?|つき|搭載|内蔵|対応|○|〇|◯|可|標準|OK|ok)"
NEG = r"(?:無(?!線)|なし|無し|ナシ|非搭載|非対応|未搭載|未対応|×|✕|不可|NG|ng)"
EXT = r"(?:外付|子機|ドングル|アダプタ|USB)"


def _norm(text):
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace("　", " ").replace("\r", "")
    t = re.sub(r"[™®©]", "", t)
    return t


# ---------------------------------------------------------------- CPU
def _cpu(t, w):
    out = {"family": None, "gen": None, "gen_op": None, "gen_only": False, "model_no": None, "raw": None}
    fams = []

    def add(fam, span):
        if fam not in [f for f, _ in fams]:
            fams.append((fam, span))
    for m in re.finditer(r"(?<![A-Za-z0-9])Core\s*Ultra\s*([3579])(?![0-9])", t, re.I):
        add(f"Core Ultra {m.group(1)}", m)
    for m in re.finditer(r"(?<![A-Za-z0-9])(?:Core\s*)?i([3579])(?![0-9A-Za-z])", t, re.I):
        add(f"Core i{m.group(1)}", m)
    for m in re.finditer(r"(?<![A-Za-z0-9])Core\s*m([3579])(?![0-9A-Za-z])", t, re.I):
        add(f"Core m{m.group(1)}", m)
    for m in re.finditer(r"(?<![A-Za-z0-9])Core\s*2\s*Duo", t, re.I):
        add("Core 2 Duo", m)
    for m in re.finditer(r"(?<![A-Za-z0-9])Ryzen\s*([3579])(?![0-9])", t, re.I):
        add(f"Ryzen {m.group(1)}", m)
    for pat, name in ((r"Celeron", "Celeron"), (r"Pentium", "Pentium"), (r"Athlon", "Athlon"), (r"Xeon", "Xeon")):
        for m in re.finditer(r"(?<![A-Za-z])%s" % pat, t, re.I):
            add(name, m)
    if re.search(r"apple|macbook", t, re.I):
        for m in re.finditer(r"(?<![A-Za-z0-9.])M([1-4])(?:\s*(Pro|Max|Ultra))?(?![0-9A-Za-z.])", t):
            add("Apple M" + m.group(1) + (" " + m.group(2) if m.group(2) else ""), m)
    if len(fams) == 1:
        out["family"] = fams[0][0]
        m = fams[0][1]
        out["raw"] = m.group(0).strip()
    elif len(fams) > 1:
        w.append("CPUが複数書かれています(%s)ので、種類は決めていません" % "・".join(f for f, _ in fams))
    # 型番(i5-8350U / 1135G7 など): 世代を型番から出す
    gen_model = None
    if len(fams) == 1 and fams[0][0].startswith("Core i"):
        m = fams[0][1]
        mm = re.match(r"[\s\-]*(\d{4,5})(?:([A-Za-z]{1,3}\d?))?(?![0-9年月日])", t[m.end():m.end() + 14])
        if mm:
            digits, suf = mm.group(1), (mm.group(2) or "")
            out["model_no"] = (digits + suf).upper()
            out["raw"] = (out["raw"] + "-" + out["model_no"]) if out["raw"] else out["model_no"]
            if len(digits) == 5:
                gen_model = int(digits[:2])
            elif re.match(r"G\d", suf, re.I) and digits[0] == "1":
                gen_model = int(digits[:2])   # 1135G7 → 11世代
            else:
                gen_model = int(digits[0])
    # 明示の世代: 第8世代 / 8th gen
    gens = []
    gop = None
    for m in re.finditer(r"第\s*(\d{1,2})\s*世代(" + OP_GTE.replace(r"\s*", "") + r")?", t):
        gens.append(int(m.group(1)))
        if m.group(2):
            gop = "gte"
    # 「第」なしの N世代（例: i5-12世代 / 12世代）。「第」付きや年号(2020世代)は除外
    for m in re.finditer(r"(?<![0-9第])(\d{1,2})\s*世代(" + OP_GTE.replace(r"\s*", "") + r")?", t):
        gens.append(int(m.group(1)))
        if m.group(2):
            gop = "gte"
    for m in re.finditer(r"(?<![0-9])(\d{1,2})\s*(?:th|st|nd|rd)\s*gen(" + OP_GTE.replace(r"\s*", "") + r")?", t, re.I):
        gens.append(int(m.group(1)))
        if m.group(2):
            gop = "gte"
    gens = sorted(set(gens))
    if gen_model is not None:
        out["gen"] = gen_model
        out["gen_op"] = "eq"
        if gens and gens[0] != gen_model:
            w.append("CPU型番から出した世代(第%d)と、書かれた世代(第%s)が違います。型番の方を使いました" % (gen_model, "/".join(map(str, gens))))
    elif gens:
        out["gen"] = gens[0]
        out["gen_op"] = gop or "eq"
        out["gen_only"] = True
        if len(gens) > 1:
            out["gen_op"] = "gte"
            w.append("世代が複数(第%s)書かれています。いちばん小さい第%d世代を『以上』にしました" % ("/".join(map(str, gens)), gens[0]))
        if out["raw"] is None or out["family"] is None:
            pass
    if out["family"] is None and not gens and re.search(r"cpu|プロセッサ", t, re.I):
        w.append("CPUの種類を読み取れませんでした")
    if gens and out["family"] is None:
        w.append("世代の記載はありますが、CPUの種類(Core i5など)が書かれていません")
    return out


# ---------------------------------------------------------------- メモリ / ストレージ
CAP = re.compile(r"(?<![0-9.])(\d+(?:\.\d+)?)\s*(TB|GB|G|T)(?![A-Za-z0-9])", re.I)
MEM_LABEL = r"(?:メモリ(?:容量)?|ﾒﾓﾘ|RAM|DDR\d?(?:L)?|主記憶)"
ST_LABEL = r"(?:SSD|HDD|eMMC|NVMe|ストレージ|ハードディスク|容量|M\.2|ドライブ)"


def _op_after(t, end):
    tail = t[end:end + 6]
    if re.match(OP_GTE, tail):
        return "gte"
    if re.match(OP_LTE, tail):
        return "lte"
    return "eq"


def _storage_type(label):
    l = (label or "").lower()
    if "ssd" in l or "nvme" in l or "m.2" in l:
        return "SSD"
    if "hdd" in l or "ハードディスク" in l:
        return "HDD"
    if "emmc" in l:
        return "eMMC"
    return None


def _mem_storage(t, w):
    if re.search(r"(?<![0-9.])\d+\s*[〜~]\s*\d+\s*(?:GB|G)(?![A-Za-z0-9])", t, re.I):
        w.append("容量が範囲(〜)で書かれています。両端を別々の値として扱いました")
        t = re.sub(r"(?<![0-9.])(\d+)\s*[〜~]\s*(\d+)\s*(GB|G)(?![A-Za-z0-9])", r"\1GB/\2GB", t, flags=re.I)
    mem = {"value": None, "op": None, "values": None}
    st = {"type": None, "gb": None, "op": None, "values": None}
    hdd_gb = None
    toks = []
    for m in CAP.finditer(t):
        v = float(m.group(1))
        unit = m.group(2).upper()
        gb = v * (TB_GB if unit.startswith("T") else 1)
        gb = int(gb) if gb == int(gb) else gb
        toks.append({"m": m, "gb": gb, "unit": unit, "kind": None, "stype": None})
    consumed = []   # 「直前の見出し」として使った範囲
    # 1) 直前の見出し
    for tk in toks:
        pre = t[max(0, tk["m"].start() - 14):tk["m"].start()]
        mm = re.search(r"(%s)[\s:=]*[\[(（]?\s*$" % MEM_LABEL, pre, re.I)
        if mm:
            tk["kind"] = "mem"
            consumed.append(tk["m"].start() - len(pre) + mm.start(1))
            continue
        mm = re.search(r"(%s)[\s:=]*[\[(（]?\s*(?:[^\s0-9A-Za-z]{0,3})?\s*$" % ST_LABEL, pre, re.I)
        if mm:
            tk["kind"] = "st"
            tk["stype"] = _storage_type(mm.group(1))
            consumed.append(tk["m"].start() - len(pre) + mm.start(1))
    # 連続する数字(8GB/16GB・8GB, 16GB)は、直前の見出しを引き継ぐ
    for i in range(1, len(toks)):
        if toks[i]["kind"] is None and toks[i - 1]["kind"]:
            between = t[toks[i - 1]["m"].end():toks[i]["m"].start()]
            if re.fullmatch(r"\s*(?:/|・|,|、|or|または|もしくは|〜|~)\s*", between):
                toks[i]["kind"] = toks[i - 1]["kind"]
                toks[i]["stype"] = toks[i - 1]["stype"]
    # 2) 直後の見出し(8GB メモリ / 256GB SSD)。ほかの数字の見出しに使った語は使わない
    for tk in toks:
        if tk["kind"]:
            continue
        post = t[tk["m"].end():tk["m"].end() + 10]
        mm = re.match(r"\s{0,1}(%s)" % MEM_LABEL, post, re.I)
        if mm:
            tk["kind"] = "mem"
            continue
        mm = re.match(r"\s{0,1}(%s)" % ST_LABEL, post, re.I)
        if mm and (tk["m"].end() + mm.start(1)) not in consumed:
            tk["kind"] = "st"
            tk["stype"] = _storage_type(mm.group(1))
    # 3) 見出しなし: TB・128GB以上はストレージ、小さい数字はメモリ
    for tk in toks:
        if tk["kind"]:
            continue
        if tk["unit"].startswith("T") or tk["gb"] >= 128:
            tk["kind"] = "st"
        elif tk["gb"] in (2, 3, 4, 6, 8, 12, 16, 20, 24, 32, 48, 64):
            tk["kind"] = "mem"
    mems = [tk for tk in toks if tk["kind"] == "mem"]
    sts = [tk for tk in toks if tk["kind"] == "st"]
    # メモリ
    if mems:
        vals = sorted({tk["gb"] for tk in mems})
        if len(vals) == 1:
            mem["value"] = vals[0]
            mem["op"] = _op_after(t, mems[-1]["m"].end())
            if mem["op"] == "lte":
                w.append("メモリは『以下』の指定です")
        else:
            mem["op"] = "any"
            mem["values"] = vals
            w.append("メモリ容量が複数(%s)書かれているので、1つには決めていません" % "/".join(f"{v}GB" for v in vals))
    elif re.search(r"(?:%s)\s*[:=]?\s*%s" % (MEM_LABEL, ANY_WORD), t, re.I):
        mem["op"] = "any"
    elif re.search(MEM_LABEL, t, re.I):
        w.append("メモリ容量を読み取れませんでした")
    # ストレージ
    ssd = [tk for tk in sts if tk["stype"] == "SSD"]
    hdd = [tk for tk in sts if tk["stype"] == "HDD"]
    emmc = [tk for tk in sts if tk["stype"] == "eMMC"]
    other = [tk for tk in sts if tk["stype"] is None]

    def pick(group, typ):
        vals = sorted({tk["gb"] for tk in group})
        if len(vals) == 1:
            return typ, vals[0], _op_after(t, group[-1]["m"].end()), None
        w.append("%sの容量が複数(%s)書かれているので、1つには決めていません" % (typ or "ストレージ", "/".join(f"{v}GB" for v in vals)))
        return typ, None, "any", vals
    if ssd:
        st["type"], st["gb"], st["op"], st["values"] = pick(ssd, "SSD")
        if hdd:
            vals = sorted({tk["gb"] for tk in hdd})
            hdd_gb = vals[0] if len(vals) == 1 else None
            if len(vals) > 1:
                w.append("HDDの容量が複数書かれています")
    elif hdd:
        st["type"], st["gb"], st["op"], st["values"] = pick(hdd, "HDD")
    elif emmc:
        st["type"], st["gb"], st["op"], st["values"] = pick(emmc, "eMMC")
        w.append("eMMCです(SSD/HDDではありません)")
    elif other:
        st["type"], st["gb"], st["op"], st["values"] = pick(other, None)
        w.append("ストレージの種類(SSD/HDD)が書かれていません")
    elif re.search(r"(?:SSD|HDD|ストレージ)\s*[:=]?\s*%s" % ANY_WORD, t, re.I):
        m = re.search(r"(SSD|HDD)", t, re.I)
        st["type"] = m.group(1).upper() if m else None
        st["op"] = "any"
    elif re.search(r"SSD|HDD|ストレージ", t, re.I):
        m = re.search(r"SSD|HDD", t, re.I)
        w.append("ストレージ容量を読み取れませんでした")
        st["type"] = m.group(0).upper() if m else None
    if re.search(r"SSD\s*(?:or|または|もしくは|/)\s*HDD|HDD\s*(?:or|または|もしくは|/)\s*SSD", t, re.I) and not (ssd and hdd):
        w.append("SSDかHDDか、どちらかという書き方です")
    if st["values"] is None:
        del st["values"]
    if mem["values"] is None:
        del mem["values"]
    return mem, st, hdd_gb


# ---------------------------------------------------------------- OS
def _os(t, w):
    out = {"name": None, "edition": None, "bit": None, "version": None}
    ms = list(re.finditer(r"(?<![A-Za-z])(?:Windows|Win|ウィンドウズ)\s*[-]?\s*(11|10|8\.1|8|7|XP|Vista)(?![0-9])", t, re.I))
    names = sorted({m.group(1) for m in ms})
    if len(names) == 1:
        out["name"] = "Windows " + names[0]
    elif len(names) > 1:
        w.append("OSが複数(Windows %s)書かれているので、1つには決めていません" % "/".join(names))
    elif re.search(r"(?<![A-Za-z])(?:OS)\s*[:=]?\s*(?:なし|無し|無|不要)|OSなし|OS無し|OSレス|OS抜き", t, re.I):
        w.append("OSなしと書かれています")
    if ms:
        seg_start = ms[0].start()
        seg = t[seg_start:seg_start + 70].replace("\n", " ")
        seg = re.split(r"office|オフィス", seg, flags=re.I)[0]
        e = re.search(r"(?<![A-Za-z])(Professional|Pro|Home|Enterprise|Education|Ent)(?![a-z])", seg, re.I)
        if e:
            out["edition"] = {"professional": "Pro", "pro": "Pro", "home": "Home", "enterprise": "Enterprise", "ent": "Enterprise", "education": "Education"}[e.group(1).lower()]
        b = {x for x in re.findall(r"(64|32)\s*(?:-?bit|ビット)", seg, re.I)}
        if not b:
            b = {x for x in re.findall(r"(64|32)\s*(?:-?bit|ビット)", t, re.I)}
        if len(b) == 1:
            out["bit"] = int(next(iter(b)))
        elif len(b) > 1:
            w.append("32bitと64bitの両方が書かれています")
        v = re.findall(r"(?<![0-9A-Za-z])(\d{2}H[12])(?![0-9A-Za-z])", t, re.I)
        v = sorted({x.upper() for x in v})
        if len(v) == 1:
            out["version"] = v[0]
        elif len(v) > 1:
            out["version"] = v[-1]  # 範囲表記 → 新しい方を採用
            w.append("OSのバージョンが範囲(%s)なので新しい方(%s)にしました" % ("/".join(v), v[-1]))
    return out


# ---------------------------------------------------------------- 画面・解像度
def _screen(t, w):
    vals = []
    for m in re.finditer(r"(?<![0-9A-Za-z.])(\d{1,2}(?:\.\d)?)\s*(?:インチ|型|inch|in(?![A-Za-z])|\"|″|”)", t, re.I):
        v = float(m.group(1))
        if 7 <= v <= 34:
            vals.append(v)
    vals = sorted(set(vals))
    if len(vals) == 1:
        return vals[0]
    if len(vals) > 1:
        w.append("画面サイズが複数(%s)書かれているので、1つには決めていません" % "/".join(str(v) for v in vals))
    return None


def _resolution(t, w):
    out = {"values": [], "mixed": False, "op": None}
    work = re.sub(r"(?:Intel\s*)?U?HD\s*(?:Graphics|グラフィックス?|ｸﾞﾗﾌｨｯｸｽ)\s*\d*|UHD\s*\d{3}|Iris\s*\w+", " ", t, flags=re.I)
    found = set()
    unknown = []
    for m in re.finditer(r"(?<![0-9])(\d{3,4})\s*[x×*]\s*(\d{3,4})(?![0-9])", work, re.I):
        k = (int(m.group(1)), int(m.group(2)))
        if k in RES_PX:
            found.add(RES_PX[k])
        else:
            unknown.append(f"{k[0]}x{k[1]}")
    work = re.sub(r"(?<![0-9])\d{3,4}\s*[x×*]\s*\d{3,4}(?![0-9])", " ", work, flags=re.I)
    for pat, name in ((r"Full\s*HD|フル\s*HD|FHD|1080p", "FHD"), (r"WUXGA", "WUXGA"), (r"WQHD|QHD", "QHD"), (r"4K|UHD|2160p", "4K"),
                      (r"(?<![A-Za-z])HD\s*[+＋](?![A-Za-z0-9])", "HD+")):
        if re.search(pat, work, re.I):
            found.add(name)
            work = re.sub(pat, " ", work, flags=re.I)
    if re.search(r"(?<![A-Za-z])HD(?![A-Za-z0-9])", work):
        found.add("HD")
    for u in re.findall(r"WQXGA|WXGA\+?|QHD\+|WQUXGA|XGA|SXGA|UXGA", work, re.I):
        unknown.append(u.upper())
    out["values"] = [x for x in RES_ORDER if x in found]
    out["mixed"] = len(out["values"]) > 1
    if out["values"]:
        out["op"] = "gte" if re.search(r"(?:FHD|フルHD|Full\s*HD|WUXGA|QHD|4K|HD)\s*以上", t, re.I) else "eq"
    if unknown:
        w.append("対応していない解像度の表記があります(%s)" % "・".join(sorted(set(unknown))))
    if re.search(r"解像度\s*[:=]?\s*" + ANY_WORD, t):
        out["op"] = "any"
    return out


# ---------------------------------------------------------------- 有無(カメラ・無線・Bluetooth・有線LAN・Office)
def _presence(t, label_re, name, w):
    pos = neg = unk = False
    for m in re.finditer(label_re, t, re.I):
        tail = t[m.end():m.end() + 14]
        tail = re.split(r"[\n、,，/／・]", tail)[0]
        tail = re.sub(r"^[\s　\]】）)］：:＝=]+", "", tail)
        if re.match(r"\s*[:=]?\s*" + ANY_WORD, tail):
            unk = True
        elif re.search(EXT, tail[:8], re.I):
            unk = True
            w.append("%sは外付け/子機の記載です。内蔵の有無は分かりません" % name)
        elif re.match(r"\s*[:=]?\s*[(（]?\s*" + NEG, tail):
            neg = True
        else:
            pos = True
    if pos and neg:
        w.append("%sの有無が、有りと無しの両方で書かれています" % name)
        return None
    if neg:
        return False
    if pos:
        return True
    return None


def _office(t, w):
    found = False
    pos = neg = False
    for m in re.finditer(r"(?:Microsoft\s*365|Office\s*365|M365)|(?<![A-Za-z])(?:MS[\s\-]*|Microsoft\s*)?(?:Office|オフィス)", t, re.I):
        pre = t[max(0, m.start() - 4):m.start()]
        if re.search(r"WPS\s*$", pre, re.I):
            w.append("WPS Office の記載です(Microsoft Office ではありません)")
            continue
        found = True
        tail = re.split(r"[\n、,，/／]", t[m.end():m.end() + 24])[0]
        tail = re.sub(r"^[\s　\]】）)］：:＝=]+", "", tail)
        if re.match(r"\s*[:=]?\s*(?:" + ANY_WORD + ")", tail):
            w.append("Officeは不問と書かれています")
            continue
        if re.match(r"\s*[:=]?\s*[(（]?\s*(?:" + NEG + r"|不要|抜き|別売)", tail):
            neg = True
        else:
            pos = True
    ver = None
    if pos:
        m = re.search(r"(?:Office|オフィス)\s*(?:H&B|HB|Home\s*&?\s*Business|Personal|Professional|Standard|ホーム|ビジネス|パーソナル|\s)*\s*(20(?:10|13|16|19|21|24))", t, re.I)
        if m:
            ver = m.group(1)
    if pos and neg:
        w.append("Officeの有無が、有りと無しの両方で書かれています")
        return False, None
    return (True if pos else False), ver


# ---------------------------------------------------------------- 本体
def parse_spec(text):
    w = []
    t = _norm(text)
    cpu = _cpu(t, w)
    mem, st, hdd_gb = _mem_storage(t, w)
    os_ = _os(t, w)
    res = _resolution(t, w)
    office, office_ver = _office(t, w)
    out = {
        "cpu": cpu,
        "memory_gb": mem,
        "storage": st,
        "os": os_,
        "screen_inch": _screen(t, w),
        "resolution": res,
        "camera": _presence(t, r"(?:Web|ウェブ|内蔵)?\s*(?:カメラ|ｶﾒﾗ)|webcam", "カメラ", w),
        "wifi": _presence(t, r"Wi-?\s?Fi|WLAN|無線\s*LAN|無線(?!\s*マウス|\s*キーボード)", "Wi-Fi", w),
        "bluetooth": _presence(t, r"Bluetooth|ブルートゥース", "Bluetooth", w),
        "wired_lan": _presence(t, r"有線\s*LAN|LAN\s*(?:端子|ポート)|イーサネット|Ethernet|RJ-?45|(?<![線A-Za-z])LAN(?![A-Za-z端ポケ])", "有線LAN", w),
        "office": office,
    }
    if hdd_gb is not None:
        out["hdd_gb"] = hdd_gb
    if office_ver:
        out["office_version"] = office_ver
    out["warnings"] = w
    return out


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(parse_spec(sys.stdin.read()), ensure_ascii=False, indent=2))
