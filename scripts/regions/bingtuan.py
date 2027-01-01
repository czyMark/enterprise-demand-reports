# Collect Bingtuan official public notices. Not part of scripts/.

import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from _crawl_common import (  # noqa: E402
    Fetcher,
    StopCrawl,
    keep_title,
    make_item,
    strip_html,
    write_outputs,
)

BASE = r"D:\Works\16-中船航海\国内企业热门需求"
CACHE = os.path.join(BASE, "cache", "bingtuan")
OUT = os.path.join(BASE, "data", "extra_bingtuan.json")
REPORT = os.path.join(CACHE, "report.json")
SITE = "兵团公共资源交易平台"
REGION = "新疆生产建设兵团"
OFFICIAL = "https://ggzy.xjbt.gov.cn/"
LIST_API = "https://ggzy.xjbt.gov.cn/inteligentsearch/rest/esinteligentsearch/getFullTextDataNew"
CATS = [
    ("004001001001", "工程建设", "招标公告", "招标公告"),
    ("004001002001", "工程建设", "招标公告", "招标公告"),
    ("004001003001", "工程建设", "招标公告", "招标公告"),
    ("004001004001", "工程建设", "招标公告", "招标公告"),
    ("004001005001", "工程建设", "招标公告", "招标公告"),
    ("004002001002", "政府采购", "采购公告", "采购公告"),
    ("004002002002", "政府采购", "采购公告", "采购公告"),
    ("004002003002", "政府采购", "采购公告", "采购公告"),
    ("004002004002", "政府采购", "采购公告", "采购公告"),
]


def list_payload(catenum, page, size=15):
    return {
        "token": "",
        "pn": page * size,
        "rn": size,
        "sdt": SCAN_START + " 00:00:00",
        "edt": SCAN_END + " 23:59:59",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title;content",
        "cnum": "001",
        "sort": '{"webdate":"0"}',
        "ssort": "title",
        "cl": 500,
        "terminal": "",
        "condition": [
            {
                "fieldName": "categorynum",
                "equal": catenum,
                "notEqual": None,
                "equalList": None,
                "notEqualList": None,
                "isLike": True,
                "likeType": 2,
            }
        ],
        "time": "",
        "highlights": "",
        "statistics": None,
        "unionCondition": None,
        "accuracy": "100",
        "noParticiple": "1",
        "searchRange": None,
        "isBusiness": "1",
    }


def abs_url(link: str) -> str:
    if not link:
        return ""
    if link.startswith("http"):
        return link
    if not link.startswith("/"):
        link = "/" + link
    return "https://ggzy.xjbt.gov.cn" + link


def parse_detail(html: str) -> str:
    # Prefer the full article body. Procurement pages contain nested divs,
    # so a short non-greedy match would truncate the notice.
    for pat in [
        r'class="ewb-article-info"[^>]*>([\s\S]*?)(?:<span id="template-innerinfo"|<div id="qianzhang")',
        r'class="ewb-article-info"[^>]*>([\s\S]*?)</div>\s*<div>\s*</div>\s*</div>',
        r'id="articleSection"[^>]*>([\s\S]*?)</div>\s*<div>\s*</div>\s*</div>',
        r'id="infoContentM"[^>]*>([\s\S]*?)</div>',
        r"<body[^>]*>([\s\S]*)</body>",
    ]:
        m = re.search(pat, html, re.I)
        if m and len(strip_html(m.group(1))) > 80:
            return m.group(1)
    return html


def fetch_lists(fetcher: Fetcher):
    records = []
    seen = set()
    for catenum, business, source_label, info_type in CATS:
        page = 0
        size = 15
        while True:
            status, raw, text = fetcher.request(
                LIST_API,
                method="POST",
                data=list_payload(catenum, page, size),
                headers={
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": "https://ggzy.xjbt.gov.cn/jygk/%s/construction_project.html" % catenum[:6],
                    "Content-Type": "application/json;charset=UTF-8",
                },
            )
            if status != 200:
                raise StopCrawl("列表接口 HTTP %s，栏目 %s" % (status, catenum))
            try:
                data = json.loads(text)
            except Exception:
                raise StopCrawl("列表接口返回非 JSON，栏目 %s" % catenum)
            result = (data or {}).get("result") or {}
            rows = result.get("records") or []
            total = int(result.get("totalcount") or 0)
            cache_file = os.path.join(CACHE, "lists", "%s_%03d.json" % (catenum, page))
            with open(cache_file, "w", encoding="utf-8") as f:
                f.write(text)
            print("BT list", catenum, "page", page, "rows", len(rows), "total", total)
            if not rows:
                break
            for row in rows:
                title = strip_html(row.get("title") or "")
                day = (row.get("webdate") or row.get("infodate") or "")[:10]
                url = abs_url(row.get("linkurl") or "")
                if not url or url in seen:
                    continue
                seen.add(url)
                records.append(
                    {
                        "title": title,
                        "day": day,
                        "url": url,
                        "business": business,
                        "source_label": source_label,
                        "info_type": info_type,
                        "platform": row.get("xxly") or SITE,
                        "snippet": row.get("content") or "",
                    }
                )
            if (page + 1) * size >= total or len(rows) < size:
                break
            page += 1
            if page > 80:
                break
    return records


def fetch_details(fetcher: Fetcher, records):
    items = []
    for i, rec in enumerate(records, 1):
        if rec["day"] and not (SCAN_START <= rec["day"] <= SCAN_END):
            continue
        if not keep_title(rec["title"]):
            continue
        cache_file = fetcher.cache_path("details", rec["url"], ".html")
        html = ""
        if os.path.exists(cache_file) and os.path.getsize(cache_file) > 200:
            html = open(cache_file, "r", encoding="utf-8", errors="ignore").read()
        else:
            status, raw, html = fetcher.request(rec["url"], headers={"Accept": "text/html"})
            if status != 200:
                print(" skip detail", status, rec["url"])
                continue
            with open(cache_file, "w", encoding="utf-8") as f:
                f.write(html)
        detail = parse_detail(html)
        if len(strip_html(detail)) < 80 and rec.get("snippet"):
            detail = rec["snippet"]
        item = make_item(
            site=SITE,
            source_label=rec["source_label"],
            region=REGION,
            business=rec["business"],
            info_type=rec["info_type"],
            title=rec["title"],
            url=rec["url"],
            detail=detail,
            published_at=rec["day"],
            platform=SITE,
        )
        if item:
            items.append(item)
        if i % 20 == 0:
            print("BT detail", i, "/", len(records), "kept", len(items))
    return items


def main():
    os.makedirs(os.path.join(CACHE, "lists"), exist_ok=True)
    fetcher = Fetcher(CACHE, referer=OFFICIAL)
    stop_reason = "无"
    items = []
    try:
        status, raw, text = fetcher.request(OFFICIAL, headers={"Accept": "text/html"})
        if status != 200 or "兵团公共资源交易平台" not in text:
            raise StopCrawl("官方首页无法公开读取")
        records = fetch_lists(fetcher)
        print("BT candidates", len(records))
        items = fetch_details(fetcher, records)
    except StopCrawl as e:
        stop_reason = e.reason
        print("BT STOP", stop_reason)
    report = write_outputs(
        OUT,
        REPORT,
        SITE,
        items,
        OFFICIAL,
        stop_reason,
        extra={"list_entry": "https://ggzy.xjbt.gov.cn/jygk/004001/construction_project.html"},
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
