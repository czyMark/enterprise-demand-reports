# Collect Tibet official public notices. Not part of scripts/.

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
import urllib.parse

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
CACHE = os.path.join(BASE, "cache", "xizang")
OUT = os.path.join(BASE, "data", "extra_xizang.json")
REPORT = os.path.join(CACHE, "report.json")
REGION = "西藏自治区"
GGZY = "https://ggzy.xizang.gov.cn/"
CCGP = "http://www.ccgp-xizang.gov.cn/"
SITE_GGZY = "西藏公共资源交易平台"
SITE_CCGP = "西藏采购网"

ITEM_RE = re.compile(
    r"window\.open\('([^']+)'\)[\s\S]*?<span></span><span>([^<]+)</span>[\s\S]*?<p>(\d{4}-\d{2}-\d{2})</p>",
    re.I,
)
ITEM_RE2 = re.compile(
    r"window\.open\('([^']+)'\)[\s\S]*?<span>([^<]+)</span>[\s\S]*?<p>(\d{4}-\d{2}-\d{2})</p>",
    re.I,
)


def form_body(channel_id):
    return urllib.parse.urlencode(
        {
            "title": "",
            "channelId": channel_id,
            "areaNo": "",
            "projectType": "",
            "inDates": "",
            "timeBegin": SCAN_START,
            "timeEnd": SCAN_END,
        }
    ).encode("utf-8")


def parse_list(html: str):
    rows = ITEM_RE.findall(html) or ITEM_RE2.findall(html)
    out = []
    for url, title, day in rows:
        if url.startswith("/"):
            url = "https://ggzy.xizang.gov.cn" + url
        out.append((url, strip_html(title), day))
    count = 0
    m = re.search(r",count:\s*(\d+)", html)
    if m:
        count = int(m.group(1))
    return out, count


def fetch_ggzy_list(fetcher: Fetcher, channel_id, business, source_label, info_type, path_hint):
    records = []
    seen = set()
    page = 1
    total = None
    while True:
        if page == 1:
            url = "https://ggzy.xizang.gov.cn/search/queryContents.jhtml"
        else:
            url = "https://ggzy.xizang.gov.cn/search/queryContents_%d.jhtml" % page
        status, raw, html = fetcher.request(
            url,
            method="POST",
            data=form_body(channel_id),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "text/html,application/xhtml+xml",
                "Referer": "https://ggzy.xizang.gov.cn/%s" % path_hint,
            },
        )
        if status != 200:
            raise StopCrawl("西藏交易平台列表 HTTP %s" % status)
        cache_file = os.path.join(CACHE, "lists", "ggzy_%s_%03d.html" % (channel_id, page))
        with open(cache_file, "w", encoding="utf-8") as f:
            f.write(html)
        rows, count = parse_list(html)
        if total is None:
            total = count
        print("XZ GGZY", channel_id, "page", page, "rows", len(rows), "total", total)
        if not rows:
            break
        oldest = min(r[2] for r in rows)
        for href, title, day in rows:
            if href in seen:
                continue
            seen.add(href)
            records.append(
                {
                    "title": title,
                    "day": day,
                    "url": href,
                    "business": business,
                    "source_label": source_label,
                    "info_type": info_type,
                    "site": SITE_GGZY,
                    "kind": "ggzy",
                }
            )
        if oldest < SCAN_START:
            break
        if total and page * 10 >= total:
            break
        if len(rows) < 10:
            break
        page += 1
        if page > 60:
            break
    return records


