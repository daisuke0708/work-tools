#!/usr/bin/env python3
"""
出荷連絡ジェネレーター(kintone 直接接続 / 読み取り専用)

- kintone のレコードと添付ファイル(納品書PDF)を REST API で直接取得
  ※ kintone 側の設定変更は不要。読み取りしか行いません
- 営業向けの出荷連絡文を生成(送り状番号・納品日・配送業者は画面で入力/選択)
- 文面 + kintone上の納品書PDF を、チャットワークにそのまま送信

標準ライブラリだけで動きます。  使い方:  python app.py  (または start.bat をダブルクリック)
"""
import threading
import time
import base64
import gzip
import http.client
import io
import nouhin
import json
import os
import queue
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))


def load_config():
    path = os.path.join(HERE, "config.json")
    if not os.path.exists(path):
        ex = os.path.join(HERE, "config.example.json")
        if os.path.exists(ex):   # 無いときは、見本から作る(★の所を書き換えてください)
            import shutil
            shutil.copyfile(ex, path)
            sys.exit("config.json がなかったので、見本から作りました。★の所を書き換えて保存してから、もう一度 start.bat を起動してください。")
        sys.exit("config.json がありません。config.example.json をコピーして config.json にし、設定してください。")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


CFG = load_config()
KINTONE = CFG["kintone"]
BASE = KINTONE.get("base_url") or f"https://{KINTONE['domain']}/k/v1"
PORT = int(CFG.get("port", 8000))
LIST_LIMIT = 50
CHATWORK_MAX_BYTES = 5 * 1024 * 1024  # チャットワークのファイル上限(5MB)

# ====================================================================
# 納品内訳のルール(ここを直せば抜き出し方を調整できます)
# ====================================================================
# 筐体名として、メーカー名のあと何語まで拾うか(例: HP ProBook 450 G9 → 3語)
MODEL_TOKENS = 3

