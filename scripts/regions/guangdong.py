# -*- coding: utf-8 -*-
"""Collect publicly readable Guangdong tender/procurement announcements.
No login, captcha bypass, 403/429 bypass, or signatures.
"""
from __future__ import print_function


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

ROOT = r"D:\Works\16-中船航海\国内企业热门需求"
CACHE = os.path.join(ROOT, "cache", "guangdong")
DATA_OUT = os.path.join(ROOT, "data", "extra_guangdong.json")
SITE_ID = "cd64e06a-21a7-4620-aebc-0576bab7e07a"
START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
CTX = ssl.create_default_context()
LAST = {}
DELAY = 1.15
NODE_CACHE = {}

GDGPO_TYPES = {
    "001011": ("公开招标", "招标公告"),
    "001013": ("竞争性谈判", "采购公告"),
    "001014": ("询价", "采购公告"),
    "001016": ("竞争性磋商", "采购公告"),
}

EXCLUDE_RE = re.compile(
    r"征求意见|采购意向|中标|成交公告|成交结果|结果公告|结果公示|更正|变更公告|已变更|废标|流标|终止|暂停公告|询价报告|合同公告"
)
KEEP_Z_RE = re.compile(r"招标|采购|询比|询价|磋商|谈判|比选")
WORK_RE = re.compile(
    r"采购需求|招标范围|采购范围|服务内容|项目概况|建设内容|本次招标内容|采购内容|工作内容|招标内容"
)


def wait_host(url):
    host = urllib.parse.urlparse(url).hostname
    gap = DELAY - (time.time() - LAST.get(host, 0))
    if gap > 0:
        time.sleep(gap)
    LAST[host] = time.time()


def fetch(url, dest=None, headers=None, data=None, method=None):
    wait_host(url)
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=45) as r:
            body = r.read()
            if dest:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(body)
            return r.status, body
    except urllib.error.HTTPError as e:
        body = e.read() if hasattr(e, "read") else b""
        if dest and body:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(body)
        if e.code in (403, 429):
            raise RuntimeError("HTTP %s for %s" % (e.code, url))
        return e.code, body


def load_or_fetch(url, dest, headers=None, data=None, method=None):
    if os.path.exists(dest) and os.path.getsize(dest) > 20:
        return 200, open(dest, "rb").read()
    return fetch(url, dest, headers=headers, data=data, method=method)