def fetch_ggzy_detail(fetcher: Fetcher, rec):
    cache_html = fetcher.cache_path("details", rec["url"], ".html")
    if os.path.exists(cache_html) and os.path.getsize(cache_html) > 200:
        html = open(cache_html, "r", encoding="utf-8", errors="ignore").read()
    else:
        try:
            status, raw, html = fetcher.request(rec["url"], headers={"Accept": "text/html"}, timeout=50)
        except StopCrawl as e:
            if any(x in e.reason for x in ("HTTP 403", "HTTP 405", "HTTP 429", "验证码", "登录")):
                raise
            return None
        if status != 200:
            return None
        with open(cache_html, "w", encoding="utf-8") as f:
            f.write(html)
    m = re.search(r"var pc = '([^']*)'", html)
    path_m = re.search(r'layui-this" lay-id="([^"]+)"', html)
    if not m or not m.group(1):
        return None
    pc = m.group(1)
    path = path_m.group(1) if path_m else ("jyxxgcgg" if rec["business"] == "工程建设" else "jyxxzcgg")
    cache_json = fetcher.cache_path("details", rec["url"] + "#json", ".json")
    if os.path.exists(cache_json) and os.path.getsize(cache_json) > 50:
        text = open(cache_json, "r", encoding="utf-8", errors="ignore").read()
    else:
        try:
            status, raw, text = fetcher.request(
                "https://ggzy.xizang.gov.cn/personalitySearch/initDetailbyProjectCode",
                method="POST",
                data={"projectCode": pc, "path": path, "sId": 22},
                headers={
                    "Content-Type": "application/json",
                    "JEECMS-Auth-Token": "",
                    "Redirect-Header": "false",
                    "Referer": rec["url"],
                },
                timeout=50,
            )
        except StopCrawl as e:
            if any(x in e.reason for x in ("HTTP 403", "HTTP 405", "HTTP 429", "验证码", "登录")):
                raise
            return None
        if status != 200:
            return None
        with open(cache_json, "w", encoding="utf-8") as f:
            f.write(text)
    try:
        data = json.loads(text)
    except Exception:
        return None
    if str(data.get("code")) != "200":
        msg = str(data.get("message") or "")
        if "登录" in msg:
            raise StopCrawl("西藏详情接口要求登录：%s" % msg)
        return None
    rows = ((data.get("data") or {}).get("listData")) or []
    chosen = None
    for row in rows:
        if str(row.get("id")) in rec["url"] or row.get("title") == rec["title"]:
            chosen = row
            break
    if not chosen and rows:
        chosen = rows[0]
    if not chosen:
        return None
    return chosen.get("txt") or ""