# (表示する名前, 読み取るときの表記ゆれ)
MAKERS = [
    ("NEC", ["NEC", "日本電気"]),
    ("Fujitsu", ["Fujitsu", "Fujitus", "富士通"]),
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
# 大文字小文字をそろえるシリーズ名(versaPro → VersaPro)
SERIES = ["VersaPro", "LIFEBOOK", "ProBook", "EliteBook", "ZBook", "ThinkPad", "ThinkBook", "IdeaPad", "Latitude",
          "Inspiron", "Vostro", "Surface", "MacBook", "VAIO", "dynabook", "Aspire", "TravelMate", "Satellite"]
SERIES_MAP = {s.lower(): s for s in SERIES}

# 筐体名ではない行(値引き・送料など)
EXCLUDE_RE = re.compile(r"値引|割引|出精|特別|サービス|送料|手数料|小計|合計|消費税|保証|キャンペーン|無料|クーポン|ポイント|返品|セットアップ|キッティング")
# 「CPU:…」「【メモリ】…」のようなスペック行(筐体名を探すとき飛ばす)
SPEC_LABEL = re.compile(r"^[【\[]?(?:cpu|os|ssd|hdd)(?![a-z])|^[【\[]?(?:メモリ|モニター|ディスプレイ|解像度|画面|カメラ|テンキー|wi-?fi|無線|有線|備考|付属品|容量|ストレージ|office)", re.I)
# 「メーカー:」「機種:」などの見出し
LABEL_PREFIX = re.compile(r"^(?:[【\[](?:メーカー|機種|型番|モデル|品名|商品名)[】\]]|(?:メーカー|機種|型番|モデル|品名|商品名)\s*[:：])\s*")
PAREN = re.compile(r"[（(][^）)]*[）)]")
# 筐体名に含めない一般名詞
GENERIC = {"ノートPC", "ノートパソコン", "パソコン", "PC", "ノート", "デスクトップ", "デスクトップPC", "ノートブック"}
# ここから先は「スペック」なので筐体名に含めない
SPEC_RE = re.compile(
    r"^(?:cpu|core|celeron|pentium|ryzen|athlon|intel|amd|xeon|windows|win\d*$|office|ms-?office|ssd|hdd|emmc|メモリ|液晶|中古|新品|"
    r"リユース|再生品|整備品|美品|wi-?fi|dvd|bluetooth|テンキー|i[3579](?:-|$)|第\d+世代|"
    r"\d+(?:\.\d+)?(?:gb|tb|mb|g|t)(?![a-z0-9])|\d+(?:\.\d+)?(?:型|インチ|inch|台))",
    re.I,
)

# 付属品
DEFAULT_ACCESSORIES = "ACアダプター"  # 記載がなければこれ
# 「付属品:」の見出しがなくても、付属品とみなす行(キーワード)
ACCESSORY_RE = re.compile(r"アダプタ|充電器|電源コード|電源ケーブル|ACコード|マウス|バッグ|バック(?!ライト)|ケース|ケーブル|ストラップ|スタンド|ドック|リカバリ|取扱説明書|保証書")
# 見出しなしの末尾の行のうち、スペックっぽいものは付属品にしない
PLAIN_SPEC_RE = re.compile(r"カメラ|テンキー|lan|無線|wi-?fi|bluetooth|cpu|core|celeron|ryzen|メモリ|ssd|hdd|windows|office|解像度|インチ|型|ディスプレイ|モニター|液晶|dvd|hd|usb|hdmi|bit|世代|gb", re.I)


def _maker_pattern(alias):
    if re.search(r"[ァ-ヴー]", alias):  # 「モデル」の中の「デル」などを誤検出しない
        return rf"(?<![ァ-ヴー]){re.escape(alias)}(?![ァ-ヴー])"
    return rf"(?<![A-Za-z]){re.escape(alias)}(?![A-Za-z])"


MAKER_RES = [(name, re.compile("|".join(_maker_pattern(a) for a in aliases), re.I)) for name, aliases in MAKERS]


def find_maker(line):
    """行の中で最初に出てくるメーカー名 → (表示名, 末尾位置)。なければ None。"""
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
    """メーカー名 + 筐体名 と、その行の番号を返す。見つからなければ ('', -1)。"""
    body = []
    for i, ln in enumerate(lines):
        b = re.split(r"[【\[]?付属品", ln)[0].strip()  # 「付属品」以降は筐体名に含めない
        if b:
            body.append((i, b))
    for i, b in body:  # 1) メーカー名を含む行(「メーカー不問(HP、NEC等)」やスペック行は除く)
        if "不問" in b or SPEC_LABEL.match(b):
            continue
        clean = PAREN.sub("", b)
        mk = find_maker(clean)
        if mk:
            name, end = mk
            return " ".join([name] + model_tokens(clean[end:], MODEL_TOKENS)), i
    for i, b in body:  # 2) メーカー名なし: 書いてあるものだけ(値引き・スペック行は除く)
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


def _is_labeled(ln):
    return bool(re.search(r"[:：]", ln)) or ln[:1] in ("【", "[")


# 付属品ではないもの: OS(win11など)・納品先の住所や宛名・各種の番号
BAD_ACC_RE = re.compile(r"〒|\d{3}-\d{4}|様\s*$|御中|納品先|稟議|発注番号|注文番号|[都道府県].{0,12}[市区町村郡].*\d|^\s*win(?:dows)?\s*\d*\s*(?:pro|home|プロ|ホーム)?\s*$|^\s*windows\s*\d|^\s*os\b|^\s*office", re.I)
# 納品内訳の行ではないもの(番号・納品先のメモ)
NOT_ITEM_RE = re.compile(r"^\s*(?:稟議|発注|注文|PO|ＰＯ)\s*番号|^\s*納品先|^\s*〒", re.I)


def unlabeled_accessories(lines, title_idx):
    """「付属品:」の見出しがない付属品の行(例: 末尾の ACアダプター / 中古有線マウス / PCバッグ)。"""
    labeled = {i for i, ln in enumerate(lines) if _is_labeled(ln)}
    start = max(list(labeled) + [title_idx]) + 1  # 最後の「項目名:値」行より後ろ = 末尾のかたまり
    out = []
    cut = next((i for i, ln in enumerate(lines) if re.match(r"\s*(?:納品先|〒)", ln)), len(lines))  # 「納品先」以降は宛先のメモ
    for i, ln in enumerate(lines):
        if i >= cut:
            break
        if i == title_idx or i in labeled or "付属品" in ln or EXCLUDE_RE.search(ln) or BAD_ACC_RE.search(ln):
            continue
        if ACCESSORY_RE.search(ln) or (title_idx >= 0 and i >= start and not PLAIN_SPEC_RE.search(ln)):
            out.append(ln)
    return out


def parse_row(text):
    """納品内訳1件分(複数行)から (筐体名, 付属品のリスト) を取り出す。
    筐体名 = メーカー名 + 筐体名(例: NEC VersaPro / HP 450G9)
    付属品 = 「付属品:xxx」「付属品:【xxx】」「【付属品】xxx」の xxx と、見出しなしの末尾の付属品行。
             何も書かれていなければ ACアダプター
    """
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    title, tidx = pick_title(lines)
    found = []
    for ln in lines:
        m = re.search(r"[【\[]?付属品[】\]]?\s*[:：]?\s*(.*)", ln)
        if not m:
            continue
        val = m.group(1).strip()
        wrapped = re.fullmatch(r"[【\[](.*)[】\]]", val)
        if wrapped:
            val = wrapped.group(1).strip()
        if val and val != "付属品":  # 中身が未記入のひな形は無視
            found.append(val)
    for extra in unlabeled_accessories(lines, tidx):
        if not any(extra in f for f in found):
            found.append(extra)
    return title, found


def parse_items(text):
    """(筐体名, 付属品) を返す。付属品が何も書かれていなければ ACアダプター。"""
    title, found = parse_row(text)
    return title, ("、".join(found) if found else DEFAULT_ACCESSORIES)


import unicodedata as _ud

# ---- 新しい読み取りルール(いろいろな書き方に対応) ----
MODEL_TOKENS = 4
SERIES += ["OptiPlex", "ProDesk", "EliteDesk", "ESPRIMO", "Lifebook", "VersaPro", "ThinkCentre", "Pavilion", "Spectre", "iPhone", "iPad"]
SERIES_MAP = {s.lower(): s for s in SERIES if s not in ("Lifebook",)}
SERIES_MAP["lifebook"] = "LIFEBOOK"
SERIES_MAP["mate"] = "Mate"
# 機種名からメーカーを補う(メーカーが書かれていないとき)
MAKER_BY_MODEL = [
    (r"lifebook|esprimo", "Fujitsu"), (r"versapro|\bmate\b|\blavie\b", "NEC"), (r"let[’']?s\s*note|レッツノート", "Panasonic"),
    (r"latitude|optiplex|inspiron|vostro|precision", "Dell"), (r"probook|prodesk|elitebook|elitedesk|elite\s*dragonfly|zbook|\b450\s*g|\b630\s*g|\b830\s*g",
     "HP"), (r"thinkpad|thinkcentre|thinkbook|ideapad", "Lenovo"), (r"surface", "Microsoft"), (r"^g\d{2}\b|dynabook", "dynabook"),
]
SPEC_RE = re.compile(SPEC_RE.pattern + r"|以下|指定$|\d{4}年|.*モデル$|レンタル|として|のみ|先に|不問|混合|^用$|^等$|^又は|^または|^もしくは|^型番指定|^請求書", re.I)
EXCLUDE_RE = re.compile(EXCLUDE_RE.pattern + r"|費用|料金|代金|請求|不足金|減額|入金|相殺|初期|増設|交換|対応$|作業料|レンタル期間|契約期間|納品をさせ|お値引|出精|修理希望|不具合")
ACCESSORY_RE = re.compile(ACCESSORY_RE.pattern + r"|キーボード|keyboard|バッテリー|wifi.{0,3}(?:端子|子機)|子機|電源タップ|タッチペン|変換|フィルム|ライトニング|HDMI|DP.{0,3}ケーブル|ライセンスカード|USBメモリ|ヘッドセット", re.I)
NOT_ITEM_RE = re.compile(NOT_ITEM_RE.pattern + r"|^\s*(?:納品完了日|納品日|入金|事前入金)|^\s*[《<【\[]?\s*(?:納品先|備考|請求書|ご?注文|注文No|PO|宛名|届け先)|^\s*[\d,]+\s*円|^\s*\d{4}年\d+月|保証期間|^\s*[・･]?\s*(?:DB|[A-Z]{2,4})\w*\d{3,}\s*$|^\s*[・･]\s*\S+\s*$", re.I)
SOFT_RE = re.compile(r"WPS|ノートン|norton|ウイルスバスター|ウイルス対策|セキュリティソフト|ライセンス", re.I)
DEVICE_ONLY_ACC = re.compile(r"^(?:ノート)?(?:PC|パソコン)?(?:バ[ッ]?グ|バック|ケース)$")
LABELS = ("メーカー", "機種", "型番", "モデル", "品名", "商品名", "商品", "製品", "付属品", "付属", "サービス品", "特別サービス品", "接続端子", "備考", "ソフト", "オプション", "ポート", "インターフェース?", "インターフェイス", "状態")
LABEL_RE = re.compile(r"^(?:%s)\s*[:]\s*" % "|".join(LABELS))
RENTAL_RE = re.compile(r"\s*[①-⑩]?\s*1?\s*[カヵか]月あたり.*$|\s*\d+\s*[カヵか]月.*$")
ACC_NEG = re.compile(r"不問|不要|無し|なし|ありません|別売|不可|^[-ー―]+$|^無$")
# 付属品を付けない指示(既定のACアダプター等を足さない)
ACC_NONE_RE = re.compile(
    r"付属品\s*[:：]?\s*(?:は|も)?\s*(?:なし|無し|不要|いりません|いらない|ありません|付けない|つけない)"
    r"|(?:本体|筐体|PC|パソコン)\s*(?:だけ|のみ)(?:で|を)?(?:いい|よい|お願い|送|発送|出荷|$|。|、|\s)"
    r"|付属品\s*は\s*(?:向こう|先方|お客様|現地|別途)"
    r"|(?:AC\s*)?アダプタ[ー]?\s*(?:は)?\s*(?:不要|いりません|いらない|なし|無し)", re.I)
# 条件付きの付属品(条件に合うか分からないので入れず、確認メモに出す)
ACC_COND_RE = re.compile(r"の場合|のときは|の時は|であれば|だったら|なら\s*[^。\n]{0,20}(?:付属|同梱|付き)")
# 本体の状態・仕様の記載(付属品ではない)
ACC_STATE_RE = re.compile(
    r"バッテリー\s*(?:新品|良品|良好|劣化|健康|容量|残量|交換済|チェック|OK|NG|良好品)"
    r"|(?:新品|良品|良好な?|劣化した?)\s*バッテリー"
    r"|キーボード\s*(?:跡|傷|汚れ|テカリ|へたり|不良|故障)"
    r"|^(?:【?状態】?|Bランク|Aランク|Cランク|ランク[ABC])", re.I)
# 同義語(重複を消すときの正規化)
ACC_SYNONYMS = {"kb": "キーボード", "キーボード": "キーボード", "電源アダプター": "ACアダプター",
                "電源アダプタ": "ACアダプター", "acアダプタ": "ACアダプター", "acアダプター": "ACアダプター"}


def _acc_key(a):
    """付属品の重複判定キー(KB=キーボード、電源アダプター=ACアダプター 等)。"""
    k = re.sub(r"[\s　]+", "", (a or "")).lower()
    k = re.sub(r"アダプタ(?:[-‐]|(?!ー))", "アダプター", k)
    return ACC_SYNONYMS.get(k, k)


def _dedupe_acc(acc):
    """同義語を含めて付属品の重複を消す。表示は正規化した名前(KB→キーボード等)にする。"""
    seen, out = set(), []
    for a in acc or []:
        a = (a or "").strip()
        if not a:
            continue
        canon = ACC_SYNONYMS.get(re.sub(r"[\s　]+", "", a).lower(), a)
        k = _acc_key(canon)
        if k not in seen:
            seen.add(k)
            out.append(canon)
    return out


def _is_state_acc(a, explicit=False):
    """状態・仕様の記載なら True(付属品にしない)。バッテリーは予備等の明示があるときだけ付属品。"""
    if ACC_STATE_RE.search(a or ""):
        return True
    if "バッテリー" in (a or "") and not re.search(r"予備|交換用|追加|もう1|もう１|2個|２個", a):
        # 「付属品:バッテリー」と明示されたものは残す。それ以外(備考・状態・見出しなし)は本体仕様とみなす
        return not explicit
    return False


def accessory_notes(texts):
    """条件付き付属品など、自動で入れずに人に確認してほしい記載の確認メモ。"""
    notes = []
    for t in texts or []:
        for ln in re.split(r"[\n\r]+", t or ""):
            if ACC_COND_RE.search(ln) and ACCESSORY_RE.search(ln):
                notes.append("条件付き付属品の記載があります(自動では入れていません。条件に合うか確認してください): 「" + ln.strip()[:60] + "」")
    return list(dict.fromkeys(notes))


def _norm_text(text):
    text = re.sub(r"[①-⑳◆◇■□▼▽●○]", "", text or "")
    text = re.sub(r"【([^】\n]{1,40})】", lambda m: "【" + re.sub(r"\s+", "", m.group(1)).replace("メ-カ-", "メーカー") + "】", text)
    text = re.sub(r"【[^】\n]*(?:専用|セール|価格|限定|スマイル|特価|決算|授業用|単位|統一|カメラ付|office，|Windows\d+)[^】\n]*】", "", text)
    text = re.sub(r"(?i)let[’‘'`´]?\s*[sｓ]\s*note", "Let’s note", text)
    t = _ud.normalize("NFKC", text)
    t = t.replace("\u3000", " ").replace("\t", " ").replace("\r", "")
    t = t.replace("➡", "→").replace("⁻", "-").replace("⁺", "+")
    # 見出しの括弧をそろえる: 【メーカー】xxx / <メーカー>xxx / メーカー】xxx → メーカー:xxx
    lab = "|".join(LABELS + ("CPU", "メモリ", "SSD", "HDD", "OS", "ストレージ", "モニターサイズ", "ディスプレイ", "解像度", "カメラ", "テンキー", "WIFI", "WiFi", "LAN", "無線LAN", "有線LAN", "カラー", "出力ポート", "バッテリー"))
    t = re.sub(r"[【\[<＜]\s*(%s)\s*[】\]>＞]\s*:?\s*" % lab, lambda m: "\n" + m.group(1) + ":", t)
    t = re.sub(r"(^|\n)\s*(%s)\s*[】\]>＞]\s*:?" % lab, lambda m: m.group(1) + m.group(2) + ":", t)
    t = re.sub(r"(?<=[^\n:\s])\s*(付属品)\s*[:]", r"\n\1:", t)        # 「無線LAN付属品:ACアダプター」
    t = re.sub(r"(付属品)\s*[:]\s*(?=\n|$)", r"\1:", t)
    t = re.sub(r"(^|\n)\s*付属品?[ ]+(?=\S)", r"\1付属品:", t)
    t = re.sub(r"(^|\n)\s*(メーカー|CPU|メモリ|SSD|OS|ストレージ|型番|ソフト)[ ]+(?=\S)", r"\1\2:", t, flags=re.I)
    t = re.sub(r"\n{2,}", "\n", t)
    return t


def _clean_acc(s):
    s = re.sub(r"着払い?\s*伝票(?:同封)?", "", s).strip(" 、,/・")
    s = re.sub(r"[（(][^）)]*[）)]\s*$", "", s).strip()
    s = re.sub(r"^全員\s*", "", s)
    s = re.sub(r"(?:のみ)?(?:が)?(?:付属|同梱|付き|つき|あり|有り|搭載|付)$", "", s).strip(" 　:")
    s = re.sub(r"のみ$", "", s)
    s = re.sub(r"アダプタ(?:[-‐]|(?!ー))", "アダプター", s)
    s = re.sub(r"^付属品?\s*", "", s).strip()
    return s


def _split_outside_paren(val):
    """括弧の外の読点・カンマだけで分ける(括弧内の「7070の場合、ケーブル付属」を割らない)。"""
    parts, buf, depth = [], "", 0
    for ch in val or "":
        if ch in "（([":
            depth += 1
        elif ch in "）)]":
            depth = max(0, depth - 1)
        if depth == 0 and ch in "、,，":
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    out = []
    for p in parts:
        out += re.split(r"\s{2,}|(?<=\d)\.(?=\D)|(?<=[ァ-ヴ一-龥])[+＋](?=[ァ-ヴ一-龥A-Za-z])|(?<=[ァ-ヴ一-龥ー])\s*&\s*(?=[ァ-ヴ一-龥A-Za-z])", p)
    return out


def _split_acc(val, explicit=False):
    out = []
    val = re.sub(r"(アダプタ|アダプター|ケーブル)・", r"\1、", val or "")
    val = re.sub(r"^(?:特別)?サービス品?\s*:?\s*", "", val)
    for p in _split_outside_paren(val):
        raw = p.strip()
        if ACC_COND_RE.search(raw):
            continue   # 条件付きは入れない(accessory_notes で確認メモに出す)
        p = _clean_acc(raw.strip("（()）"))
        if p and not ACC_NEG.search(p) and not BAD_ACC_RE.search(p) and not re.search(r"office|オフィス", p, re.I) \
                and not _is_state_acc(p, explicit=explicit):
            out.append(p)
    return _dedupe_acc(out)


def _display_maker(model_text):
    for pat, mk in MAKER_BY_MODEL:
        if re.search(pat, model_text, re.I):
            return mk
    return ""


def _title_from(text, kind="pc"):
    """メーカー名や機種の入った文字から、'メーカー 機種' を作る。"""
    text = RENTAL_RE.sub("", text or "")
    text = re.sub(r"^[①-⑩]\s*", "", text)
    if re.match(r"^\s*BTO", text, re.I):
        return "BTO PC"
    clean = PAREN.sub("", text).strip(" /|｜、,:")
    if not clean:
        return ""
    makers = []
    for name, rx in MAKER_RES:
        if rx.search(clean) and name not in makers:
            makers.append(name)
    if re.search(r"混合|不問", text):
        return re.sub(r"\s+", " ", re.sub(r"[()（）]", " ", text)).strip(" /|｜、,:")[:40]
    if len(makers) > 1 or re.search(r"等$", clean):
        return re.sub(r"\s+", " ", re.split(r"\s*/\s*|\s*[|｜]\s*", clean)[0]).strip()[:40]
    mon = re.search(r"^(.*?(?:モニター|ディスプレイ)(?:\s*[\d.]+\s*(?:型|インチ|inch))?)", clean)
    if mon and not re.search(r"cpu|メモリ|世代", clean, re.I):
        return re.sub(r"\s+", " ", mon.group(1)).strip()
    mk = find_maker(clean)
    if mk:
        name, end = mk
        rest = model_tokens(clean[end:], MODEL_TOKENS)
        return " ".join([name] + rest)
    toks = model_tokens(clean, MODEL_TOKENS)
    if not toks:
        return ""
    t = " ".join(toks)
    pre = _display_maker(t)
    if pre and not t.lower().startswith(pre.lower()):
        t = pre + " " + t
    return t


SPEC_LINE = re.compile(r"^(?:cpu|メモリ|ssd\s*[:\d]|ssd$|hdd\s*[:\d]|ストレージ|intel|core|i[3579][- ]|ryzen|\d+gb)", re.I)
SKIP_LINE = re.compile(r"^(?:os|windows|win\d|ディスプレイ|モニター(?:サイズ)?|画面|解像度|カメラ|テンキー|wifi|lan|ram|rom|(?:usb|vga|hdmi|dp)(?![^\s:]*(?:ケーブル|端子))|容量|色|状態|キャリア|バッテリー|重量|約)\s*[:\d ]?", re.I)
MON_LINE = re.compile(r"^(?!.*(?:cpu|メモリ))((?:[A-Za-z]+\s*)?(?:中古|新品)?\s*(?:\d+(?:\.\d+)?\s*(?:型|インチ|inch)\s*)?(?:モニター|ディスプレイ)(?:\s*\d+(?:\.\d+)?\s*(?:型|インチ|inch))?)")
MAKERS[1] = ("Fujitsu", ["Fujitsu", "Fujitus", "Fuijitsu", "Fujitu", "富士通"])
MAKER_RES = [(name, re.compile("|".join(_maker_pattern(x) for x in aliases), re.I)) for name, aliases in MAKERS]
MAKER_BY_MODEL.append((r"x1\s*carbon", "Lenovo"))


def parse_row(text):
    """納品内訳1件分から (筐体名, 付属品のリスト)。
    いろいろな書き方(【メーカー】…/<メーカー>…/メーカー:…/見出しなし/1行にまとめた書き方)に対応する。"""
    t = _norm_text(text)
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()]
    lab = {}
    for ln in lines:
        m = LABEL_RE.match(ln)
        if m:
            lab.setdefault(m.group(0).split(":")[0].strip(), []).append(ln[m.end():].strip())
    # ---- 筐体名 ----
    title = ""
    for ln in lines[:6]:
        if LABEL_RE.match(ln) or NOT_ITEM_RE.search(ln) or SPEC_LINE.match(ln) or SKIP_LINE.match(ln) or EXCLUDE_RE.search(ln) \
                or OFFICE_RE.search(ln) or SOFT_RE.search(ln) or re.match(r"^(?:対応機種|対応|※)", ln):
            continue
        if find_maker(PAREN.sub("", ln)):
            title = _title_from(re.split(r"付属品", ln)[0])
            if title and re.search(r"レンタル料", ln) and lab.get("製品"):
                main = re.split(r"\d+\s*[カヵか]月|×|@", lab["製品"][0])[0].strip()
                if main and main not in title:
                    title = f"{title} {main}"
            break
    if not title:
        for ln in lines[:2]:
            mm = MON_LINE.match(ln) if not LABEL_RE.match(ln) else None
            if mm and not find_maker(ln):
                title = re.sub(r"\s+", " ", mm.group(1)).strip()
                break
    maker_val = "" if title else next((v for v in lab.get("メーカー", []) if v), "")
    prod_val = next((v for k in ("製品", "品名", "商品名", "商品", "機種", "型番", "モデル") for v in lab.get(k, []) if v and not re.fullmatch(r"不問|なし|無し|-", v)), "")
    if maker_val:
        cand = maker_val
        if prod_val and prod_val not in maker_val:
            first_maker = find_maker(PAREN.sub("", RENTAL_RE.sub("", maker_val)))
            only_maker = first_maker and not model_tokens(PAREN.sub("", RENTAL_RE.sub("", maker_val))[first_maker[1]:], 1)
            if only_maker or re.search(r"[①-⑩]|レンタル", maker_val) or not first_maker:
                cand = RENTAL_RE.sub("", maker_val) + " " + re.split(r"\d+\s*[カヵか]月|×|@", prod_val)[0]
        title = _title_from(cand)
    elif prod_val and not title:
        title = _title_from(re.split(r"\d+\s*[カヵか]月|×|@", prod_val)[0])
    # メーカー名だけのとき: 次の行や備考から機種名を探す
    if title and title in {n for n, _ in MAKERS}:
        for i, ln in enumerate(lines):
            if LABEL_RE.match(ln) and ln.startswith("メーカー"):
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                if nxt and not LABEL_RE.match(nxt) and not SPEC_LINE.match(nxt) and not EXCLUDE_RE.search(nxt):
                    more = model_tokens(PAREN.sub("", nxt), MODEL_TOKENS)
                    if more:
                        title = " ".join([title] + more)
                        break
        else:
            for ln in lines:
                mk = find_maker(PAREN.sub("", ln))
                if mk and mk[0] == title and not ln.startswith("メーカー"):
                    more = model_tokens(PAREN.sub("", ln)[mk[1]:], MODEL_TOKENS)
                    if more:
                        title = " ".join([title] + more)
                        break
    if not title:
        # 見出しのない書き方: 最初の「機種らしい」行
        for ln in lines:
            if LABEL_RE.match(ln) or SPEC_LINE.match(ln) or SKIP_LINE.match(ln) or EXCLUDE_RE.search(ln) or NOT_ITEM_RE.search(ln) or re.match(r"^(?:対応機種|対応)", ln):
                continue
            if re.search(r"付属品|^※", ln):
                continue
            b = re.split(r"付属品", ln)[0]
            tt = _title_from(b)
            if tt:
                title = tt
                break
    if not title:   # 機種名が見つからない: 最初の「それらしい」行をそのまま(スペック・見出し・費用などは除く)
        for ln in lines:
            if LABEL_RE.match(ln) or SPEC_LINE.match(ln) or SKIP_LINE.match(ln) or EXCLUDE_RE.search(ln) or NOT_ITEM_RE.search(ln) or SOFT_RE.search(ln) \
                    or re.match(r"^(?:対応機種|対応|※)", ln) or re.search(r"付属品|office|メモリ|cpu|世代|\d+\s*gb", ln, re.I) or PLAIN_SPEC_RE.search(ln) and not re.search(r"[ァ-ヴ一-龥]{3}", ln):
                continue
            title = re.sub(r"\s+", " ", PAREN.sub("", ln)).strip()[:30]
            break
    # ---- 付属品 ----
    found = []
    for k in ("付属品", "付属", "サービス品", "特別サービス品"):
        for v in lab.get(k, []):
            found += _split_acc(v, explicit=True)
    for v in lab.get("接続端子", []) + lab.get("ポート", []):
        for a in _split_acc(v):
            if ACCESSORY_RE.search(a) and not re.search(r"hdmi|vga|dp|usb|type", a, re.I):
                found.append(a)
    # 備考からは「付き・同梱・付属」等の明示があるものだけ拾う(状態・仕様の記載を拾わない)
    for v in lab.get("備考", []):
        for raw in _split_outside_paren(v):
            if not re.search(r"付き|つき|同梱|付属|同封|付いて|ついて", raw):
                continue
            for a in _split_acc(raw):
                if ACCESSORY_RE.search(a) and not re.search(r"hdmi|vga|dp|usb|type", a, re.I):
                    found.append(a)
    # 商品名の括弧内の「○○付属」(例: Surface Go2(キーボード付属))と、
    # ラベルを問わない「外付け○○端子/子機」の明示表現は拾う
    for ln in lines:
        if ACC_COND_RE.search(ln):
            continue
        for m in re.finditer(r"[（(]([^）)]{1,30}?)(?:付属|付き|つき|同梱)[）)]", ln):
            a = _clean_acc(m.group(1))
            if a and ACCESSORY_RE.search(a) and not _is_state_acc(a):
                found.append(a)
        for m in re.finditer(r"外付け[^\s、,，）)]{0,14}?(?:端子|子機)", ln):
            found.append(m.group(0))
    for i, ln in enumerate(lines):
        if LABEL_RE.match(ln) or ln.startswith("付属") or ln.startswith("※") or ln == title:
            continue
        if SPEC_LINE.match(ln) or SKIP_LINE.match(ln) or EXCLUDE_RE.search(ln) or BAD_ACC_RE.search(ln) or SOFT_RE.search(ln) or re.search(r"office|オフィス", ln, re.I) or ":" in ln:
            continue
        if re.match(r"^(?:対応機種|対応)", ln) or len(ln) > 30 or ln.endswith(("。", "いる", "ます")):
            continue
        if PLAIN_SPEC_RE.search(ln) and not re.search(r"アダプタ|ケーブル|マウス|キーボード|充電", ln):
            continue
        if ACCESSORY_RE.search(ln) and not find_maker(ln):
            for a in _split_acc(re.sub(r"着払い?\s*伝票(?:同封)?", "、", ln)):
                if a not in title:
                    found.append(a)
    found = _dedupe_acc(found)
    # 「付属品なし」「本体だけ」等の指示があれば、既定のACアダプターを足さない。
    # 明示された付属品がある場合はそちらを優先する(矛盾は送信前チェックで拾う)。
    if not found and ACC_NONE_RE.search(t):
        found = [NONE_ACC]
    return title, found


