# -*- coding: utf-8 -*-
"""Collect public Hebei demand notices. Cache-only helper; not a published script."""
from __future__ import print_function


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import datetime
import html
import json
import os
import re
import time
import traceback
import urllib.error
import urllib.request

ROOT = r"D:\Works\16-中船航海\国内企业热门需求"
CACHE = os.path.join(ROOT, "cache", "hebei")
LIST_DIR = os.path.join(CACHE, "lists")
DETAIL_DIR = os.path.join(CACHE, "details")
OUT_JSON = os.path.join(ROOT, "data", "extra_hebei.json")
LOG_PATH = os.path.join(CACHE, "crawl.log")
PROGRESS_PATH = os.path.join(CACHE, "progress.json")

SEARCH_URL = "https://szj.hebei.gov.cn/inteligentsearchnew/rest/esinteligentsearch/getFullTextDataNew"
SITE_ORIGIN = "https://szj.hebei.gov.cn"
LIST_REFERER = "https://szj.hebei.gov.cn/hbggfwpt/jydt/salesPlat.html"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
INTERVAL = 1.15
DATE_START = __import__('datetime').date.fromisoformat(SCAN_START)
DATE_END = __import__('datetime').date.fromisoformat(SCAN_END)
WEEK_START = __import__('datetime').date.fromisoformat(SCAN_WEEK_START)
PAGE_SIZE = 50
MAX_PAGES_PER_QUERY = 50

CATEGORIES = [
    {
        "cat": "003001001001",
        "business": "政府采购",
        "source_label": "政府采购",
        "info_type": "采购公告",
    },
    {
        "cat": "003001002001",
        "business": "工程建设",
        "source_label": "工程建设",
        "info_type": "招标公告",
    },
]

DROP_TITLE = re.compile(
    r"(中标公告|中标结果|中标候选人|成交公告|成交结果|结果公告|结果公示|"
    r"变更公告|更正公告|澄清公告|澄清文件|澄清变更|废标|流标|终止公告|终止公示|终止招标|"
    r"答疑|合同公示|合同公告|履约公示|招标文件修改)"
)
DROP_DETAIL = re.compile(
    r"(更正公告|澄清公告|澄清文件|答疑澄清|终止招标|变更公告|由于内容修改，原公告相关内容声明无效|答疑)"
)
KEEP_HINT = re.compile(
    r"(招标|采购|磋商|谈判|询价|资审|资格预审|竞争性|单一来源)"
)
WORK_HINT = re.compile(
    r"(采购需求|招标范围|建设内容|项目概况|工程规模|采购内容|招标内容|服务内容|"
    r"工作内容|项目内容|建设规模|简要技术|招标项目|项目名称|建设地点|预算金额|"
    r"合同估算|最高限价|采购项目|项目基本情况|项目编号|采购方式|招标方式|"
    r"采购人名称|招标人|申请人资格|拟采购)"
)
STOP_HTTP = {403, 405, 429}

os.makedirs(LIST_DIR, exist_ok=True)
os.makedirs(DETAIL_DIR, exist_ok=True)

last_request_at = 0.0
stop_reason = ""