def strip_html(text):
    if not text:
        return ""
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n", text)
    text = re.sub(r"(?i)</tr>", "\n", text)
    text = re.sub(r"(?i)</div>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clip(text, n):
    text = (text or "").strip()
    if len(text) <= n:
        return text
    return text[:n]


def ymd_from_any(value):
    s = str(value or "")
    if re.match(r"^\d{8}", s):
        return "%s-%s-%s" % (s[0:4], s[4:6], s[6:8])
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return ""


def in_range(day):
    return bool(day) and START <= day <= END


def excluded_title(title):
    return bool(EXCLUDE_RE.search(title or ""))


def extract_budget(text, fallback=""):
    if fallback not in (None, ""):
        raw = str(fallback).replace(",", "")
        try:
            num = float(raw)
            if num >= 10000:
                return ("%.2f" % (num / 10000.0)).rstrip("0").rstrip(".") + "万元"
            return str(fallback)
        except Exception:
            return str(fallback)
    m = re.search(r"(预算金额|最高限价|采购预算|合同估算价|发包工程估价|项目预算金额|投资额)[：:\s]*[¥￥]?\s*([0-9.,]+)\s*(万元|元)?", text or "")
    if m:
        return (m.group(2) + (m.group(3) or "")).strip()
    return ""


def extract_place(text, fallback=""):
    if fallback:
        return fallback
    m = re.search(r"(建设地点|工程地址|项目地点|供货地点|服务地点)[：:\s]*([^\n。；;]{2,40})", text or "")
    if m:
        return m.group(2).strip()
    return ""


def extract_buyer(text, fallback=""):
    if fallback:
        return fallback
    m = re.search(r"(采购人|招标人|建设单位|业主单位)[：:\s]*([^\n。；;]{2,40})", text or "")
    if m:
        return m.group(2).strip()
    return ""


def make_summary(detail):
    text = re.sub(r"\s+", " ", detail or "")
    m = WORK_RE.search(text)
    if m:
        start = max(0, m.start())
        return text[start:start + 280]
    return text[:280]


def has_work(detail):
    text = detail or ""
    if len(text) < 80:
        return False
    if "系统正在维护" in text:
        return False
    return bool(WORK_RE.search(text) or len(text) >= 160)


def gdgpo_list_url(notice_type, page):
    q = urllib.parse.urlencode({
        "siteId": SITE_ID,
        "currPage": page,
        "pageSize": 40,
        "noticeType": notice_type,
        "operationStartTime": START + " 00:00:00",
        "operationEndTime": END + " 23:59:59",
    })
    return "https://gdgpo.czt.gd.gov.cn/gpcms/rest/web/v2/info/selectInfoForIndex?" + q


def collect_gdgpo_lists():
    rows = []
    headers = {"Accept": "application/json", "Referer": "https://gdgpo.czt.gd.gov.cn/"}
    for notice_type in GDGPO_TYPES:
        page = 1
        got = 0
        total = None
        while True:
            dest = os.path.join(CACHE, "gdgpo", "tender_lists", "%s_%03d.json" % (notice_type, page))
            status, body = load_or_fetch(gdgpo_list_url(notice_type, page), dest, headers=headers)
            if status != 200:
                raise RuntimeError("gdgpo list %s page %s status %s" % (notice_type, page, status))
            data = json.loads(body.decode("utf-8"))
            payload = data.get("data") or {}
            batch = payload.get("rows") or []
            total = payload.get("total")
            print("gdgpo", notice_type, "page", page, "rows", len(batch), "total", total)
            if not batch:
                break
            rows.extend(batch)
            got += len(batch)
            if total is not None and got >= int(total):
                break
            if len(batch) < 40:
                break
            page += 1
            if page > 80:
                break
    seen = set()
    uniq = []
    for row in rows:
        nid = row.get("id")
        title = row.get("title") or ""
        day = ymd_from_any(row.get("noticeTime"))
        if not nid or nid in seen:
            continue
        if str(row.get("noticeType") or "") not in GDGPO_TYPES:
            continue
        if not in_range(day) or excluded_title(title):
            continue
        seen.add(nid)
        uniq.append(row)
    return uniq


def gdgpo_detail(nid):
    dest = os.path.join(CACHE, "gdgpo", "tender_details", nid + ".json")
    url = "https://gdgpo.czt.gd.gov.cn/gpcms/rest/web/v2/info/getInfoById?site=%s&id=%s" % (SITE_ID, nid)
    status, body = load_or_fetch(url, dest, headers={"Accept": "application/json", "Referer": "https://gdgpo.czt.gd.gov.cn/"})
    if status != 200:
        return None
    return (json.loads(body.decode("utf-8")).get("data") or {})


def gdgpo_public_url(row):
    return (
        "https://gdgpo.czt.gd.gov.cn/maincms-web/noticeGd?type=notice&id=%s&channel=%s&noticeType=%s"
        % (row.get("id"), row.get("channel") or "", row.get("noticeType") or "")
    )


def ygp_search(name, payload, page):
    dest = os.path.join(CACHE, "ygp", "tender_lists", "%s_%03d.json" % (name, page))
    url = "https://ygp.gdzwfw.gov.cn/ggzy-portal/search/v2/items"
    headers = {
        "Accept": "application/json",
        "Referer": "https://ygp.gdzwfw.gov.cn/",
        "Content-Type": "application/json",
    }
    body_payload = dict(payload)
    body_payload["pageNo"] = page
    if os.path.exists(dest) and os.path.getsize(dest) > 20:
        body = open(dest, "rb").read()
        status = 200
    else:
        status, body = fetch(
            url,
            dest,
            headers=headers,
            data=json.dumps(body_payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
        )
    if status != 200:
        raise RuntimeError("ygp list %s page %s status %s" % (name, page, status))
    data = json.loads(body.decode("utf-8")).get("data") or {}
    return data


def collect_ygp_lists(name, payload, keep_fn):
    page = 1
    rows = []
    total = None
    while True:
        data = ygp_search(name, payload, page)
        batch = data.get("pageData") or []
        total = data.get("total")
        print("ygp", name, "page", page, "rows", len(batch), "total", total)
        if not batch:
            break
        rows.extend(batch)
        page_size = int(payload.get("pageSize") or 50)
        if total is not None and len(rows) >= int(total):
            break
        if len(batch) < page_size:
            break
        page += 1
        if page > 200:
            break
    seen = set()
    uniq = []
    for row in rows:
        nid = row.get("noticeId")
        title = row.get("noticeTitle") or ""
        day = ymd_from_any(row.get("publishDate"))
        key = nid or row.get("docId")
        if not key or key in seen:
            continue
        if not in_range(day):
            continue
        if not keep_fn(row):
            continue
        seen.add(key)
        uniq.append(row)
    print("ygp", name, "kept", len(uniq), "from", len(rows))
    return uniq


def keep_ygp_a(row):
    title = row.get("noticeTitle") or ""
    if excluded_title(title):
        return False
    if (row.get("noticeNature") or "") not in ("", "正常公告"):
        return False
    if (row.get("datasetName") or "") not in ("招标公告、资格预审公告", "招标公告"):
        return False
    return True


def keep_ygp_r(row):
    title = row.get("noticeTitle") or ""
    if excluded_title(title):
        return False
    if (row.get("datasetName") or "") != "采购公告" and (row.get("noticeThirdTypeDesc") or "") != "采购公告":
        return False
    return True


def keep_ygp_z(row):
    title = row.get("noticeTitle") or ""
    if excluded_title(title):
        return False
    return bool(KEEP_Z_RE.search(title))


def ygp_node_id(row):
    site = row.get("regionCode") or row.get("siteCode") or "44"
    key = "|".join([
        str(site),
        str(row.get("noticeSecondType") or ""),
        str(row.get("tradingProcess") or ""),
        str(row.get("projectType") or ""),
    ])
    if key in NODE_CACHE:
        return NODE_CACHE[key], site
    qs = urllib.parse.urlencode({
        "siteCode": site,
        "tradingType": row.get("noticeSecondType") or "",
        "bizCode": row.get("tradingProcess") or "",
        "classify": row.get("projectType") or "",
        "projectCode": row.get("projectCode") or "",
    })
    dest = os.path.join(CACHE, "ygp", "nodes", key.replace("|", "_") + ".json")
    status, body = load_or_fetch(
        "https://ygp.gdzwfw.gov.cn/ggzy-portal/center/apis/trading-notice/new/singleNode?" + qs,
        dest,
        headers={"Accept": "application/json", "Referer": "https://ygp.gdzwfw.gov.cn/"},
    )
    node = None
    if status == 200:
        try:
            node = json.loads(body.decode("utf-8")).get("data")
        except Exception:
            node = None
    if node:
        NODE_CACHE[key] = node
    return node, site


def ygp_detail(row):
    node, site = ygp_node_id(row)
    if not node:
        return None
    nid = row.get("noticeId") or "unknown"
    dest = os.path.join(CACHE, "ygp", "tender_details", nid + ".json")
    qs = urllib.parse.urlencode({
        "nodeId": node,
        "version": row.get("edition") or "v3",
        "tradingType": row.get("noticeSecondType") or "",
        "noticeId": row.get("noticeId") or "",
        "bizCode": row.get("tradingProcess") or "",
        "projectCode": row.get("projectCode") or "",
        "siteCode": site,
    })
    status, body = load_or_fetch(
        "https://ygp.gdzwfw.gov.cn/ggzy-portal/center/apis/trading-notice/new/detail?" + qs,
        dest,
        headers={"Accept": "application/json", "Referer": "https://ygp.gdzwfw.gov.cn/"},
    )
    if status != 200:
        return None
    data = json.loads(body.decode("utf-8"))
    if data.get("errcode") not in (0, "0", None) and not data.get("data"):
        # cached bad node; refetch once
        if os.path.exists(dest):
            os.remove(dest)
        NODE_CACHE.pop("|".join([
            str(site),
            str(row.get("noticeSecondType") or ""),
            str(row.get("tradingProcess") or ""),
            str(row.get("projectType") or ""),
        ]), None)
        node, site = ygp_node_id(row)
        if not node:
            return None
        qs = urllib.parse.urlencode({
            "nodeId": node,
            "version": row.get("edition") or "v3",
            "tradingType": row.get("noticeSecondType") or "",
            "noticeId": row.get("noticeId") or "",
            "bizCode": row.get("tradingProcess") or "",
            "projectCode": row.get("projectCode") or "",
            "siteCode": site,
        })
        status, body = fetch(
            "https://ygp.gdzwfw.gov.cn/ggzy-portal/center/apis/trading-notice/new/detail?" + qs,
            dest,
            headers={"Accept": "application/json", "Referer": "https://ygp.gdzwfw.gov.cn/"},
        )
        if status != 200:
            return None
        data = json.loads(body.decode("utf-8"))
    return data.get("data") or {}


def ygp_detail_text(meta):
    parts = []
    title = meta.get("title") or ""
    if title:
        parts.append(title)
    for col in meta.get("tradingNoticeColumnModelList") or []:
        if col.get("richtext"):
            parts.append(strip_html(col.get("richtext")))
        for table in col.get("multiKeyValueTableList") or []:
            for kv in table:
                key = kv.get("key") or ""
                val = kv.get("value") or ""
                if key or val:
                    parts.append("%s：%s" % (key, val))
        model = col.get("tradingNoticeTableColumnModel") or {}
        # ignore unused table model
        _ = model
    text = "\n".join([p for p in parts if p]).strip()
    return strip_html(text) if "<" in text else text


def ygp_public_url(row):
    q = urllib.parse.urlencode({
        "noticeId": row.get("noticeId") or "",
        "projectCode": row.get("projectCode") or "",
        "bizCode": row.get("tradingProcess") or "",
        "siteCode": row.get("regionCode") or row.get("siteCode") or "",
        "publishDate": row.get("publishDate") or "",
        "source": row.get("pubServicePlat") or "",
        "titleDetails": row.get("noticeSecondTypeDesc") or "",
        "classify": row.get("projectType") or "",
    })
    edition = row.get("edition") or "v3"
    trading = row.get("noticeSecondType") or "A"
    return "https://ygp.gdzwfw.gov.cn/#/44/new/jygg/%s/%s?%s" % (edition, trading, q)


def ygp_info_type(row):
    second = row.get("noticeSecondType")
    title = row.get("noticeTitle") or ""
    dataset = row.get("datasetName") or ""
    if second == "A" or "招标公告" in dataset or "招标公告" in title or "资格预审" in title:
        return "招标公告"
    return "采购公告"


def build_item(site, source_label, business, info_type, title, url, detail, buyer, place, budget, platform, published_at):
    detail = clip(re.sub(r"[ \t]+", " ", detail or ""), 1800)
    return {
        "site": site,
        "source_label": source_label,
        "region": "广东省",
        "business": business,
        "info_type": info_type,
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": make_summary(detail),
        "detail": detail,
        "buyer": buyer or "",
        "place": place or "",
        "budget": budget or "",
        "platform": platform or "",
        "published_at": published_at,
    }


def write_out(items, stop_reason=""):
    items = [x for x in items if x.get("info_type") in ("招标公告", "采购公告")]
    items.sort(key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    week_count = sum(1 for x in items if (x.get("published_at") or "") >= WEEK_START)
    out = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "广东省政府采购网 / 广东省公共资源交易平台",
        "official_urls": [
            "https://ygp.gdzwfw.gov.cn/",
            "https://gdgpo.czt.gd.gov.cn/",
        ],
        "date_from": START,
        "date_to": END,
        "filter": "招标公告、采购公告、竞争性磋商、竞争性谈判、询价、询比；不含征求意见、采购意向、中标、成交、结果、变更、更正、废标、流标、终止",
        "total": len(items),
        "week_count": week_count,
        "week_note": "本周按 2026-12-28 至 2027-01-01 计",
        "items": items,
    }
    if stop_reason:
        out["stop_reason"] = stop_reason
        if not items:
            out["total"] = 0
    elif not items:
        out["stop_reason"] = "公开入口未返回日期范围内可采集的招标公告或采购公告"
        out["total"] = 0
    with open(DATA_OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("WROTE", DATA_OUT, "total", out["total"], "week", week_count, "stop", stop_reason or "None")
    return out


def main():
    os.makedirs(os.path.join(CACHE, "gdgpo", "tender_lists"), exist_ok=True)
    os.makedirs(os.path.join(CACHE, "gdgpo", "tender_details"), exist_ok=True)
    os.makedirs(os.path.join(CACHE, "ygp", "tender_lists"), exist_ok=True)
    os.makedirs(os.path.join(CACHE, "ygp", "tender_details"), exist_ok=True)
    os.makedirs(os.path.join(CACHE, "ygp", "nodes"), exist_ok=True)
    items = []
    seen_titles = set()
    stop_reason = ""
    try:
        g_rows = collect_gdgpo_lists()
        print("gdgpo unique", len(g_rows))
        for i, row in enumerate(g_rows, 1):
            meta = gdgpo_detail(row.get("id")) or {}
            title = meta.get("title") or row.get("title") or ""
            day = ymd_from_any(meta.get("noticeTime") or row.get("noticeTime"))
            detail = strip_html(meta.get("content") or "") or (meta.get("description") or row.get("description") or "")
            if not in_range(day) or excluded_title(title) or not has_work(detail):
                print("skip gdgpo", i, title[:40])
                continue
            source_label, info_type = GDGPO_TYPES.get(str(row.get("noticeType")), ("采购公告", "采购公告"))
            url = gdgpo_public_url(row)
            item = build_item(
                "广东省政府采购网",
                source_label,
                "政府采购",
                info_type,
                title,
                url,
                detail,
                meta.get("purchaser") or row.get("purchaser") or "",
                meta.get("regionName") or row.get("regionName") or "",
                extract_budget(detail, meta.get("budget") or row.get("budget") or ""),
                "广东政府采购智慧云平台",
                day,
            )
            key = (item["title"], item["published_at"])
            if key in seen_titles:
                continue
            seen_titles.add(key)
            items.append(item)
            if i % 50 == 0 or i == len(g_rows):
                print("gdgpo detail", i, "/", len(g_rows), "kept", len(items))

        ygp_jobs = [
            ("A", {
                "type": "trading-type",
                "pageSize": 50,
                "siteCode": "44",
                "secondType": "A",
                "publishStartTime": SCAN_START.replace("-", "") + "000000",
                "publishEndTime": SCAN_END.replace("-", "") + "235959",
                "tradingProcess": "3C11,3C12,3C13,3C14",
            }, keep_ygp_a, "工程建设", "广东省公共资源交易平台"),
            ("R", {
                "type": "trading-type",
                "pageSize": 50,
                "siteCode": "44",
                "secondType": "R",
                "publishStartTime": SCAN_START.replace("-", "") + "000000",
                "publishEndTime": SCAN_END.replace("-", "") + "235959",
                "tradingProcess": "3111",
            }, keep_ygp_r, "中介服务", "广东省公共资源交易平台"),
            ("Z", {
                "type": "trading-type",
                "pageSize": 50,
                "siteCode": "44",
                "secondType": "Z",
                "publishStartTime": SCAN_START.replace("-", "") + "000000",
                "publishEndTime": SCAN_END.replace("-", "") + "235959",
                "tradingProcess": "3I11",
            }, keep_ygp_z, "其他交易", "广东省公共资源交易平台"),
        ]
        for name, payload, keep_fn, business, site_name in ygp_jobs:
            rows = collect_ygp_lists(name, payload, keep_fn)
            kept_before = len(items)
            for i, row in enumerate(rows, 1):
                meta = ygp_detail(row) or {}
                title = meta.get("title") or row.get("noticeTitle") or ""
                day = ymd_from_any(meta.get("publishDate") or row.get("publishDate"))
                detail = ygp_detail_text(meta)
                if not in_range(day) or excluded_title(title) or not has_work(detail):
                    continue
                item = build_item(
                    site_name,
                    row.get("datasetName") or row.get("noticeThirdTypeDesc") or "交易公告",
                    business,
                    ygp_info_type(row),
                    title,
                    ygp_public_url(row),
                    detail,
                    extract_buyer(detail, row.get("projectOwner") or ""),
                    extract_place(detail, row.get("regionName") or row.get("siteName") or ""),
                    extract_budget(detail, ""),
                    row.get("pubServicePlat") or "广东省公共资源交易平台",
                    day,
                )
                key = (item["title"], item["published_at"])
                if key in seen_titles:
                    continue
                seen_titles.add(key)
                items.append(item)
                if i % 50 == 0 or i == len(rows):
                    print("ygp", name, "detail", i, "/", len(rows), "kept_now", len(items) - kept_before)
    except RuntimeError as e:
        stop_reason = str(e)
        print("STOP", stop_reason)
    except Exception as e:
        stop_reason = type(e).__name__ + ": " + str(e)
        print("STOP", stop_reason)
    write_out(items, stop_reason)


if __name__ == "__main__":
    main()