QTY_TXT = re.compile(r"([0-9]+)\s*台(?:\s*[+＋]\s*([0-9]+)\s*台)*")


def _text_qty(line):
    """『G83 7台+2台』『QV9 28台』『G83 6+予備機2』→ (名前, 台数の文字)。なければ None。"""
    m = re.match(r"^(.*?)\s*[×x]?\s*(\d+)\s*台((?:\s*[+＋]\s*\d+\s*台)*)\s*$", line)
    if m and m.group(1).strip():
        n = int(m.group(2)) + sum(int(x) for x in re.findall(r"\d+", m.group(3) or ""))
        return m.group(1).strip(), str(n)
    m = re.match(r"^(.*?)\s+(\d+)\s*\+\s*予備機\s*(\d+)\s*$", line)
    if m:
        return m.group(1).strip(), f"{m.group(2)}台+予備機{m.group(3)}台"
    return None


def _multi_models(lines):
    """『HP 450G7×8 / HP 450G8×7』『G9 1台 / G7 3台』のように、機種と台数が並んだ行。2行以上あるときだけ。"""
    out = []
    for ln in lines:
        for seg in re.split(r"\s{2,}", ln):
            m = re.match(r"^(.*?)\s*[×xX✕]\s*(\d+)\s*$", seg.strip()) or re.match(r"^([A-Za-z0-9’'\-/ ]+?)\s*(\d+)\s*台(?:\s|$)", seg.strip())
            if m and m.group(1).strip() and re.search(r"[A-Za-z0-9]", m.group(1)) and not EXCLUDE_RE.search(m.group(1)):
                out.append((m.group(1).strip(), m.group(2)))
    return out if len(out) >= 2 else []


def _kind_default(text, title):
    """付属品の記載がないときの既定: パソコン→ACアダプター、モニター→電源ケーブル、スマホ・タブレットは書かない"""
    if ACC_NONE_RE.search(text or ""):
        return ""
    if re.search(r"モニター|ディスプレイ", title) and not re.search(r"cpu|メモリ", text, re.I):
        return "電源ケーブル"
    if re.search(r"iphone|ipad|スマホ|タブレット", title, re.I):
        return ""
    if not _is_spec_text([l.strip() for l in text.split("\n")]) and find_maker(title) is None and not _display_maker(title):
        return ""
    return DEFAULT_ACCESSORIES


NONE_ACC = "(付属品なし)"
STRONG_EX = re.compile(r"費用|料金|代金|請求|増設|交換(?!品)|換装|作業費|送料|値引|割引|保証|キッティング|手数料|設定|梱包|初期|減額|入金|相殺|出精")


def _is_spec_text(tl):
    return any(SPEC_LINE.match(l) or re.search(r"\bcpu\b|メモリ|\bssd\b|\bcore\s*i[3579]|\bi[3579]-\d", l, re.I) for l in tl)


def items_from_rows(rows):
    """rows=[(商品の文字, 台数)] → (納品内訳の文字列, 付属品のリスト)
    メーカー+筐体名+台数の行を作る。値引き・送料・Officeなどは飛ばし、マウスなどだけの行は付属品へ。"""
    lines, acc = [], []

    def add_item(title, qty):
        title = re.sub(r"(?i)\b(\S+)\s+\1\b", r"\1", title).rstrip(" /|｜、,")
        entry = f"{title} {qty}台" if re.fullmatch(r"\d+", str(qty or "")) else (f"{title} {qty}" if qty else title)
        entry = entry.replace("台台", "台")
        if entry not in lines:
            lines.append(entry)

    for text, qty in rows:
        t = _norm_text(text)
        tl = [l.strip() for l in t.split("\n") if l.strip()]
        if not tl:
            continue
        first = tl[0]
        body = [LABEL_RE.sub("", l) if LABEL_RE.match(l) else l for l in tl]
        if PACKAGING_RE.search(first):
            continue
        spec = _is_spec_text(tl)
        has_acc_label = any(re.match(r"^(?:付属品?)", l) for l in tl)
        flat = PAREN.sub("", " ".join(tl))
        # Office・ウイルス対策などのソフト(と見出しだけの行)だけの内訳
        if not spec and all((not l) or OFFICE_RE.search(l) or SOFT_RE.search(l) or re.match(r"^(?:オプション|ソフト)\s*:?\s*$", l) for l in body):
            continue
        if NOT_ITEM_RE.search(first) or re.search(r"様\s*$", first) and not spec:
            continue
        if CHAKU_RE.search(first) and find_maker(first) is None and not spec:
            continue
        # マウス・バッグ・ケーブルなど、付属品だけの行
        first_acc = ACCESSORY_RE.search(PAREN.sub("", first)) and not find_maker(first) and not LABEL_RE.match(first)
        is_mon = bool(re.search(r"モニター|ディスプレイ", first)) and not re.search(r"ケーブル|アダプタ", first)
        if not spec and not has_acc_label and not is_mon and (len(tl) <= 2 or first_acc) and ACCESSORY_RE.search(flat) and not STRONG_EX.search(flat):
            for a in _split_acc(re.sub(r"\s+", " ", " ".join(body[:1] if first_acc and len(body) > 2 else body))):
                if a not in acc:
                    acc.append(a)
            continue
        ids0 = [1 for l in tl if re.match(r"^[A-Za-z]{2,4}-\d+-\d+\s+", l)]
        if not spec and STRONG_EX.search(first) and not find_maker(first) and not _multi_models(tl) and len(ids0) < 2:
            continue   # 値引き・送料・保証・キッティングなど
        if not spec and re.search(r"充電器|アダプタ", first) and not find_maker(first):
            continue
        # 機種と台数が並んだ行 (HP 450G7×8 / G9 1台 / 管理番号つきの機種の羅列)
        ids = [m.group(1) for l in tl for m in [re.match(r"^[A-Za-z]{2,4}-\d+-\d+\s+(.+)$", l)] if m]
        multi = _multi_models(tl)
        if len(ids) >= 2:
            from collections import Counter
            for name, c in Counter(ids).items():
                tt = _title_from(name) or name
                add_item(tt, str(c))
            continue
        if multi:
            head, _a = parse_row(text)
            for name, q in multi:
                tt = _title_from(name) or name
                if head and find_maker(head) and not find_maker(name) and head not in tt:
                    tt = f"{head} {name}"
                add_item(tt, q)
            found_m = []
            for l in tl:
                if re.search(r"マウス|キーボード|バッグ", l) and not find_maker(l):
                    found_m += _split_acc(re.sub(r"全員|あり|有り", "", l))
            acc.extend(a for a in found_m if a not in acc)
            continue
        title, found = parse_row(text)
        if not title:
            if not spec or not re.search(r"cpu\s*:?\s*[A-Za-z0-9]|core\s*i[3579]|i[3579]-|世代", t, re.I):
                continue
            cpu = re.search(r"(?:core\s*)?i\s?[3579][- ]?\d*\s*(?:世代)?|ryzen\s*\d|celeron|pentium", t, re.I)
            kind = "デスクトップ" if "デスクトップ" in t else ("ノートパソコン" if re.search(r"ノート", t) else "パソコン")
            title = f"機種指定なし({kind}{' ' + cpu.group(0).strip() if cpu else ''})"
        q = fmt_qty(qty)
        tq = _text_qty(first) if len(tl) == 1 else None
        if tq:
            title = _title_from(tq[0]) or tq[0]
            if not q or q in ("0", "1"):
                q = tq[1]
                if q.endswith("台") is False and "台" in q:
                    pass
        add_item(title, q)
        if found:
            acc.extend(found)
        else:
            d = _kind_default(t, title)
            acc.append(d if d else NONE_ACC)
    parts = []
    for a in acc:
        for p in _split_outside_paren(a):
            p = p.strip()
            if p and not BAD_ACC_RE.search(p):
                parts.append(p)
    parts = _dedupe_acc(parts)
    if len(parts) > 1 and NONE_ACC in parts:
        parts = [p for p in parts if p != NONE_ACC]
    return "\n".join(lines), parts


def fmt_qty(q):
    """数値フィールドの値('10' や '10.0')を台数表記用に整える。"""
    q = str(q or "").strip()
    try:
        f = float(q)
        return str(int(f)) if f == int(f) else q
    except ValueError:
        return q


# ====================================================================
# kintone
# ====================================================================
def auth_headers():
    """ログイン名+パスワードが入っていればそちら、なければ APIトークンで接続。"""
    user, pw = KINTONE.get("username"), KINTONE.get("password")
    if user and pw:
        cred = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode()
        return {"X-Cybozu-Authorization": cred}
    return {"X-Cybozu-API-Token": KINTONE.get("api_token", "")}


# kintoneへの接続は使い回す(毎回TLS接続し直すと、一覧の6問い合わせぶん遅くなる)。
# 応答は読み切ってから返すので、接続はすぐ次の問い合わせに使える。
_CONN_POOL = queue.Queue(maxsize=8)


class _KintoneResponse:
    """urlopen の戻り値と同じ使い方ができる、読み切り済みの応答。"""

    def __init__(self, body, headers):
        self._body = io.BytesIO(body)
        self.headers = headers

    def read(self, *args):
        return self._body.read(*args)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._body.close()
        return False


def _checkout_conn(parsed, wait):
    try:
        conn = _CONN_POOL.get_nowait()
        reused = True
    except queue.Empty:
        cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = cls(parsed.hostname, parsed.port, timeout=wait)
        reused = False
    conn.timeout = wait
    if conn.sock is not None:
        conn.sock.settimeout(wait)
    return conn, reused


def _checkin_conn(conn, ok):
    if not ok:
        conn.close()
        return
    try:
        _CONN_POOL.put_nowait(conn)
    except queue.Full:
        conn.close()


def kintone_open(path, params=None):
    """kintoneに接続。たまに遅い/つながらないときのため、短めに待って、だめなら最大3回までやり直す。"""
    import socket
    url = f"{BASE}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    parsed = urllib.parse.urlparse(url)
    target = parsed.path + (("?" + parsed.query) if parsed.query else "")
    headers = dict(auth_headers(), **{"Accept-Encoding": "gzip"})
    last = None
    for i, wait in enumerate((12, 20, 30)):
        fresh_retry = False
        while True:
            conn, reused = _checkout_conn(parsed, wait)
            try:
                conn.request("GET", target, headers=headers)
                res = conn.getresponse()
                body = res.read()
                _checkin_conn(conn, not res.will_close)
                if (res.headers.get("Content-Encoding") or "").lower() == "gzip" and body:
                    body = gzip.decompress(body)
                if res.status >= 400:
                    err = urllib.error.HTTPError(url, res.status, res.reason, res.headers, io.BytesIO(body))
                    if res.status < 500 and res.status != 429:
                        raise err  # 権限や条件のまちがい等は、やり直しても同じ
                    last = err
                else:
                    return _KintoneResponse(body, res.headers)
                break
            except urllib.error.HTTPError:
                raise
            except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError) as e:
                conn.close()
                if reused and not fresh_retry:
                    fresh_retry = True  # 使い回しの接続が切れていただけ。新しくつないで1回だけやり直す
                    continue
                last = e
                break
            except (http.client.HTTPException, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
                conn.close()
                last = e
                break
        time.sleep(0.3 * (i + 1))
    raise last


_RCACHE = {}
_RCACHE_TTL = 30  # 秒。同じ条件の読み込みを、すぐ繰り返さない(検索ボタンの手動更新では消す)


def _get_records(query, app=None, fields=None):
    """fields を指定すると、その項目だけ取得(通信量が減って速い)。"""
    import time
    key = (app, query, tuple(fields or ()))
    hit = _RCACHE.get(key)
    if hit and time.time() - hit[0] < _RCACHE_TTL:
        return hit[1]
    params = {"app": app or KINTONE["app_id"], "query": query}
    for i, f in enumerate(fields or ()):
        params[f"fields[{i}]"] = f
    with kintone_open("/records.json", params) as res:
        data = json.load(res).get("records", [])
    if len(_RCACHE) > 300:
        _RCACHE.clear()
    _RCACHE[key] = (time.time(), data)
    return data


def _pmap(fn, items):
    """同時に実行して、順番どおりの結果を返す(kintoneへの問い合わせを並行にして速くする)。"""
    from concurrent.futures import ThreadPoolExecutor
    items = list(items)
    if len(items) <= 1:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=min(8, len(items))) as ex:
        return list(ex.map(fn, items))