def log(msg):
    line = "%s %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def save_progress(obj):
    with open(PROGRESS_PATH, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def throttle():
    global last_request_at
    now = time.time()
    wait = INTERVAL - (now - last_request_at)
    if wait > 0:
        time.sleep(wait)
    last_request_at = time.time()


def looks_blocked(text):
    if not text:
        return ""
    low = text.lower()
    # Normal notice pages can mention 验证码 in bid-opening instructions.
    is_notice = ("ewb-copy" in text) or ("titlecontent" in text) or ("项目概况" in text)
    if (not is_notice) and (
        "pageverify" in low
        or "请完成安全验证" in text
        or "请输入验证码" in text
        or 'id="yzm"' in low
        or "id='yzm'" in low
    ):
        return "验证码"
    if "请登录" in text or "登录后查看" in text:
        if not is_notice:
            return "登录墙"
    return ""


class StopCollect(Exception):
    pass


class SkipDetail(Exception):
    pass


def http_request(url, data=None, referer=None, accept=None):
    throttle()
    headers = {
        "User-Agent": UA,
        "Accept": accept or "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    body = None
    method = "GET"
    if data is not None:
        method = "POST"
        body = data if isinstance(data, bytes) else data.encode("utf-8")
        headers["Content-Type"] = "application/json;charset=UTF-8"
        headers["X-Requested-With"] = "XMLHttpRequest"
        headers["Accept"] = "application/json, text/javascript, */*; q=0.01"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            raw = resp.read()
            code = resp.status
            final = resp.geturl()
    except urllib.error.HTTPError as e:
        raw = b""
        try:
            raw = e.read() or b""
        except Exception:
            raw = b""
        code = e.code
        text = raw.decode("utf-8", "replace")
        if code in STOP_HTTP:
            raise StopCollect("HTTP %s %s" % (code, url))
        if code in (404, 410):
            raise SkipDetail("HTTP %s %s" % (code, url))
        raise StopCollect("HTTP %s %s %s" % (code, url, text[:180].replace("\x00", "")))
    except urllib.error.URLError as e:
        raise StopCollect("网络错误 %s %s" % (url, e))
    text = raw.decode("utf-8", "replace")
    blocked = looks_blocked(text)
    if blocked and data is not None:
        raise StopCollect("%s %s" % (blocked, url))
    return code, raw, text, final


def search_page(cat, day, pn):
    day_s = day.strftime("%Y-%m-%d")
    time_val = json.dumps(
        [{
            "fieldName": "webdate",
            "startTime": day_s + " 00:00:00",
            "endTime": day_s + " 23:59:59",
        }],
        ensure_ascii=False,
    )
    param = {
        "token": "",
        "pn": pn,
        "rn": PAGE_SIZE,
        "sdt": "",
        "edt": "",
        "wd": " ",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title",
        "cnum": "001",
        "sort": '{"webdate":0}',
        "ssort": "title",
        "cl": 200,
        "terminal": "",
        "condition": [{
            "fieldName": "categorynum",
            "equal": cat,
            "notEqual": None,
            "equalList": None,
            "notEqualList": None,
            "isLike": True,
            "likeType": 2,
        }],
        "time": time_val,
        "highlights": "title",
        "statistics": None,
        "unionCondition": None,
        "accuracy": "",
        "noParticiple": "0",
        "searchRange": None,
        "isBusiness": "1",
    }
    cache_name = "%s_%s_%03d.json" % (cat, day_s, pn)
    cache_path = os.path.join(LIST_DIR, cache_name)
    if os.path.exists(cache_path) and os.path.getsize(cache_path) > 20:
        with open(cache_path, "r", encoding="utf-8") as f:
            return json.load(f)
    code, raw, text, _final = http_request(
        SEARCH_URL,
        data=json.dumps(param, ensure_ascii=False),
        referer=LIST_REFERER,
    )
    if code != 200:
        raise StopCollect("列表非200 %s" % code)
    try:
        data = json.loads(text)
    except Exception:
        blocked = looks_blocked(text)
        raise StopCollect("列表非JSON %s" % (blocked or text[:180]))
    if "result" not in data:
        raise StopCollect("列表无result字段")
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data


def strip_html(raw):
    if not raw:
        return ""
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", raw)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?is)<br\s*/?>", "\n", text)
    text = re.sub(r"(?is)</p>", "\n", text)
    text = re.sub(r"(?is)</div>", "\n", text)
    text = re.sub(r"(?is)</tr>", "\n", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def extract_detail_html(page):
    m = re.search(r'(?is)<div class="ewb-copy">(.*?)<div class="ewb-file">', page)
    if m:
        return m.group(1)
    m = re.search(r'(?is)<div class="ewb-copy">(.*?)</div>\s*<div class="ewb-file"', page)
    if m:
        return m.group(1)
    m = re.search(r'(?is)<div class="ewb-copy">(.*)', page)
    if m:
        chunk = m.group(1)
        chunk = re.split(r'(?is)<div class="ewb-file">', chunk)[0]
        return chunk
    return ""


def first_match(patterns, text):
    for p in patterns:
        m = re.search(p, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,。;；")
            if val and val not in ("/", "-", "无", "详见"):
                return val[:120]
    return ""


def parse_fields(text):
    buyer = first_match(
        [
            r"采购人名称[:：\s]*([^\n]{2,80})",
            r"采购人信息[\s\S]{0,20}?名称[:：\s]*([^\n]{2,80})",
            r"招标人为\s*([^\n，,。；;]{2,80})",
            r"招标人[:：\s]*([^\n，,。；;]{2,80})",
            r"采购人[:：\s]*([^\n，,。；;]{2,80})",
            r"采购单位[:：\s]*([^\n，,。；;]{2,80})",
            r"项目业主为\s*([^\n，,。；;]{2,80})",
            r"项目业主[:：\s]*([^\n，,。；;]{2,80})",
        ],
        text,
    )
    if buyer.startswith("为 "):
        buyer = buyer[2:].strip()
    if "利害关系" in buyer or "不得参加" in buyer:
        buyer = ""
    place = first_match(
        [
            r"建设地点[:：\s]*([^\n]{2,80})",
            r"项目地点[:：\s]*([^\n]{2,80})",
            r"工程地点[:：\s]*([^\n]{2,80})",
            r"服务地点[:：\s]*([^\n]{2,80})",
            r"交货地点[:：\s]*([^\n]{2,80})",
        ],
        text,
    )
    if place:
        place = re.split(r"[，,。；;]|建筑功能|建设规模|招标范围", place)[0].strip()
    budget = first_match(
        [
            r"预算金额[:：\s]*([^\n]{1,40})",
            r"合同估算价[:：\s]*([^\n]{1,40})",
            r"工程合同估算价[^\n]{0,8}[:：\s]*([^\n]{1,40})",
            r"最高限价[:：\s]*([^\n]{1,40})",
            r"项目预算[:：\s]*([^\n]{1,40})",
            r"采购预算[:：\s]*([^\n]{1,40})",
        ],
        text,
    )
    summary_src = first_match(
        [
            r"采购需求[:：\s]*(.{20,400})",
            r"招标范围[:：\s]*(.{20,400})",
            r"建设内容[:：\s]*(.{20,400})",
            r"项目概况[:：\s]*(.{20,400})",
            r"工程规模[:：\s]*(.{20,400})",
        ],
        text,
    )
    summary = (summary_src or text)[:280]
    return buyer, place, budget, summary


def title_keep(title):
    if not title:
        return False
    if re.search(r"test-测-试|测试公告", title, re.I):
        return False
    if DROP_TITLE.search(title):
        return False
    if re.search(r"(澄清|更正|变更)$", title):
        return False
    if "澄清" in title and "招标公告" not in title and "采购公告" not in title:
        return False
    # Source categories are already limited to demand notices.
    return True


def detail_ok(text):
    if not text or len(text) < 60:
        return False
    head = text[:220]
    head_check = re.sub(r"有无.{0,12}(更正公告|澄清公告|澄清|更正)", "", head)
    head_check = re.sub(r"澄清、修改和更正|修改和更正|有无澄清和修改", "", head_check)
    if DROP_DETAIL.search(head_check):
        return False
    if "各潜在投标人" in head and "问题" in head:
        return False
    if WORK_HINT.search(text):
        return True
    return False


def abs_url(linkurl):
    if not linkurl:
        return ""
    if linkurl.startswith("http"):
        return linkurl
    if linkurl.startswith("/hbggfwpt/"):
        return SITE_ORIGIN + linkurl
    if linkurl.startswith("/"):
        return SITE_ORIGIN + "/hbggfwpt" + linkurl
    return SITE_ORIGIN + "/hbggfwpt/" + linkurl


def fetch_detail(infoid, url):
    cache_path = os.path.join(DETAIL_DIR, infoid + ".html")
    if os.path.exists(cache_path) and os.path.getsize(cache_path) > 200:
        with open(cache_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    code, raw, text, _final = http_request(url, referer=LIST_REFERER)
    if code != 200:
        raise StopCollect("详情非200 %s %s" % (code, url))
    blocked = looks_blocked(text)
    if blocked == "验证码":
        raise StopCollect("详情验证码 %s" % url)
    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(text)
    return text


def daterange():
    d = DATE_START
    while d <= DATE_END:
        yield d
        d += datetime.timedelta(days=1)


def collect_lists():
    records = []
    seen = set()
    for meta in CATEGORIES:
        cat = meta["cat"]
        for day in daterange():
            pn = 0
            page_no = 0
            total = None
            while page_no < MAX_PAGES_PER_QUERY:
                data = search_page(cat, day, pn)
                result = data.get("result") or {}
                recs = result.get("records") or []
                total = int(result.get("totalcount") or 0)
                log("list %s %s pn=%s got=%s total=%s" % (cat, day, pn, len(recs), total))
                if total > MAX_PAGES_PER_QUERY * PAGE_SIZE:
                    raise StopCollect(
                        "单日分类超过无验证码可翻页上限 %s %s total=%s" % (cat, day, total)
                    )
                for rec in recs:
                    infoid = rec.get("infoid") or rec.get("id")
                    if not infoid or infoid in seen:
                        continue
                    seen.add(infoid)
                    rec["_meta"] = meta
                    records.append(rec)
                page_no += 1
                pn += PAGE_SIZE
                if not recs or pn >= total:
                    break
            if page_no >= MAX_PAGES_PER_QUERY and total and pn < total:
                raise StopCollect("翻页达到验证码阈值 %s %s" % (cat, day))
    return records


def build_items(records):
    items = []
    skipped = {"title": 0, "date": 0, "detail": 0, "work": 0}
    for i, rec in enumerate(records, 1):
        title = (rec.get("titlenew") or rec.get("title") or "").strip()
        title = re.sub(r"<[^>]+>", "", title)
        if not title_keep(title):
            skipped["title"] += 1
            continue
        webdate = (rec.get("webdate") or rec.get("infodate") or "")[:10]
        try:
            pub = datetime.datetime.strptime(webdate, "%Y-%m-%d").date()
        except Exception:
            skipped["date"] += 1
            continue
        if pub < DATE_START or pub > DATE_END:
            skipped["date"] += 1
            continue
        url = abs_url(rec.get("linkurl") or "")
        infoid = rec.get("infoid") or ("x" + str(i))
        if not url:
            skipped["detail"] += 1
            continue
        try:
            page = fetch_detail(infoid, url)
        except StopCollect:
            raise
        except SkipDetail as e:
            log("detail skip %s" % e)
            skipped["detail"] += 1
            continue
        except Exception as e:
            log("detail fail %s %s" % (url, e))
            skipped["detail"] += 1
            continue
        detail_html = extract_detail_html(page)
        detail = strip_html(detail_html)
        if not detail:
            # fallback: whole page text without scripts
            detail = strip_html(page)
        if not detail_ok(detail):
            skipped["work"] += 1
            continue
        buyer, place, budget, summary = parse_fields(detail)
        if not buyer:
            buyer = rec.get("infod") or ""
        platform = rec.get("infod") or "河北省公共资源交易平台"
        meta = rec.get("_meta") or {}
        item = {
            "site": "河北省公共资源交易平台",
            "source_label": meta.get("source_label") or rec.get("catename") or "",
            "region": "河北省",
            "business": meta.get("business") or rec.get("catename") or "",
            "info_type": meta.get("info_type") or "招标公告",
            "title": title,
            "url": url,
            "detail_url": url,
            "summary": summary,
            "detail": detail[:1800],
            "buyer": buyer,
            "place": place,
            "budget": budget,
            "platform": platform,
            "published_at": pub.strftime("%Y-%m-%d"),
        }
        items.append(item)
        if i % 20 == 0:
            log("details processed %s/%s kept=%s" % (i, len(records), len(items)))
            save_progress({"processed": i, "kept": len(items), "skipped": skipped, "partial_items": len(items)})
            with open(os.path.join(CACHE, "partial_items.json"), "w", encoding="utf-8") as f:
                json.dump(items, f, ensure_ascii=False)
    with open(os.path.join(CACHE, "partial_items.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    return items, skipped


def write_output(items, stop, extra):
    items_sorted = sorted(items, key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    payload = {
        "scanned_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "河北省公共资源交易平台",
        "official_url": "https://szj.hebei.gov.cn/hbggfwpt/",
        "list_url": "https://szj.hebei.gov.cn/hbggfwpt/jydt/salesPlat.html",
        "date_start": DATE_START.isoformat(),
        "date_end": DATE_END.isoformat(),
        "total": len(items_sorted),
        "week_total": sum(1 for x in items_sorted if (x.get("published_at") or "") >= WEEK_START.isoformat()),
        "stop_reason": stop or "",
        "stats": extra,
        "items": items_sorted,
    }
    tmp = OUT_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, OUT_JSON)
    log("wrote %s total=%s week=%s" % (OUT_JSON, payload["total"], payload["week_total"]))
    return payload


def main():
    global stop_reason
    log("start hebei collect")
    items = []
    skipped = {}
    records = []
    holder = {"items": items, "skipped": skipped}

    def build_items_keep(records_in):
        built, skipped_in = build_items(records_in)
        holder["items"] = built
        holder["skipped"] = skipped_in
        return built, skipped_in

    try:
        records = collect_lists()
        log("list records %s" % len(records))
        items, skipped = build_items_keep(records)
        stop_reason = ""
    except StopCollect as e:
        stop_reason = str(e)
        items = holder.get("items") or items
        skipped = holder.get("skipped") or skipped
        partial_path = os.path.join(CACHE, "partial_items.json")
        if (not items) and os.path.exists(partial_path):
            with open(partial_path, "r", encoding="utf-8") as f:
                items = json.load(f)
        log("STOP " + stop_reason)
    except Exception as e:
        stop_reason = "异常 %s" % e
        log("ERROR " + traceback.format_exc())
    extra = {
        "list_records": len(records),
        "skipped": skipped,
        "sample_titles": [x["title"] for x in items[:3]],
    }
    payload = write_output(items, stop_reason, extra)
    save_progress({
        "done": True,
        "total": payload["total"],
        "week_total": payload["week_total"],
        "stop_reason": stop_reason,
        "samples": extra["sample_titles"],
    })
    print(json.dumps({
        "total": payload["total"],
        "week_total": payload["week_total"],
        "stop_reason": stop_reason,
        "samples": extra["sample_titles"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