def fetch_ccgp_list(fetcher: Fetcher):
    records = []
    seen = set()
    page = 1
    size = 20
    while True:
        qs = urllib.parse.urlencode(
            {
                "siteId": "18de62f0-2fb0-4187-a6c1-cd8fcbfb4585",
                "channel": "b541ffff-03ee-4160-be64-b11ccf79660d",
                "currPage": str(page),
                "pageSize": str(size),
                "noticeType": "00101",
                "cityOrArea": "",
                "noticeName": "",
                "operationStartTime": "",
                "operationEndTime": "",
                "selectTimeName": "noticeTime",
            }
        )
        url = "http://www.ccgp-xizang.gov.cn/freecms/rest/v1/notice/selectInfoMoreChannel.do?&" + qs
        status, raw, text = fetcher.request(
            url,
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Referer": "http://www.ccgp-xizang.gov.cn/freecms/site/xizang/xzcggg/index.html",
                "X-Requested-With": "XMLHttpRequest",
            },
        )
        if status != 200:
            raise StopCrawl("西藏采购网列表 HTTP %s" % status)
        cache_file = os.path.join(CACHE, "lists", "ccgp_%03d.json" % page)
        with open(cache_file, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            data = json.loads(text)
        except Exception:
            raise StopCrawl("西藏采购网列表返回非 JSON")
        rows = data.get("data") or []
        print("XZ CCGP page", page, "rows", len(rows), "total", data.get("total"))
        if not rows:
            break
        stop = False
        for row in rows:
            title = strip_html(row.get("title") or (row.get("fieldValues") or {}).get("f_noticeName") or "")
            day = ((row.get("fieldValues") or {}).get("f_noticeTime") or "")[:10]
            href = row.get("pageurl") or ""
            if href.startswith("http"):
                pass
            elif href.startswith("/"):
                href = "http://www.ccgp-xizang.gov.cn" + href
            elif href:
                href = "http://www.ccgp-xizang.gov.cn/freecms/site/xizang/" + href.lstrip("/")
            if day and day < SCAN_START:
                stop = True
                continue
            if not href or href in seen:
                continue
            seen.add(href)
            records.append(
                {
                    "title": title,
                    "day": day,
                    "url": href,
                    "business": "政府采购",
                    "source_label": "采购公告",
                    "info_type": "采购公告",
                    "site": SITE_CCGP,
                    "kind": "ccgp",
                    "snippet": row.get("description") or "",
                }
            )
        if stop:
            break
        page += 1
        if page > 80:
            break
    return records


def fetch_ccgp_detail(fetcher: Fetcher, rec):
    cache_file = fetcher.cache_path("details", rec["url"], ".html")
    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 200:
        html = open(cache_file, "r", encoding="utf-8", errors="ignore").read()
    else:
        try:
            status, raw, html = fetcher.request(rec["url"], headers={"Accept": "text/html"}, timeout=20)
        except StopCrawl as e:
            if any(x in e.reason for x in ("HTTP 403", "HTTP 405", "HTTP 429", "验证码", "登录")):
                raise
            return rec.get("snippet") or ""
        if status != 200:
            return rec.get("snippet") or ""
        with open(cache_file, "w", encoding="utf-8") as f:
            f.write(html)
    m = re.search(r'id="print-content"[^>]*>([\s\S]*?)(?:<div class="tool"|$)', html)
    if m:
        return m.group(1) or html
    m = re.search(r'class="notice-con"[^>]*>([\s\S]*?)</div>\s*</div>', html)
    if m:
        return m.group(1)
    return html


def main():
    os.makedirs(os.path.join(CACHE, "lists"), exist_ok=True)
    fetcher = Fetcher(CACHE, referer=GGZY)
    stop_reason = "无"
    items = []
    notes = []
    try:
        status, raw, text = fetcher.request(GGZY, headers={"Accept": "text/html"})
        if status != 200 or "西藏公共资源交易平台" not in text:
            raise StopCrawl("西藏公共资源交易平台首页无法公开读取")
        records = []
        records.extend(fetch_ggzy_list(fetcher, "3541", "工程建设", "招标公告", "招标公告", "jyxxgc.jhtml"))
        records.extend(fetch_ggzy_list(fetcher, "3547", "政府采购", "采购公告", "采购公告", "jyxxzc.jhtml"))
        print("XZ GGZY candidates", len(records))
        seen_title = set()
        for i, rec in enumerate(records, 1):
            if rec["day"] and not (SCAN_START <= rec["day"] <= SCAN_END):
                continue
            if not keep_title(rec["title"]):
                continue
            detail = fetch_ggzy_detail(fetcher, rec)
            item = make_item(
                site=SITE_GGZY,
                source_label=rec["source_label"],
                region=REGION,
                business=rec["business"],
                info_type=rec["info_type"],
                title=rec["title"],
                url=rec["url"],
                detail=detail or "",
                published_at=rec["day"],
                platform=SITE_GGZY,
            )
            if item:
                items.append(item)
                seen_title.add(re.sub(r"\s+", "", item["title"]))
            if i % 20 == 0:
                print("XZ GGZY detail", i, "/", len(records), "kept", len(items))
    except StopCrawl as e:
        stop_reason = e.reason
        notes.append("交易平台：" + e.reason)
        print("XZ GGZY STOP", stop_reason)

    # Procurement site is independent; failure should not wipe GGZY results.
    try:
        status, raw, text = fetcher.request(CCGP, headers={"Accept": "text/html"})
        if status != 200:
            raise StopCrawl("西藏采购网首页 HTTP %s" % status)
        ccgp_records = fetch_ccgp_list(fetcher)
        print("XZ CCGP candidates", len(ccgp_records))
        kept_before = len(items)
        seen_title = {re.sub(r"\s+", "", x["title"]) for x in items}
        for i, rec in enumerate(ccgp_records, 1):
            if rec["day"] and not (SCAN_START <= rec["day"] <= SCAN_END):
                continue
            if not keep_title(rec["title"]):
                continue
            key = re.sub(r"\s+", "", rec["title"])
            if key in seen_title:
                continue
            detail = fetch_ccgp_detail(fetcher, rec)
            item = make_item(
                site=SITE_CCGP,
                source_label="采购公告",
                region=REGION,
                business="政府采购",
                info_type="采购公告",
                title=rec["title"],
                url=rec["url"],
                detail=detail or rec.get("snippet") or "",
                published_at=rec["day"],
                platform=SITE_CCGP,
            )
            if item:
                items.append(item)
                seen_title.add(key)
            if i % 20 == 0:
                print("XZ CCGP detail", i, "/", len(ccgp_records), "kept", len(items))
        notes.append("采购网新增 %d 条" % (len(items) - kept_before))
    except StopCrawl as e:
        notes.append("采购网停止：" + e.reason)
        print("XZ CCGP STOP", e.reason)
        if stop_reason == "无" and not items:
            stop_reason = e.reason
        elif items and stop_reason == "无":
            notes.append("交易平台已采集，采购网未完成")

    if items and stop_reason != "无" and "HTTP 403" not in stop_reason and "HTTP 405" not in stop_reason and "HTTP 429" not in stop_reason and "验证码" not in stop_reason and "登录" not in stop_reason:
        notes.append("交易平台中断后已保留已采集条目：" + stop_reason)
        if "超时" in stop_reason or "timed out" in stop_reason or "请求失败" in stop_reason:
            stop_reason = "无"

    report = write_outputs(
        OUT,
        REPORT,
        SITE_GGZY + " / " + SITE_CCGP,
        items,
        GGZY + " ； " + CCGP,
        stop_reason if items or stop_reason != "无" else "无",
        extra={"notes": notes, "ggzy": GGZY, "ccgp": CCGP},
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