# ---- 項目コード確認(どのアプリにどんな項目があるか) ----
APPS = CFG.get("apps") or {"出荷アプリ": KINTONE.get("app_id")}
SKIP_TYPES = {"LABEL", "SPACER", "HR"}


def _short(v, typ=""):
    if typ == "SUBTABLE":
        return f"(表 {len(v or [])}行)"
    if isinstance(v, list):
        parts = [str(x.get("name") or x.get("code") or "") if isinstance(x, dict) else str(x) for x in v]
        v = "、".join(p for p in parts if p)
    return re.sub(r"\s+", " ", str(v or "")).strip()[:40]


def discover_fields(app_id, with_values=False):
    """アプリの項目一覧(コード・項目名・種類・例の値)。項目名の取得に権限が足りなければコードだけ。"""
    note, props = "", {}
    try:
        with kintone_open("/app/form/fields.json", {"app": app_id}) as res:
            props = json.load(res).get("properties", {})
    except urllib.error.HTTPError as e:
        note = f"項目名の取得には権限が足りませんでした(HTTP {e.code})。コードと種類だけ表示します。"
    sample = {}
    try:
        recs = _get_records("order by $id desc limit 1", app_id)
        sample = recs[0] if recs else {}
    except urllib.error.HTTPError as e:
        note += f" レコードを取得できませんでした(HTTP {e.code})。"

    def row(code, label, typ, inner=False):
        f = sample.get(code) or {}
        ex = _short(f.get("value"), typ) if (with_values and f) else ""
        return {"code": code, "label": ("(表の中) " if inner else "") + label, "type": typ or f.get("type", ""), "sample": ex}

    rows = []
    if props:
        for code, p in props.items():
            if p.get("type") in SKIP_TYPES:
                continue
            rows.append(row(code, p.get("label", ""), p.get("type", "")))
            if p.get("type") == "SUBTABLE":
                for c2, p2 in (p.get("fields") or {}).items():
                    rows.append({"code": c2, "label": "(表の中) " + p2.get("label", ""), "type": p2.get("type", ""), "sample": ""})
    else:
        for code, f in sample.items():
            if not code.startswith("$"):
                rows.append(row(code, "", f.get("type", "")))
    return {"app": app_id, "fields": rows, "note": note.strip()}


def kintone_file(file_key):
    with kintone_open("/file.json", {"fileKey": file_key}) as res:
        return res.read(), res.headers.get_content_type()


# ====================================================================
# 出荷管理(24)・案件管理(11)・サポート管理(17) の読み取り
#   一覧   : 出荷管理(請求書番号ごと)と サポート管理(修理品の発送)
#   足りない情報 : 出荷管理の「親レコード番号」「請求書番号」で 案件管理 を探して補う
# ※ フィールドコードを変えたいときは、ここの文字を直します
# ====================================================================
APP_CASE = int(APPS.get("案件管理") or 11)
APP_SHIP = int(APPS.get("出荷管理") or 24)
APP_SUPPORT = int(APPS.get("サポート管理") or 17)

SHIP = {"invoice": "invoice_no", "customer": "customer_name", "date": "delivery_date", "deleted": "is_deleted",
        "group": "group_key", "divide": "divide_delivery", "parent": "parent_record_id", "pdf": "delivery_pdf", "status": "ステータス",
        "table": "delivery", "t_item": "item_name", "t_qty": "quantity", "t_addr": "delivery_address", "t_to": "recipient", "t_zip": "post_code"}
CASE = {"invoice": "invoice_no", "customer": "customer_name", "address": "住所_登録情報", "date": "delivery_date",
        "record": "record", "pdf": "delivery_pdf", "acc": "チェックボックス_2",
        "table": "delivery", "t_item": "item_name", "t_qty": "quantity", "t_addr": "delivery_address",
        "prod": "influence_product_detail_table", "p_item": "influence_item_name", "p_qty": "influence_quantity",
        "zip": "郵便番号_登録情報", "t_zip": "post_code", "tel": "文字列__1行__3", "dept": "文字列__1行__0", "contact": "文字列__1行__1"}
SUPP = {"invoice": "請求書番号", "customer": "会社名", "date": "納品日", "id": "Support_ID", "status": "ステータス",
        "table": "交換商品", "t_item": "品名_交換品", "t_qty": "活動_台数", "t_addr": "住所_納品", "t_to": "宛名_納品", "t_zip": "郵便番号_納品", "contact": "活動_先方担当者"}


def val(rec, code):
    """項目の値を文字列で(チェックボックスなどの複数選択は「、」でつなぐ)。"""
    v = ((rec or {}).get(code) or {}).get("value")
    if isinstance(v, list):
        v = "、".join(str(x.get("name") or x.get("code") or "") if isinstance(x, dict) else str(x) for x in v)
    return "" if v is None else str(v).strip()


def vals(rec, code):
    v = ((rec or {}).get(code) or {}).get("value")
    return [str(x) for x in v] if isinstance(v, list) else ([str(v)] if v else [])


def sub_rows(rec, table):
    return [r.get("value") or {} for r in (((rec or {}).get(table) or {}).get("value") or [])]


def files_of(rec, code=None):
    """添付ファイル(code を指定すればその項目だけ、省略すれば全部の添付項目)。"""
    out = []
    for c, f in (rec or {}).items():
        if not isinstance(f, dict) or f.get("type") != "FILE" or (code and c != code):
            continue
        for item in f.get("value") or []:
            out.append({"fileKey": item.get("fileKey", ""), "name": item.get("name", ""), "size": item.get("size", "")})
    return out


def _q(text):
    return text.replace("\\", "\\\\").replace('"', '\\"')


_DASHES = "‐‑‒–—―−－─━-"
_CORPS = re.compile(r"株式会社|有限会社|合同会社|\(株\)|\(有\)|\(同\)")


def nkey(text):
    """検索用にそろえる: 全角半角・大文字小文字・ひらがな/カタカナ・伸ばし棒(ー ― − など)・空白や記号の違いを無くす。"""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = "".join("ー" if ch in _DASHES else ch for ch in t)
    t = "".join(chr(ord(ch) + 0x60) if "ぁ" <= ch <= "ゖ" else ch for ch in t)
    t = _CORPS.sub("", t)
    return re.sub(r"[\s　・･.,、。()（）「」『』\[\]【】/／:：]", "", t)


def kw_match(keyword, texts):
    """キーワードをスペースで分けたすべてが、どれかの文字に含まれる(伸ばし棒の有無は無視)。"""
    blob = nkey(" ".join(texts))
    blob2 = blob.replace("ー", "")
    for tok in re.split(r"[\s　]+", (keyword or "").strip()):
        k = nkey(tok)
        if k and k not in blob and k.replace("ー", "") not in blob2:
            return False
    return True


def fetch_list(app, codes, dcode, keyword, fields=None, heavy=None):
    """一覧用に取得。キーワードなし: これから(着日が明日以降・近い順)+過ぎたもの+日付なし。キーワードあり: 新しい500件を、そろえた文字で絞り込む。"""
    import datetime
    today = datetime.date.today().isoformat()
    if keyword.strip():
        if heavy and fields and heavy in fields:
            # 検索は2段階: まず表(納品内訳)なしの軽い項目だけで500件を絞り込み、
            # 当たった分だけ表つきで取り直す(500件ぶんの内訳テキストを運ばない)
            light = [f for f in fields if f != heavy]
            recs = _get_records("order by $id desc limit 500", app, light)
            hits = [r for r in recs if kw_match(keyword, [val(r, c) for c in codes])]
            ids = [val(r, "$id") for r in hits if val(r, "$id").isdigit()]
            if not ids:
                return []
            try:
                chunks = [ids[i:i + 100] for i in range(0, len(ids), 100)]
                full = [r for part in _pmap(
                    lambda c: _get_records(f"$id in ({', '.join(c)})", app, fields), chunks) for r in part]
                by_id = {val(r, "$id"): r for r in full}
                return [by_id[i] for i in ids if i in by_id]
            except urllib.error.HTTPError as e:
                if e.code != 400:
                    raise
                # $id in (...) が使えない環境では、従来どおり500件を表つきで取る
        recs = _get_records("order by $id desc limit 500", app, fields)
        return [r for r in recs if kw_match(keyword, [val(r, c) for c in codes])]

    def one(q):
        try:
            return _get_records(q, app, fields)
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            return []
    qs = (f'{dcode} > "{today}" order by {dcode} asc limit 100', f'{dcode} <= "{today}" order by {dcode} desc limit 40',
          f'{dcode} = "" order by $id desc limit 20')
    return [r for part in _pmap(one, qs) for r in part]


def list_app(app, codes, keyword, soft_limit=100):
    """最新から取得。キーワードがあれば codes のどれかに含むもの(検索条件が使えない型なら取得後に絞り込み)。"""
    order = f"order by $id desc limit {soft_limit}"
    if not keyword:
        return _get_records(order, app)
    cond = " or ".join(f'{c} like "{_q(keyword)}"' for c in codes)
    try:
        return _get_records(f"({cond}) {order}", app)
    except urllib.error.HTTPError as e:
        if e.code != 400:
            raise
    recs = _get_records("order by $id desc limit 500", app)
    return [r for r in recs if any(keyword in val(r, c) for c in codes)]


def check_fields(app_name, recs, top, inner=None):
    """設定したコードがレコードに無いとき知らせる。top={コード:項目名}、inner={表のコード:[中のコード]}"""
    if not recs:
        return []
    have = set()
    for r in recs:
        have |= {c for c in r if not c.startswith("$")}
    warns = [f"{app_name}に「{label}」({code})が見つかりません。" for code, label in top.items() if code not in have]
    for table, codes in (inner or {}).items():
        used = set()
        for r in recs:
            for row in sub_rows(r, table):
                used |= set(row)
        if used:
            warns += [f"{app_name}の表「{table}」の中に「{c}」が見つかりません。" for c in codes if c not in used]
    return warns


# Microsoft Office(ソフト)は納品内訳に入れない
OFFICE_RE = re.compile(r"(?:新品\s*|中古\s*)?(?:microsoft|ms|ｍｓ|マイクロソフト)?\s*(?:office|オフィス)\s*(?:home|personal|professional|standard|ビジネス|[0-9０-９]{2,4}|ホーム)|microsoft\s*365|office\s*365|マイクロソフト\s*365", re.I)
PACKAGING_RE = re.compile(r"^\s*(?:段ボール|ダンボール|箱)?\s*[0-9０-９]{2,3}\s*(?:サイズ|size|ｻｲｽﾞ)|^\s*(?:段ボール|ダンボール)", re.I)


def _has_pc_body(items):
    """内訳にPC本体(またはモニター)があるか。付属品だけの発送では False。"""
    for ln in (items or "").split("\n"):
        ln = ln.strip()
        if not ln:
            continue
        if find_maker(ln) or _display_maker(ln) or re.search(r"モニター|ディスプレイ|パソコン|ノート|デスクトップ|タブレット|スマホ|iPhone|iPad|Surface", ln, re.I):
            return True
        if re.search(r"\d+\s*台", ln) and not ACCESSORY_RE.search(re.sub(r"\d+\s*台", "", ln)):
            return True
    return False


def acc_text(acc, items=None):
    """付属品の文字。ACアダプターの記載がなく、マウスなどだけのときは ACアダプター も付ける。
    ただし内訳にPC本体がない(付属品だけの発送)ときは付けない。"""
    acc = _dedupe_acc([x for x in acc if x != NONE_ACC] if any(x != NONE_ACC for x in acc) else acc)
    if acc and all(x == NONE_ACC for x in acc):
        return ""
    has_body = True if items is None else _has_pc_body(items)
    if not acc:
        return DEFAULT_ACCESSORIES if has_body else ""
    if has_body and not any(re.search(r"アダプタ|充電器|電源ケーブル|電源コード", a) for a in acc) \
            and all(re.search(r"マウス|キーボード|ケース|バッグ|バック|ストラップ|スタンド|端子|子機|フィルム|タッチペン", a) for a in acc):
        # デスクトップはACアダプターではなく電源ケーブル
        default = "電源ケーブル" if re.search(r"OptiPlex|ProDesk|EliteDesk|ThinkCentre|ESPRIMO|Mate|デスクトップ", items or "", re.I) else DEFAULT_ACCESSORIES
        acc = [default] + acc
    return "、".join(acc)


# (items_from_rows は下の「新しい読み取りルール」にあります)


def _rows_of(rec, m):
    return [(val(r, m["t_item"]), fmt_qty(val(r, m["t_qty"]))) for r in sub_rows(rec, m["table"])]



# 一覧は30秒だけ使い回す(開き直し・再読み込みが速くなる)。検索ボタンの手動更新では取り直す。
# 起動直後の先読みと画面からの取得が重なったら、同じ取得を共有する(問い合わせを2倍にしない)。
_LIST_CACHE = {}
_LIST_INFLIGHT = {}
_LIST_LOCK = threading.Lock()
_LIST_TTL = 30
_FIRST_LIST_DONE = threading.Event()


def shipment_list(keyword="", refresh=False):
    key = (keyword or "").strip()
    with _LIST_LOCK:
        hit = _LIST_CACHE.get(key)
        if hit and not refresh and time.time() - hit[0] < _LIST_TTL:
            return hit[1]
        slot = _LIST_INFLIGHT.get(key)
        if slot is None:
            slot = _LIST_INFLIGHT[key] = [threading.Event(), None, None]
            leader = True
        else:
            leader = False
    if not leader:
        slot[0].wait()
        if slot[2] is not None:
            raise slot[2]
        return slot[1]
    try:
        if refresh:
            _RCACHE.clear()  # 手動更新はレコードの控えも捨てて、本当に取り直す
        result = _shipment_list(keyword)
        with _LIST_LOCK:
            _LIST_CACHE[key] = (time.time(), result)
        slot[1] = result
        return result
    except BaseException as e:  # noqa: BLE001  待っている側にも同じ失敗を伝える
        slot[2] = e
        raise
    finally:
        with _LIST_LOCK:
            _LIST_INFLIGHT.pop(key, None)
        slot[0].set()
        _FIRST_LIST_DONE.set()


def _shipment_list(keyword=""):
    """左の一覧: 出荷管理(請求書番号ごと)とサポート管理。"""
    out, warns = [], []
    sup_fields = [SUPP[k] for k in ("invoice", "customer", "date", "id", "status", "table")] + ["$id"]
    ship_fields = [SHIP[k] for k in ("invoice", "customer", "date", "deleted", "group", "divide", "status", "table")] + ["$id"]
    sup_box = {}

    def load_support():
        try:
            sup_box["recs"] = fetch_list(APP_SUPPORT, [SUPP["invoice"], SUPP["customer"], SUPP["id"]], SUPP["date"], keyword, sup_fields, heavy=SUPP["table"])
        except Exception as e:  # noqa: BLE001  サポート管理が読めなくても出荷管理の一覧は出す
            sup_box["err"] = e
    import threading
    th = threading.Thread(target=load_support, daemon=True)
    th.start()  # サポート管理の読み込みを、出荷管理と同時に進める
    ship = fetch_list(APP_SHIP, [SHIP["invoice"], SHIP["customer"]], SHIP["date"], keyword, ship_fields, heavy=SHIP["table"])
    ship.sort(key=lambda r: -int(val(r, "$id") or 0))  # 同じ請求書番号は、新しい登録(IDが大きい)を残す
    warns += check_fields("出荷管理", ship, {SHIP["invoice"]: "請求書番号", SHIP["customer"]: "顧客名", SHIP["date"]: "納品日"},
                          {SHIP["table"]: [SHIP["t_item"], SHIP["t_qty"], SHIP["t_addr"]]})
    seen = set()
    for r in ship:
        if val(r, SHIP["deleted"]):  # 「チェックボックス is_deleted」にチェック=削除扱い
            continue
        inv = val(r, SHIP["invoice"])
        # 同じ請求書番号は、新しく登録された(IDが大きい)1件だけ。「分納の有無」が なし 以外のときだけ、グループごとに1件
        k = (inv, val(r, SHIP["group"])) if val(r, SHIP["divide"]) not in ("", "なし") else (inv,)
        if inv and k in seen:
            continue
        seen.add(k)
        items, _ = items_from_rows(_rows_of(r, SHIP))
        out.append({"key": "ship:" + val(r, "$id"), "rec": val(r, "$id"), "kind": "出荷", "invoice": inv, "customer": val(r, SHIP["customer"]),
                    "date": val(r, SHIP["date"])[:10], "items": items, "status": val(r, SHIP["status"])})
    th.join()
    try:
        if "err" in sup_box:
            raise sup_box["err"]
        sup = sup_box.get("recs", [])
        warns += check_fields("サポート管理", sup, {SUPP["invoice"]: "請求書番号", SUPP["customer"]: "会社名", SUPP["date"]: "納品日"},
                              {SUPP["table"]: [SUPP["t_item"], SUPP["t_qty"]]})
        for r in sup:
            items, _ = items_from_rows(_rows_of(r, SUPP))
            out.append({"key": "supp:" + val(r, "$id"), "rec": val(r, "$id"), "kind": "サポート", "invoice": val(r, SUPP["invoice"]) or val(r, SUPP["id"]),
                        "customer": val(r, SUPP["customer"]), "date": val(r, SUPP["date"])[:10], "items": items,
                        "status": val(r, SUPP["status"])})
    except Exception as e:  # noqa: BLE001  サポート管理が読めなくても出荷管理の一覧は出す
        warns.append(f"サポート管理を読めませんでした: {e}")
    today = __import__("datetime").date.today().isoformat()
    for o in out:
        o["bucket"] = "nodate" if not o["date"] else ("future" if o["date"] > today else "past")
    rid = lambda o: int(o["rec"]) if o["rec"].isdigit() else 0
    future = sorted([o for o in out if o["bucket"] == "future"], key=lambda o: (o["date"], -rid(o)))
    nodate = sorted([o for o in out if o["bucket"] == "nodate"], key=lambda o: -rid(o))
    past = sorted([o for o in out if o["bucket"] == "past"], key=lambda o: (o["date"], rid(o)), reverse=True)[:40]
    out = future[:150] + nodate + past
    return {"records": out, "warnings": warns, "today": today,
            "fetched_at": time.strftime("%H:%M")}


def find_case(ship_rec):
    """出荷管理のレコードに対応する案件管理のレコード(親レコード番号 → 請求書番号の順に探す)。"""
    pid = val(ship_rec, SHIP["parent"])
    queries = []
    if pid.isdigit():
        queries.append(f'{CASE["record"]} = {int(pid)}')
    inv = val(ship_rec, SHIP["invoice"])
    if inv:
        queries.append(f'{CASE["invoice"]} = "{_q(inv)}"')
    for q in queries:
        try:
            recs = _get_records(q + " limit 1", APP_CASE)
        except urllib.error.HTTPError:
            continue
        if recs:
            return recs[0]
    return None


def _norm(text):
    """比較用: 全角半角をそろえて空白を全部消す(「1-2 3」と「1-2　3」を同じ住所とみなす)。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


def _place_key(addr):
    """「番地まで」(空白で区切った先頭の部分、短ければ次の部分まで)を、納品先の同一判定に使う。
    建物名・宛名・階数の書き方が違っても、同じ場所なら1つの納品先にまとめる。"""
    toks = unicodedata.normalize("NFKC", addr or "").split()
    key = ""
    for t in toks:
        key += t
        if len(key) >= 8:
            break
    return key


def _group_by_address(rows, m):
    groups, shown = {}, {}
    for r in rows:
        a = val(r, m["t_addr"])
        k = _place_key(a)
        groups.setdefault(k, []).append(r)
        shown.setdefault(k, a)
    # 住所の空欄の行のうち、商品ではないもの(マウス・送料・保証など)は、最初の納品先に付ける(別の納品先に切り離さない)
    if "" in groups and len(groups) > 1:
        keep, extra = [], []
        for r in groups[""]:
            (extra if not items_from_rows([(val(r, m["t_item"]), "1")])[0] else keep).append(r)
        if extra:
            first = next(k for k in groups if k != "")
            groups[first] = groups[first] + extra
            if keep:
                groups[""] = keep
            else:
                del groups[""]
    return {shown[k]: v for k, v in groups.items()} or {"": []}


# 着払い伝票(レンタル・サポートの返送用など)。書き方がまちまちなので、広めに拾う
CHAKU_RE = re.compile(r"着\s*払(?:い|\s*伝票)?|(?:返送|返却|返品)用[^。\n]{0,8}伝票|(?:返送|返却|返品)[^。\n]{0,4}伝票")
CHAKU_NEG_RE = re.compile(r"不要|なし|無し|不可|しない|ではない|ません|ないで|NG|ＮＧ", re.I)


def record_texts(rec):
    """レコードの文字項目(サブテーブルの中も)を全部、文字の一覧にする。"""
    out = []

    def add(f):
        if isinstance(f, dict) and f.get("type") in ("SINGLE_LINE_TEXT", "MULTI_LINE_TEXT", "RICH_TEXT") and f.get("value"):
            t = str(f["value"])
            out.append(re.sub(r"<[^>]+>", "\n", t) if f.get("type") == "RICH_TEXT" else t)
    for f in (rec or {}).values():
        if isinstance(f, dict) and f.get("type") == "SUBTABLE":
            for row in f.get("value") or []:
                for c in (row.get("value") or {}).values():
                    add(c)
        else:
            add(f)
    return out


def chakubarai_hits(*recs):
    """着払い伝票の記載(「着払い伝票あり」など)が書かれた行を返す。「不要」などの打ち消しがあるものは除く。"""
    hits = []
    for rec in recs:
        for t in record_texts(rec):
            for ln in re.split(r"[\n\r]+", t):
                m = CHAKU_RE.search(ln)
                if m and not CHAKU_NEG_RE.search(ln[m.start():m.end() + 14]):
                    hits.append(ln.strip()[:60])
    return list(dict.fromkeys(hits))


def add_chakubarai(blocks, notes, *recs):
    """着払い伝票の記載があれば、付属品に「着払い伝票」を足す。何を見て足したかは確認メモに残す。
    「【要確認】」等の未確定な記載は自動で足さず、確認メモで警告する。"""
    hits = chakubarai_hits(*recs)
    if not hits:
        return blocks
    uncertain = [h for h in hits if re.search(r"要確認|確認中|未定|要相談|検討中", h)]
    confirmed = [h for h in hits if h not in uncertain]
    if uncertain:
        notes.append("着払い伝票の記載が未確定のため、自動では追加していません(確認してください: "
                     + " / ".join(f"「{h}」" for h in uncertain[:3]) + ")")
    if not confirmed:
        return blocks
    for b in blocks:
        accs = [x.strip() for x in _split_outside_paren(b.get("accessories") or "") if x.strip()]
        if not any("着払" in x for x in accs):
            accs.append("着払い伝票")
        b["accessories"] = "、".join(_dedupe_acc(accs))
    notes.append("着払い伝票を付属品に追加しました(見つけた記載: " + " / ".join(f"「{h}」" for h in confirmed[:3]) + ")")
    return blocks


def merge_by_place(blocks):
    """同じ納品先(番地まで同じ)のブロックは1つにまとめる: 内訳・付属品を足す。宛名が違うものだけは別にする。"""
    out = []
    for b in blocks:
        k = _place_key(b.get("address"))
        tgt = next((o for o in out if k and _place_key(o.get("address")) == k and o.get("date") == b.get("date")
                    and (not o.get("recipient") or not b.get("recipient") or _norm(o["recipient"]) == _norm(b["recipient"]))), None)
        if not tgt:
            out.append(dict(b))
            continue
        lines = [x for x in (tgt.get("items") or "").split("\n") if x]
        for x in (b.get("items") or "").split("\n"):
            if x and x not in lines:
                lines.append(x)
        tgt["items"] = "\n".join(lines)
        accs = [x.strip() for x in _split_outside_paren(tgt.get("accessories") or "") if x.strip()]
        accs += [x.strip() for x in _split_outside_paren(b.get("accessories") or "") if x.strip()]
        tgt["accessories"] = "、".join(_dedupe_acc(accs))
        tgt["recipient"] = tgt.get("recipient") or b.get("recipient")
        tgt["zip"] = tgt.get("zip") or b.get("zip")
        tgt["filled"] = list(dict.fromkeys((tgt.get("filled") or []) + (b.get("filled") or [])))
    return out


def dedupe_blocks(blocks):
    """顧客名・納品日・内訳・住所がまったく同じブロックは1つにする(同じ出荷を2回書かない)。"""
    seen, out = set(), []
    for b in blocks:
        sig = tuple(_norm(b[k]) for k in ("customer", "date", "items", "address"))
        if sig not in seen:
            seen.add(sig)
            out.append(b)
    return out


def _not_other(files):
    """請求書・指示書・見積書は候補から外す。"""
    return [f for f in files if not re.search(r"請求書|指示書|見積", f["name"]) or "納品書" in f["name"]]


def pdf_attachments(*recs_and_codes):
    """納品書PDF: 最初に見つかった項目のファイル。一番新しい(最後の)ものを最初からチェック。"""
    for rec, code in recs_and_codes:
        fs = _not_other(files_of(rec, code))
        if fs:
            pdfs = [i for i, f in enumerate(fs) if re.search(r"\.pdf$", f["name"], re.I)]
            for i, f in enumerate(fs):
                f["checked"] = bool(pdfs) and i == pdfs[-1]
            return fs
    return []


OTHER_FILES = {"invoice_pdf": "請求書", "instructions_pdf": "指示書", "御見積書PDF": "見積書"}


def other_files(*recs):
    """納品書が見つからないときの参考: 同じレコードにある他の添付(チェックなし)。"""
    out, seen = [], set()
    for rec in recs:
        for code, tag in OTHER_FILES.items():
            for f in files_of(rec, code):
                if f["fileKey"] not in seen:
                    seen.add(f["fileKey"])
                    out.append({**f, "checked": False, "tag": tag})
    return out



# ====================================================================
# 納品書PDFをこのアプリで作る(kintoneの「納品書PDF出力」と同じ見た目)
#   元データ: 案件管理の「influence_product_detail_table」(品名・数量・単価)
#   単価・保証期間の項目コードが違うときは config.json の "nouhin" に price_code / warranty_code を書く
# ====================================================================
NCFG = CFG.get("nouhin") or {}


def _pick_code(row_fields, wanted, patterns):
    if wanted and wanted in row_fields:
        return wanted
    for p in patterns:
        for code in row_fields:
            if p in code.lower():
                return code
    return ""


APP_NOUHIN = int(APPS.get("納品書発行") or (NCFG.get("app") if isinstance(NCFG, dict) else 0) or 16)
_N16 = {}


def _n16_map():
    """納品書発行アプリ(16)の 項目名 → 項目コード(項目名で探すので、コードを知らなくても動く)。"""
    if _N16:
        return _N16
    with kintone_open("/app/form/fields.json", {"app": APP_NOUHIN}) as res:
        props = json.load(res).get("properties", {})
    for code, pr in props.items():
        _N16[pr.get("label", "")] = code
        if pr.get("type") == "SUBTABLE":
            for c2, p2 in (pr.get("fields") or {}).items():
                _N16["表:" + p2.get("label", "")] = c2
            _N16["__table__"] = code
    return _N16


def nouhin_from_app16(invoice, subject="", note=""):
    """kintoneの「納品書発行」(アプリ16)に保存済みのレコードから、納品書データを作る(kintoneのPDFと同じ値)。"""
    if not invoice:
        return None, None
    m = _n16_map()
    inv_code = NCFG.get("invoice_code") or m.get("請求書番号") or "invoice_no"
    try:
        recs = _get_records(f'{inv_code} = "{_q(invoice)}" order by $id desc limit 1', APP_NOUHIN)
    except Exception:  # noqa: BLE001  項目コードが違うときは既知コードで再試行
        if inv_code == "invoice_no":
            raise
        recs = _get_records(f'invoice_no = "{_q(invoice)}" order by $id desc limit 1', APP_NOUHIN)
    if not recs:
        return None, None
    r = recs[0]
    # 項目名(ラベル)で引けなければ、既知の項目コードで直接読む(2026-12-25追加)。
    # アプリ16の実コード: subject/invoice_no/format/warranty_period/sales_tax/issue_date/
    # total_amount/subtotal/customer_name/items(item_name/quantity/unit_price/row_amount)/remarks
    g = lambda label, code="": val(r, m.get(label, label)) or (val(r, code) if code else "")
    rows = []
    table = m.get("__table__") or ("items" if "items" in r else "テーブル")
    for sr in sub_rows(r, table):
        name = val(sr, m.get("表:品名", "")) or val(sr, "item_name")
        if name:
            rows.append({"name": name,
                         "qty": val(sr, m.get("表:数量", "")) or val(sr, "quantity") or "0",
                         "price": val(sr, m.get("表:単価", "")) or val(sr, "unit_price") or "0",
                         "amount": val(sr, m.get("表:金額", "")) or val(sr, "row_amount")})
    if not rows:
        return None, None
    num = lambda s: int(float(s)) if s not in ("", None) else None
    d = {"invoice_no": g("請求書番号", "invoice_no") or invoice,
         "issue_date": g("発行日", "issue_date").replace("-", "/")[:10],
         "customer": g("会社名", "customer_name"),
         "honorific": g("形式", "format") or "御中",
         "subject": subject or g("件名", "subject") or "パソコン", "rows": rows,
         "note": note or g("備考", "remarks"),
         "warranty": g("保証期間_文字", "warranty_period") or g("保証期間", "warranty_period") or "1年",
         "totals": (num(g("小計", "subtotal")), num(g("消費税", "sales_tax")), num(g("合計金額", "total_amount")))}
    return d, val(r, "$id")


def nouhin_source(case, ship_rec=None, subject="", note=""):
    """納品書のデータ元。まずアプリ16の保存済みレコード、なければ案件管理から。(データ, 元の説明, 警告)"""
    inv = (val(case, CASE["invoice"]) if case else "") or (val(ship_rec, SHIP["invoice"]) if ship_rec else "")
    err = ""
    try:
        d, rid = nouhin_from_app16(inv, subject, note)
        if d:
            return d, f"kintone「納品書発行」#{rid}", ""
    except Exception as e:  # noqa: BLE001
        err = f"納品書発行アプリを読めませんでした({e})。"
    d, warn = nouhin_data(case, ship_rec, subject, note)
    return d, ("案件管理から簡易作成" if d else ""), (err + " " + (warn or "")).strip()


def nouhin_data(case, ship_rec=None, subject="", note="", issue=""):
    """案件管理のレコードから、納品書に載せるデータを作る。作れなければ None と理由を返す。"""
    import datetime
    if not case:
        return None, "案件管理の対応レコードが見つからないため、納品書を作れません。"
    prow = sub_rows(case, CASE["prod"])
    rows, price_missing = [], False
    for r in prow:
        name = val(r, CASE["p_item"])
        if not name:
            continue
        pcode = _pick_code(r.keys(), NCFG.get("price_code"), ("price", "単価", "unit"))
        price = val(r, pcode) if pcode else ""
        if not price:
            price_missing = True
        rows.append({"name": name, "qty": val(r, CASE["p_qty"]) or "0", "price": price or "0"})
    if not rows:
        return None, "案件管理に商品(influence_product_detail_table)がないため、納品書を作れません。"
    wcode = _pick_code(case.keys(), NCFG.get("warranty_code"), ("保証期間", "warranty"))
    warranty = val(case, wcode) if wcode else ""
    inv = val(case, CASE["invoice"]) or (val(ship_rec, SHIP["invoice"]) if ship_rec else "")
    d = {"invoice_no": inv, "issue_date": issue or datetime.date.today().strftime("%Y/%m/%d"),
         "customer": val(case, CASE["customer"]) or (val(ship_rec, SHIP["customer"]) if ship_rec else ""),
         "subject": subject or NCFG.get("subject") or "パソコン", "rows": rows, "note": note,
         "warranty": warranty or NCFG.get("warranty") or "1年"}
    warn = "単価が読めない商品があります(金額が0円になります)。config.json の nouhin に price_code(単価の項目コード)を書いてください。" if price_missing else ""
    return d, warn


def nouhin_pdf(key, subject="", note="", issue=""):
    """key=ship:ID → (PDFバイト列, ファイル名, 警告)"""
    kind, _, rid = key.partition(":")
    if kind != "ship" or not rid.isdigit():
        raise ValueError("納品書を作れるのは出荷管理の案件だけです")
    recs = _get_records(f"$id = {int(rid)} limit 1", APP_SHIP)
    if not recs:
        raise ValueError("レコードが見つかりません")
    case = find_case(recs[0])
    d, origin, warn = nouhin_source(case, recs[0], subject, note)
    if not d:
        raise ValueError(warn)
    pdf = nouhin.render_pdf(nouhin.build_html(d, NCFG.get("company")), NCFG.get("chrome_path") or CFG.get("chrome_path"))
    total = nouhin.calc(d["rows"], totals=d.get("totals"))[3]
    return pdf, nouhin.pdf_filename(d), warn, total


# ====================================================================
# 担当営業(項目名に「営業」を含む項目を、案件管理→出荷管理→サポート管理の順に探す)
#   違う項目を使いたいときは config.json に "sales": {"案件管理": "項目コード"} のように書く
# ====================================================================
_SALES_CODE = {}


def sales_code(app_id, app_name):
    key = app_id
    if key in _SALES_CODE:
        return _SALES_CODE[key]
    code = ((CFG.get("sales") or {}).get(app_name)) or ""
    if not code:
        try:
            with kintone_open("/app/form/fields.json", {"app": app_id}) as res:
                props = json.load(res).get("properties", {})
            cands = [(c, pr.get("label", "")) for c, pr in props.items()
                     if "営業" in pr.get("label", "") and pr.get("type") not in ("SUBTABLE", "GROUP", "LABEL", "SPACER", "HR")]
            for want in ("担当営業", "営業担当", "担当者"):
                hit = [c for c, lb in cands if want in lb]
                if hit:
                    code = hit[0]
                    break
            else:
                code = cands[0][0] if cands else ""
        except Exception:  # noqa: BLE001
            code = ""
    _SALES_CODE[key] = code
    return code


def sales_of(*pairs):
    """pairs=(レコード, アプリID, アプリ名)... 最初に値が見つかった担当営業の名前。"""
    for rec, app_id, name in pairs:
        if not rec:
            continue
        c = sales_code(app_id, name)
        if c and val(rec, c):
            return val(rec, c)
    return ""


def ship_detail(rec):
    notes, case = [], None
    try:
        case = find_case(rec)
    except Exception as e:  # noqa: BLE001
        notes.append(f"案件管理を読めませんでした: {e}")
    cust = val(rec, SHIP["customer"]) or val(case, CASE["customer"])
    date = val(rec, SHIP["date"]) or val(case, CASE["date"])
    blocks = []
    groups = _group_by_address(sub_rows(rec, SHIP["table"]), SHIP)
    for addr, rows in groups.items():
        filled = []
        items, acc = items_from_rows([(val(r, SHIP["t_item"]), fmt_qty(val(r, SHIP["t_qty"]))) for r in rows])
        if not items and case:  # 出荷管理に商品がなければ 案件管理から
            crows = [r for r in sub_rows(case, CASE["table"]) if not addr or val(r, CASE["t_addr"]) in ("", addr)]
            items, acc = items_from_rows([(val(r, CASE["t_item"]), fmt_qty(val(r, CASE["t_qty"]))) for r in crows])
            if not items:
                prows = sub_rows(case, CASE["prod"])
                items, acc = items_from_rows([(val(r, CASE["p_item"]), fmt_qty(val(r, CASE["p_qty"]))) for r in prows])
            if items:
                filled.append("納品内訳")
        zipc = next((val(r, SHIP["t_zip"]) for r in rows if val(r, SHIP["t_zip"])), "")
        if not addr and case:
            addr = next((val(r, CASE["t_addr"]) for r in sub_rows(case, CASE["table"]) if val(r, CASE["t_addr"])), "") \
                or val(case, CASE["address"])
            if addr:
                filled.append("住所")
                zipc = zipc or next((val(r, CASE["t_zip"]) for r in sub_rows(case, CASE["table"]) if val(r, CASE["t_addr"]) == addr and val(r, CASE["t_zip"])), "") or val(case, CASE["zip"])
        if not acc and case and vals(case, CASE["acc"]):
            acc = vals(case, CASE["acc"])
            filled.append("付属品")
        blocks.append({"customer": cust, "date": date[:10], "items": items, "accessories": acc_text(acc, items),
                       "address": addr, "recipient": next((val(r, SHIP["t_to"]) for r in rows if val(r, SHIP["t_to"])), ""), "filled": filled,
                       "zip": zipc or (val(case, CASE["zip"]) if case and len(groups) == 1 else ""), "tel": "", "dept": "", "contact": ""})  # 伝票は出荷管理の情報だけ。案件管理の電話・部署・担当者は使わない
    if not case:
        notes.append("案件管理の対応レコードが見つからなかったため、出荷管理の情報だけで作りました。")
    notes += accessory_notes([val(r, SHIP["t_item"]) for r in sub_rows(rec, SHIP["table"])])
    for b in blocks:  # 台数が入っていない内訳は、お知らせする(台数は勝手に決めない)
        miss = [ln for ln in (b.get("items") or "").split("\n") if ln and not re.search(r"\d\s*台|[×x]\s*\d", ln)]
        if miss:
            notes.append("台数が入っていない内訳があります(出荷管理の「数量」が空): " + " / ".join(miss[:3]))
        if not (b.get("address") or "").strip():
            notes.append("納品先の住所が、出荷管理にも案件管理にも入っていません。")
    others = []
    inv = val(rec, SHIP["invoice"])

    def load_others():
        if not inv:
            return []
        try:  # 同じ請求書番号の他のレコード(古い版に納品書だけ付いていることがある)
            return [o for o in _get_records(f'{SHIP["invoice"]} = "{_q(inv)}" order by $id desc limit 20', APP_SHIP)
                    if val(o, "$id") != val(rec, "$id") and not val(o, SHIP["deleted"])]
        except Exception:  # noqa: BLE001
            return []
    # 同じ請求書番号の他の出荷レコード と 納品書発行(アプリ16)の読み込みを、同時に進める
    others, n_src = _pmap(lambda f: f(), [load_others, lambda: nouhin_source(case, rec)])
    atts = pdf_attachments((rec, SHIP["pdf"]), (case, CASE["pdf"]), *[(o, SHIP["pdf"]) for o in others])
    if not atts:
        d, origin, warn = n_src
        extra = []  # 請求書・指示書などは候補に出さない
        if d:
            total = nouhin.calc(d["rows"], totals=d.get("totals"))[3]
            from_k = origin.startswith("kintone")
            gen = {"name": nouhin.pdf_filename(d), "fileKey": "", "size": 0, "checked": from_k, "generated": True,
                   "key": "ship:" + val(rec, "$id"), "subject": d["subject"], "note": d.get("note", ""), "total": total,
                   "tag": origin + (":kintoneと同じ値" if from_k else "・kintoneの納品書とは違う場合あり")}
            atts = [gen] + extra
            notes.append(f"納品書PDFは、{origin}のデータから、このアプリが作ります(合計 ¥{total:,})。" if from_k else
                         "kintoneの「納品書発行」に、この請求書番号のレコードがまだありません。kintoneで「納品書発行 → 取得 → 保存」をすると、次からその内容で作ります。"
                         f"(いまは案件管理から簡易作成・合計 ¥{total:,}・未チェック)")
            if warn:
                notes.append(warn)
        else:
            atts = extra
            notes.append(warn + "(探した場所: 出荷管理#" + val(rec, "$id") + (f"・案件管理#{val(case, '$id')}" if case else "") + ")。")
    else:
        # 添付PDFがある場合も、APIデータからの自前生成を未チェックの候補として足す(2026-12-25追加)。
        # 既存の添付・チェック状態は変えない。「APIデータから作成して添付」ボタンで選べる。
        d, origin, warn = n_src
        if d and origin.startswith("kintone"):
            total = nouhin.calc(d["rows"], totals=d.get("totals"))[3]
            atts = atts + [{"name": nouhin.pdf_filename(d), "fileKey": "", "size": 0, "checked": False,
                            "generated": True, "key": "ship:" + val(rec, "$id"),
                            "subject": d["subject"], "note": d.get("note", ""), "total": total,
                            "tag": origin + ":kintoneと同じ値(APIデータから自前生成)"}]
    return {"kind": "出荷", "rec": val(rec, "$id"), "invoice": val(rec, SHIP["invoice"]), "customer": cust, "blocks": add_chakubarai(merge_by_place(dedupe_blocks(blocks)), notes, rec, case), "attachments": atts, "notes": notes,
            "sales": sales_of((rec, APP_SHIP, "出荷管理"), (case, APP_CASE, "案件管理"))}


def supp_detail(rec):
    cust = val(rec, SUPP["customer"])
    blocks = []
    for addr, rows in _group_by_address(sub_rows(rec, SUPP["table"]), SUPP).items():
        items, acc = items_from_rows([(val(r, SUPP["t_item"]), fmt_qty(val(r, SUPP["t_qty"]))) for r in rows])
        blocks.append({"customer": cust, "date": val(rec, SUPP["date"])[:10], "items": items,
                       "accessories": acc_text(acc, items), "address": addr,
                       "recipient": next((val(r, SUPP["t_to"]) for r in rows if val(r, SUPP["t_to"])), ""), "filled": [],
                       "zip": next((val(r, SUPP["t_zip"]) for r in rows if val(r, SUPP["t_zip"])), ""), "tel": "", "dept": "", "contact": ""})
    atts = _not_other(files_of(rec))
    for f in atts:
        f["checked"] = False
    s_notes = ["サポート管理の添付ファイルは、必要なものだけチェックしてください。"]
    s_notes += accessory_notes([val(r, SUPP["t_item"]) for r in sub_rows(rec, SUPP["table"])])
    return {"kind": "サポート", "rec": val(rec, "$id"), "invoice": val(rec, SUPP["invoice"]) or val(rec, SUPP["id"]), "customer": cust,
            "blocks": add_chakubarai(merge_by_place(dedupe_blocks(blocks)), s_notes, rec), "attachments": atts, "notes": s_notes,
            "sales": sales_of((rec, APP_SUPPORT, "サポート管理"))}


_DCACHE = {}


def shipment_detail(key):
    import time
    hit = _DCACHE.get(key)
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    res = _shipment_detail(key)
    _DCACHE[key] = (time.time(), res)
    return res


def _shipment_detail(key):
    kind, _, rid = key.partition(":")
    if not rid.isdigit() or kind not in ("ship", "supp"):
        raise ValueError("選択が不正です")
    app = APP_SHIP if kind == "ship" else APP_SUPPORT
    recs = _get_records(f"$id = {int(rid)} limit 1", app)
    if not recs:
        raise ValueError("レコードが見つかりません")
    return ship_detail(recs[0]) if kind == "ship" else supp_detail(recs[0])


# ====================================================================
# チャットワーク
# ====================================================================
def _cw_base():
    return CFG["chatwork"].get("base_url", "https://api.chatwork.com/v2")


def _cw_token():
    t = str((CFG.get("chatwork") or {}).get("api_token", "")).strip()
    if not t or not t.isascii() or len(t) < 20 or " " in t:
        raise ValueError("チャットワークのAPIトークンが、config.json にまだ入っていません"
                         "(「chatwork」の「api_token」に、チャットワークのAPIトークンの英数字だけを入れて、保存してから、start.bat を起動し直してください)")
    return t


def _cw_call(path, data, content_type):
    req = urllib.request.Request(
        f"{_cw_base()}{path}", data=data, method="POST",
        headers={"X-ChatWorkToken": _cw_token(), "Content-Type": content_type},
    )
    with urllib.request.urlopen(req, timeout=60) as res:
        return json.load(res)


def _cw_get(path):
    req = urllib.request.Request(f"{_cw_base()}{path}", headers={"X-ChatWorkToken": _cw_token()})
    with urllib.request.urlopen(req, timeout=30) as res:
        raw = res.read()
    return json.loads(raw) if raw else []


def cw_rooms():
    """トークンで入れているチャットワークのルーム一覧(選ぶだけで、ルームIDを調べなくていいように)。"""
    out = [{"room_id": str(r["room_id"]), "name": r.get("name", "")} for r in _cw_get("/rooms")]
    out.sort(key=lambda r: (r["name"]))
    return out


def cw_settings_get():
    c = CFG.get("chatwork") or {}
    return {"rooms": c.get("rooms") or {}, "default": str(c.get("room_id", "")), "token_ok": bool(_token_ok())}


def _token_ok():
    try:
        _cw_token()
        return True
    except ValueError:
        return False


def cw_settings_save(rooms, default, token=""):
    """営業ごとの送信先を config.json に保存する(トークンなど、ほかの設定には触れない)。"""
    clean = {}
    for k, v in (rooms or {}).items():
        k, v = str(k).strip(), str(v).strip()
        if not k and not v:
            continue
        if not k or not v.isdigit():
            raise ValueError(f"「{k or '(名前なし)'}」のルームIDは数字で入れてください。")
        clean[k] = v
    default = str(default or "").strip()
    if default and not default.isdigit():
        raise ValueError("既定のルームIDは数字で入れてください。")
    token = str(token or "").strip()
    if token and (not token.isascii() or len(token) < 20 or " " in token):
        raise ValueError("チャットワークのAPIトークンは、英数字だけの、長い文字列です。もう一度コピーしてください。")
    path = os.path.join(HERE, "config.json")
    with open(path, encoding="utf-8") as f:
        cur = json.load(f)
    cw = cur.setdefault("chatwork", {})
    if token:
        cw["api_token"] = token
    cw["rooms"] = clean
    if default:
        cw["room_id"] = default
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    CFG.setdefault("chatwork", {})["rooms"] = clean
    if token:
        CFG["chatwork"]["api_token"] = token
    if default:
        CFG["chatwork"]["room_id"] = default
    return cw_settings_get()


def multipart(fields, file_field, filename, content, ctype):
    boundary = "----shukka" + uuid.uuid4().hex
    parts = []
    for k, val in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{val}\r\n'.encode("utf-8"))
    safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n")
    parts.append(head.encode("utf-8") + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def downloads_dir():
    d = CFG.get("downloads_dir") or os.path.join(os.path.expanduser("~"), "Downloads")
    return os.path.abspath(d)


def recent_downloads(days=3, since=None):
    """ダウンロードフォルダの最近のPDF。since(時刻)を指定すると、それ以降に出来たPDFを名前に関係なく全部返す。"""
    import time
    d, out = downloads_dir(), []
    if os.path.isdir(d):
        for n in os.listdir(d):
            fp = os.path.join(d, n)
            if not (n.lower().endswith(".pdf") and os.path.isfile(fp)):
                continue
            mt = os.path.getmtime(fp)
            if since is not None:
                ok = mt >= since
            else:
                ok = "納品書" in n and time.time() - mt < days * 86400
            if ok:
                out.append((mt, n))
    out.sort(reverse=True)
    return [{"name": n, "time": time.strftime("%m/%d %H:%M", time.localtime(t)), "ts": t} for t, n in out[:30]]


def latest_ec_csv(since):
    """ダウンロードフォルダに、since(時刻)以降に出来た、ECの注文CSV(orders_all_…csv)があれば、いちばん新しいものを返す。"""
    d, best = downloads_dir(), None
    if os.path.isdir(d):
        for n in os.listdir(d):
            fp = os.path.join(d, n)
            if not (n.lower().endswith(".csv") and n.lower().startswith("orders") and os.path.isfile(fp)):
                continue
            mt = os.path.getmtime(fp)
            if mt >= since and (best is None or mt > best[0]):
                best = (mt, fp, n)
    return best


def nouhin_kintone_url(invoice):
    """納品書発行アプリ(16)の、この請求書番号のレコードを開くURL(拡張機能が、ここで「納品書の作成」ボタンを押す)。"""
    m = _n16_map()
    inv_code = NCFG.get("invoice_code") or m.get("請求書番号") or "請求書番号"
    recs = _get_records(f'{inv_code} = "{_q(invoice)}" order by $id desc limit 1', APP_NOUHIN)
    btn = (NCFG.get("button_text") if isinstance(NCFG, dict) else "") or ""
    tail = ("&btn=" + urllib.parse.quote(btn)) if btn else ""
    if not recs:
        # 納品書発行アプリにまだレコードがない → 案件管理の「納品書発行」ボタンと同じ画面(入力済み)を開き、
        # 拡張機能が「保存」→「納品書PDF出力」を押す。案件管理にレコードがなければ作らない。
        cases = _get_records(f'invoice_no = "{_q(invoice)}" order by $id desc limit 1', APP_CASE, ["$id"])
        if not cases:
            return {"url": "", "record": "", "create": False,
                    "error": f"案件管理に請求書番号「{invoice}」のレコードがないため、納品書を作れません。"}
        cid = val(cases[0], "$id")
        action = NCFG.get("action_id") or 5520352   # 案件管理の「納品書発行」ボタン(プロセス管理のアクション)
        return {"url": f"https://{KINTONE['domain']}/k/{APP_NOUHIN}/edit?action={action}&app={APP_CASE}&record={cid}#shukka=create2{tail}",
                "record": "", "create": True}
    rid = val(recs[0], "$id")
    return {"url": f"https://{KINTONE['domain']}/k/{APP_NOUHIN}/show#record={rid}&shukka=1{tail}", "record": rid, "create": False}


def read_download(name):
    if os.path.basename(name) != name or not name.lower().endswith(".pdf"):
        raise ValueError("ファイル名が不正です")
    fp = os.path.join(downloads_dir(), name)
    if not os.path.isfile(fp):
        raise ValueError("ダウンロードフォルダにそのPDFがありません")
    with open(fp, "rb") as f:
        return f.read()


def _nk(t):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", t or ""))


def chatwork_route(rep):
    """担当営業の名前 → 送信先ルームID。config.json の chatwork.rooms({"山田": "123", ...})に名前が含まれるもの。なければ既定の room_id。"""
    rooms = CFG["chatwork"].get("rooms") or {}
    n = _nk(rep)
    for name, rid in rooms.items():
        if str(name).startswith(("例", "★")) or not str(rid).strip().isdigit():
            continue   # 見本のままの行は使わない
        k = _nk(name)
        if k and n and (k in n or n in k):
            return str(rid), name
    return str(CFG["chatwork"]["room_id"]), ""


def chatwork_post(message, files, rep=""):
    """文面だけ、または 文面+ファイル(納品書PDF)を送る。ファイルが複数のときは1つ目に文面を付ける。"""
    room, _ = chatwork_route(rep)
    if not re.fullmatch(r"\d+", room):
        raise ValueError(f"送信先のルームIDが数字ではありません({room})。config.json の chatwork を確認してください。")
    if not files:
        body = urllib.parse.urlencode({"body": message, "self_unread": 0}).encode()
        return [_cw_call(f"/rooms/{room}/messages", body, "application/x-www-form-urlencoded")]
    results = []
    for i, f in enumerate(files):
        if f.get("local"):
            data, ctype = read_download(f["local"]), "application/pdf"
        elif f.get("data_b64"):
            data, ctype = base64.b64decode(f["data_b64"]), "application/pdf"
            if not data.startswith(b"%PDF"):
                raise ValueError("PDFではないファイルです")
        elif f.get("generated"):
            data, fname, _w, _t = nouhin_pdf(f.get("key", ""), f.get("subject", ""), f.get("note", ""))
            ctype, f = "application/pdf", {**f, "name": fname}
        else:
            data, ctype = kintone_file(f["fileKey"])
        if len(data) > CHATWORK_MAX_BYTES:
            raise ValueError(f"「{f['name']}」は5MBを超えるため、チャットワークに送れません。")
        body, content_type = multipart({"message": message if i == 0 else ""}, "file", f["name"], data, ctype)
        results.append(_cw_call(f"/rooms/{room}/files", body, content_type))
    return results


# ====================================================================
# 佐川急便(スマートクラブ e飛伝Ⅲ)から送り状番号を読む
# ====================================================================
_sagawa = None


def _sagawa_client(sagawa):
    global _sagawa
    if _sagawa is None:
        cfg = CFG.get("sagawa") or {}
        _sagawa = sagawa.Sagawa(str(cfg.get("id", "")), str(cfg.get("password", "")), headless=bool(cfg.get("headless", False)),
                                list_url=cfg.get("list_url", sagawa.LIST_URL), profile=cfg.get("profile"),
                                login_url=cfg.get("login_url", sagawa.LOGIN_URL), chrome_path=cfg.get("chrome_path"),
                                port=int(cfg.get("debug_port", 9333)))
    return _sagawa


PUSHED = {"rows": None, "time": None, "peek": ""}  # Chrome拡張機能から受け取った、佐川の検索結果


def sagawa_lookup(items, csv_bytes=None, mode="auto"):
    """items=[{customer,address,invoice}] それぞれに合う送り状番号を、佐川の送り状印刷一覧から探す。"""
    import datetime
    import sagawa
    cfg = CFG.get("sagawa") or {}
    uid, pw = str(cfg.get("id", "")), str(cfg.get("password", ""))
    if csv_bytes is not None:  # 佐川からダウンロードしたCSVを読む(自動ログインは使わない)
        rows = sagawa.rows_from_csv(csv_bytes)
        return _match_all(sagawa, items, rows)
    if mode == "pushed":
        if not PUSHED["rows"]:
            raise sagawa.SagawaError("佐川の画面からのデータがまだありません。佐川の送り状印刷一覧で検索して、右下の「出荷連絡ジェネレーターに送る」を押してください。")
        return _match_all(sagawa, items, PUSHED["rows"], True)
    if mode == "tab":
        return _match_all(sagawa, items, _sagawa_client(sagawa).read_tab())
    if not uid or not pw or uid.startswith("★") or pw.startswith("★"):
        raise sagawa.SagawaError("config.json の sagawa に、佐川のIDとパスワードを入れてください。")
    client = _sagawa_client(sagawa)
    today = datetime.date.today()
    rows = client.search(today - datetime.timedelta(days=int(cfg.get("days_back", 14))), today)
    return _match_all(sagawa, items, rows)


def _match_all(sagawa, items, rows, mode_is_pushed=False):
    results = []
    for it in items:
        m = sagawa.match_rows(it, rows)
        nums = []
        for r in m:
            if r["no"] and r["no"] not in nums:
                nums.append(r["no"])
        dbg = ""
        unissued = bool(m) and not nums  # 佐川の行は見つかったが、送り状番号の欄が空(まだ発行・印刷していない)
        if unissued:
            dbg = f"佐川の一覧に一致する行が{len(m)}件ありましたが、「お問い合せ送り状No.」がまだ空です。佐川の画面で送り状を発行(印刷)すると番号が付きます。発行してから、もう一度検索して「出荷連絡ジェネレーターに送る」を押してください。"
        elif not nums:  # 一致しなかったとき: 探した条件と、受け取った内容を見せる(原因の確認用)
            dbg = (f"[受け取った表 {PUSHED.get('peek', '')[:400]}] " if mode_is_pushed else "") + (f"探した条件: 名称「{sagawa.core_name(it.get('recipient') or it.get('customer'))}」・町名「{sagawa.town_key(it.get('address'))}」・請求書番号「{it.get('invoice')}」"
                   + " / 佐川から受け取った行: " + " | ".join(f"{r['name']} / {r['address']} / 管理番号:{r['mgmt']}" for r in rows[:6]))
        results.append({"debug": dbg, "numbers": nums, "unissued": unissued, "matched": [f'{r["date"]} {r["name"]} {r["address"]}'.strip() for r in m]})
    return {"count": len(rows), "results": results}


# ====================================================================
# 画面(ローカルWebサーバー)
# ====================================================================
KEY_RE = re.compile(r"[\w\-]+")



# ====================================================================
# セットアップツール用API: 案件検索 / 機種一覧(+解析済みスペック) / スペック解析
# ====================================================================
def spec_of(text):
    """品名テキスト → スペック(spec_parser.parse_spec) + 筐体名(model)・メーカー(maker)。"""
    import spec_parser
    spec = spec_parser.parse_spec(text)
    try:
        title, _acc = parse_row(text)
    except Exception:  # noqa: BLE001
        title = ""
    mk = find_maker(title) if title else None
    spec["model"] = title or None
    spec["maker"] = (mk[0] if mk else _display_maker(title)) or None
    return spec


def api_cases(keyword=""):
    """案件管理を会社名で部分一致検索(空なら新しい順)。"""
    keyword = (keyword or "").strip()
    fields = ["$id", CASE["invoice"], CASE["customer"], CASE["date"]]
    recs = []
    if keyword:
        try:
            recs = _get_records(f'{CASE["customer"]} like "{_q(keyword)}" order by $id desc limit 50', APP_CASE, fields)
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
        if not recs:   # 全角半角・㈱・伸ばし棒などの違いを無視して、新しい500件から探す
            recs = [r for r in _get_records("order by $id desc limit 500", APP_CASE, fields)
                    if kw_match(keyword, [val(r, CASE["customer"])])][:50]
    else:
        recs = _get_records("order by $id desc limit 50", APP_CASE, fields)
    return {"cases": [{"id": int(val(r, "$id") or 0), "name": val(r, CASE["customer"]), "invoice": val(r, CASE["invoice"]),
                       "date": val(r, CASE["date"])[:10]} for r in recs]}


def api_case_items(rec_id):
    if not re.fullmatch(r"\d{1,12}", str(rec_id or "").strip()):
        raise ValueError("id は数字で指定してください")
    recs = _get_records(f"$id = {int(rec_id)}", APP_CASE, ["$id", CASE["prod"]])
    if not recs:
        raise LookupError("その案件が見つかりません")
    items = []
    for i, r in enumerate(sub_rows(recs[0], CASE["prod"])):
        name = (r.get(CASE["p_item"]) or {}).get("value") or ""
        q = val(r, CASE["p_qty"])
        try:
            qty = int(float(q))
        except ValueError:
            qty = None
        items.append({"index": i, "item_name": name, "qty": qty, "spec": spec_of(name)})
    return {"items": items}


_HTML_CACHE = {}


def _html(name):
    """画面のHTMLは控えておく(ファイルが変わったら読み直す)。"""
    path = os.path.join(HERE, name)
    mtime = os.path.getmtime(path)
    hit = _HTML_CACHE.get(name)
    if hit and hit[0] == mtime:
        return hit[1]
    with open(path, encoding="utf-8") as f:
        html = f.read()
    _HTML_CACHE[name] = (mtime, html)
    return html


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        raw = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _host_ok(self):  # 他サイトからこのアプリを呼ばれないように(DNSリバインディング対策)
        return self.headers.get("Host", "") in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "forbidden", "text/plain")
        url = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(url.query)
        if url.path == "/":
            self._send(200, _html("index.html"), "text/html; charset=utf-8")
        elif url.path == "/api/shipments":
            try:
                self._json(200, shipment_list(qs.get("q", [""])[0], refresh=qs.get("refresh", [""])[0] == "1"))
            except urllib.error.HTTPError as e:
                self._json(502, {"error": f"kintone エラー {e.code}: {e.read().decode('utf-8', 'ignore')}"})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"error": f"kintone に接続できません: {e}"})
        elif url.path in ("/api/cases", "/api/case_items"):
            try:
                if url.path == "/api/cases":
                    self._json(200, api_cases(qs.get("keyword", [""])[0]))
                else:
                    self._json(200, api_case_items(qs.get("id", [""])[0]))
            except ValueError as e:
                self._json(400, {"error": str(e)})
            except LookupError as e:
                self._json(404, {"error": str(e)})
            except urllib.error.HTTPError as e:
                self._json(502, {"error": f"kintone エラー {e.code}: {e.read().decode('utf-8', 'ignore')}"})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"error": f"kintone に接続できません: {e}"})
        elif url.path == "/api/sagawa_status":
            self._json(200, {"count": len(PUSHED["rows"] or []), "time": PUSHED["time"]})
        elif url.path == "/api/shipment":
            try:
                self._json(200, shipment_detail(qs.get("key", [""])[0]))
            except ValueError as e:
                self._json(400, {"error": str(e)})
            except urllib.error.HTTPError as e:
                self._json(502, {"error": f"kintone エラー {e.code}: {e.read().decode('utf-8', 'ignore')}"})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"error": f"kintone に接続できません: {e}"})
        elif url.path == "/api/cw_settings":
            self._json(200, cw_settings_get())
        elif url.path == "/api/cw_rooms":
            try:
                self._json(200, {"rooms": cw_rooms()})
            except Exception as e:  # noqa: BLE001
                self._json(200, {"rooms": [], "error": str(e) if isinstance(e, ValueError) else "チャットワークのルーム一覧を読めませんでした(トークンを確認してください)。"})
        elif url.path == "/api/chatwork_route":
            room, name = chatwork_route(qs.get("rep", [""])[0])
            self._json(200, {"room": room, "matched": name, "default": str(CFG["chatwork"]["room_id"])})
        elif url.path == "/api/ec_state":
            import ec_slip
            st = ec_slip.load_state(os.path.join(HERE, "ec_state.json"))
            self._json(200, {"rows": st["rows"], "updated_at": st.get("updated_at", "")})
        elif url.path == "/api/ec_csv":
            q = urllib.parse.parse_qs(url.query)
            try:
                since = float((q.get("since") or ["0"])[0])
            except ValueError:
                since = 0.0
            best = latest_ec_csv(since)
            if not best:
                self._json(200, {"found": False})
            elif (q.get("peek") or [""])[0]:
                self._json(200, {"found": True, "name": best[2]})
            else:
                try:
                    time.sleep(0.3)   # 書き込み途中を避ける
                    with open(best[1], "rb") as f:
                        self._json(200, {"found": True, "name": best[2], "csv_b64": base64.b64encode(f.read()).decode()})
                except OSError:
                    self._json(200, {"found": False})
        elif url.path == "/api/downloads":
            import time as _t
            since = qs.get("since", [""])[0]
            self._json(200, {"files": recent_downloads(since=float(since)) if since else recent_downloads(), "dir": downloads_dir(), "now": _t.time()})
        elif url.path == "/api/nouhin_url":
            try:
                self._json(200, nouhin_kintone_url(qs.get("invoice", [""])[0].strip()))
            except ValueError as e:
                self._json(404, {"error": str(e)})
            except urllib.error.HTTPError as e:
                self._json(502, {"error": f"kintone エラー {e.code}: {e.read().decode('utf-8', 'ignore')}"})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"error": f"kintone に接続できません: {e}"})
        elif url.path == "/api/download_file":
            try:
                self._send(200, read_download(qs.get("name", [""])[0]), "application/pdf",
                           {"Content-Disposition": "inline; filename*=UTF-8''" + urllib.parse.quote(qs.get("name", [""])[0])})
            except ValueError as e:
                self._json(400, {"error": str(e)})
        elif url.path == "/api/nouhin":
            try:
                pdf, fname, _w, _t = nouhin_pdf(qs.get("key", [""])[0], qs.get("subject", [""])[0], qs.get("note", [""])[0])
                self._send(200, pdf, "application/pdf", {"Content-Disposition": "inline; filename*=UTF-8''" + urllib.parse.quote(fname)})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"error": f"納品書を作れませんでした: {e}"})
        elif url.path == "/fields":
            self._send(200, _html("fields.html"), "text/html; charset=utf-8")
        elif url.path == "/api/apps":
            self._json(200, {"apps": [{"name": n, "id": i} for n, i in APPS.items()]})
        elif url.path == "/api/fields":
            app_id = qs.get("app", [""])[0]
            if not app_id.isdigit() or int(app_id) not in {int(i) for i in APPS.values()}:
                return self._json(400, {"error": "設定(apps)にないアプリです"})
            try:
                self._json(200, discover_fields(int(app_id), qs.get("values", ["0"])[0] == "1"))
            except urllib.error.HTTPError as e:
                self._json(502, {"error": f"kintone エラー {e.code}: {e.read().decode('utf-8', 'ignore')}"})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"error": f"kintone に接続できません: {e}"})
        elif url.path == "/api/file":
            key = qs.get("key", [""])[0]
            name = qs.get("name", ["file"])[0]
            if not KEY_RE.fullmatch(key):
                return self._json(400, {"error": "fileKey が不正です"})
            try:
                data, ctype = kintone_file(key)
            except urllib.error.HTTPError as e:
                return self._json(502, {"error": f"kintone エラー {e.code}"})
            except Exception as e:  # noqa: BLE001
                return self._json(502, {"error": f"kintone に接続できません: {e}"})
            disp = "inline; filename*=UTF-8''" + urllib.parse.quote(name)
            self._send(200, data, ctype, {"Content-Disposition": disp})
        else:
            self._send(404, "not found", "text/plain")

    def do_POST(self):
        if self.path not in ("/api/chatwork", "/api/sagawa", "/api/sagawa_open", "/api/sagawa_rows", "/api/sagawa_csv", "/api/sagawa_resolve", "/api/cw_settings", "/api/ec_parse", "/api/ec_state", "/api/ec_update", "/api/parse_spec"):
            return self._send(404, "not found", "text/plain")
        if not self._host_ok() or self.headers.get("X-Requested-With") != "shukka":
            return self._send(403, "forbidden", "text/plain")
        if self.path == "/api/parse_spec":
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                return self._json(200, spec_of(str(payload.get("text") or "")))
            except ValueError:
                return self._json(400, {"error": "JSON で {\"text\": \"...\"} を送ってください"})
        if self.path in ("/api/ec_state", "/api/ec_update"):
            try:
                import ec_slip
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                sp = os.path.join(HERE, "ec_state.json")
                if self.path == "/api/ec_state":
                    ec_slip.save_rows(sp, payload.get("rows") or [])
                    return self._json(200, {"ok": True})
                st, added, changed = ec_slip.update_from_csv(sp, ec_slip.parse(base64.b64decode(payload.get("csv_b64") or "")))
                return self._json(200, {"rows": st["rows"], "updated_at": st["updated_at"], "added": added, "changed": changed})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            except Exception:  # noqa: BLE001
                return self._json(400, {"error": "保存・更新できませんでした"})
        if self.path == "/api/ec_parse":
            try:
                import ec_slip
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                return self._json(200, {"rows": ec_slip.parse(base64.b64decode(payload.get("csv_b64") or ""))})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            except Exception:  # noqa: BLE001
                return self._json(400, {"error": "CSVを読み取れませんでした"})
        if self.path == "/api/cw_settings":
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                return self._json(200, cw_settings_save(payload.get("rooms"), payload.get("default"), payload.get("token")))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            except Exception:  # noqa: BLE001
                return self._json(400, {"error": "保存できませんでした"})
        if self.path == "/api/sagawa_resolve":
            try:
                import sagawa_csv
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                air = (CFG.get("sagawa") or {}).get("air_prefectures") or sagawa_csv.DEFAULT_AIR
                return self._json(200, {"results": sagawa_csv.resolve_cases(payload.get("cases") or [], air)})
            except Exception:  # noqa: BLE001
                return self._json(400, {"error": "リクエストが不正です"})
        if self.path == "/api/sagawa_csv":
            return self._post_sagawa_csv()
        if self.path == "/api/sagawa":
            return self._post_sagawa()
        if self.path == "/api/sagawa_rows":
            try:
                import datetime
                import sagawa
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                rows = sagawa.parse_rows([[str(c) for c in r] for r in payload.get("rows") or []])
                if not rows:
                    raise sagawa.SagawaError("表の行を読み取れませんでした。(" + sagawa.table_shape([[str(c) for c in r] for r in payload.get("rows") or []]) + ") この文を作者に伝えてください。")
                raw = [[str(c) for c in r] for r in payload.get("rows") or []]
                head = next((r for r in raw if any("お客様管理番号" in c for c in r)), [])
                first = next((r for r in raw if r is not head and len(r) == len(head)), [])
                PUSHED["peek"] = "見出し: " + " | ".join(head) + "  /  1行目: " + " | ".join(first)
                PUSHED["rows"], PUSHED["time"] = rows, datetime.datetime.now().strftime("%H:%M")
                return self._json(200, {"ok": True, "count": len(rows)})
            except Exception as e:  # noqa: BLE001
                return self._json(400, {"error": str(e)})
        if self.path == "/api/sagawa_open":
            try:
                import sagawa
                return self._json(200, _sagawa_client(sagawa).open_window())
            except Exception as e:  # noqa: BLE001
                return self._json(502, {"error": str(e)})
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "リクエストが不正です"})
        message = payload.get("message", "")
        files = [({"generated": True, "key": str(f.get("key", "")), "name": str(f.get("name") or "納品書.pdf"),
                   "subject": str(f.get("subject", ""))[:100], "note": str(f.get("note", ""))[:500], "fileKey": "gen"}
                  if f.get("generated") else {"local": str(f["local"]), "name": str(f.get("name") or "file"), "fileKey": "local"} if f.get("local")
                  else {"data_b64": str(f["data_b64"]), "name": str(f.get("name") or "file.pdf"), "fileKey": "upload"} if f.get("data_b64")
                  else {"fileKey": f.get("fileKey", ""), "name": str(f.get("name") or "file")})
                 for f in payload.get("files") or []]
        if not message.strip():
            return self._json(400, {"error": "本文が空です"})
        if any(not KEY_RE.fullmatch(f["fileKey"]) for f in files if f["fileKey"] not in ("gen", "local", "upload")):
            return self._json(400, {"error": "fileKey が不正です"})
        try:
            self._json(200, {"ok": True, "result": chatwork_post(message, files, str(payload.get("rep", "")))})
        except ValueError as e:
            self._json(400, {"error": str(e)})
        except urllib.error.HTTPError as e:
            self._json(502, {"error": f"送信エラー {e.code}: {e.read().decode('utf-8', 'ignore')}"})
        except Exception as e:  # noqa: BLE001
            self._json(502, {"error": f"送信できません: {e}"})

    def _post_sagawa_csv(self):
        try:
            import sagawa_csv
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            air = (CFG.get("sagawa") or {}).get("air_prefectures") or sagawa_csv.DEFAULT_AIR
            rows, warns, summary = sagawa_csv.build_rows(payload.get("cases") or [], air, (CFG.get("sagawa") or {}).get("manage_no", False),
                                                      (CFG.get("sagawa") or {}).get("nisugata") or {})
            data, bad = sagawa_csv.to_csv_bytes(rows)
            if bad:
                warns.append("Shift_JISにない文字が「?」に変わります: " + "".join(bad))
            import datetime
            self._json(200, {"csv_b64": base64.b64encode(data).decode(), "rows": len(rows), "warnings": warns, "summary": summary,
                             "filename": "佐川取込_" + datetime.datetime.now().strftime("%Y%m%d_%H%M") + ".csv"})
        except (ValueError, TypeError):
            self._json(400, {"error": "リクエストが不正です"})
        except Exception as e:  # noqa: BLE001
            self._json(502, {"error": f"CSVを作れませんでした: {e}"})

    def _post_sagawa(self):
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            items = [{k: str(i.get(k) or "") for k in ("customer", "recipient", "address", "invoice")} for i in payload.get("items") or []]
            csv_bytes = base64.b64decode(payload["csv_b64"]) if payload.get("csv_b64") else None
            self._json(200, sagawa_lookup(items, csv_bytes, payload.get("mode", "auto")))
        except ValueError:
            self._json(400, {"error": "リクエストが不正です"})
        except Exception as e:  # noqa: BLE001  SagawaError を含む
            self._json(502, {"error": str(e)})

    def log_message(self, fmt, *args):  # ログに認証情報が出ないよう簡素化
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))


if __name__ == "__main__":
    if not ((KINTONE.get("username") and KINTONE.get("password")) or KINTONE.get("api_token")):
        sys.exit("config.json の kintone に、api_token か username/password を設定してください。")
    def _prewarm():  # 開いたときすぐ出るよう、起動直後に裏で一覧を先読みする
        try:
            shipment_list("")  # ブラウザが開くまでの間に取得を済ませる(画面側と重なれば共有)
        except Exception:  # noqa: BLE001
            pass
        # 項目名の下準備は、一覧の取得と競合しないよう後回しにして、並行で済ませる
        _FIRST_LIST_DONE.wait(timeout=30)
        def quiet(f):
            try:
                f()
            except Exception:  # noqa: BLE001
                pass
        _pmap(quiet, [_n16_map, lambda: sales_code(APP_CASE, "案件管理"),
                      lambda: sales_code(APP_SHIP, "出荷管理"), lambda: sales_code(APP_SUPPORT, "サポート管理")])
    threading.Thread(target=_prewarm, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)  # 自分のPCからのみアクセス可
    url = f"http://127.0.0.1:{PORT}/"
    print(f"起動しました: {url}  (終了は Ctrl+C / この黒い画面を閉じる)")
    if not os.environ.get("NO_BROWSER"):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
