# -*- coding: utf-8 -*-
"""Read-only crawler for Tianjin official public notice pages."""
from __future__ import print_function


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html as html_lib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

ROOT = r"D:\Works\16-中船航海\国内企业热门需求"
CACHE = os.path.join(ROOT, "cache", "tianjin")
LIST_DIR = os.path.join(CACHE, "lists")
DETAIL_DIR = os.path.join(CACHE, "details")
OUT_PATH = os.path.join(ROOT, "data", "extra_tianjin.json")
LOG_PATH = os.path.join(CACHE, "crawl.log")
PROGRESS_PATH = os.path.join(CACHE, "progress.json")

BASE = "https://ggzy.zwfwb.tj.gov.cn"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DELAY = 1.15
DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START  # Monday of the week containing 2027-01-01

CHANNELS = [
    {
        "channel_id": "82322",
        "source_label": "工程建设",
        "business": "工程建设",
        "info_type": "招标公告",
        "detail_prefix": "/jyxxzbgg/",
        "referer": BASE + "/jyxxgcjs.jhtml",
        "list_key": "gcjs",
    },
    {
        "channel_id": "82317",
        "source_label": "政府采购",
        "business": "政府采购",
        "info_type": "采购公告",
        "detail_prefix": "/jyxxcggg/",
        "referer": BASE + "/jyxxzfcg.jhtml",
        "list_key": "zfcg",
    },
]

DROP_RE = re.compile(
    r"中标|成交|结果公告|结果公示|评标结果|定标结果|变更公告|变更公示|"
    r"更正公告|更正公示|废标|流标|终止公告|终止公示|答疑|澄清|"
    r"失败公告|失败公示|合同公告|合同公示|验收公告|验收公示|"
    r"候选人|单一来源|需求征集|征求意见|采购意向"
)
KEEP_RE = re.compile(
    r"招标公告|资格预审公告|采购公告|公开招标|邀请招标|"
    r"竞争性磋商|竞争性谈判|询价"
)
WORK_RE = re.compile(
    r"招标范围|项目概况|采购需求|建设内容|采购内容|工作内容|"
    r"项目内容|招标内容|服务内容|工程概况|建设规模|采购项目|"
    r"实施内容|服务范围|施工内容|标段划分"
)
STOP_STATUSES = {403, 405, 429}
CAPTCHA_RE = re.compile(r"验证码|人机验证|captcha|滑动验证|请完成安全验证", re.I)
LOGIN_WALL_RE = re.compile(r"请先登录|用户登录后|登录后查看|会话已过期")
SIGN_RE = re.compile(r"签名无效|signature|sign校验|非法请求.*sign", re.I)

CTX = ssl.create_default_context()
LAST_REQ = 0.0
STOP_REASON = ""


class StopCrawl(Exception):
    def __init__(self, reason):
        super(StopCrawl, self).__init__(reason)
        self.reason = reason


class TextExtractor(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self)
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag in ("p", "div", "tr", "li"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)

    def text(self):
        raw = "".join(self.parts)
        raw = html_lib.unescape(raw)
        raw = raw.replace("\xa0", " ")
        raw = re.sub(r"[ \t\r\f\v]+", " ", raw)
        raw = re.sub(r"\n[ \t]+", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    line = "[%s] %s" % (now_str(), msg)
    print(line)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def save_progress(data):
    with open(PROGRESS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def wait_slot():
    global LAST_REQ
    elapsed = time.time() - LAST_REQ
    if LAST_REQ and elapsed < DELAY:
        time.sleep(DELAY - elapsed)


def inspect_blockers(status, body, url):
    text = body if isinstance(body, str) else body.decode("utf-8", "ignore")
    if status in STOP_STATUSES:
        raise StopCrawl("HTTP %s at %s" % (status, url))
    if CAPTCHA_RE.search(text[:4000]) and "detail-body" not in text and "channelListBody" not in text:
        if "验证码" in text or "captcha" in text.lower():
            raise StopCrawl("验证码/人机验证 at %s" % url)
    if LOGIN_WALL_RE.search(text[:4000]) and "detail-title" not in text and '"content"' not in text:
        raise StopCrawl("登录墙 at %s" % url)
    if SIGN_RE.search(text[:2000]) and '"content"' not in text:
        raise StopCrawl("签名接口/校验失败 at %s" % url)


def request(url, data=None, headers=None, timeout=50, retries=3):
    global LAST_REQ
    hdrs = {
        "User-Agent": UA,
        "Accept": "text/html,application/json,application/xhtml+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    if headers:
        hdrs.update(headers)
    last_err = None
    for attempt in range(1, retries + 1):
        wait_slot()
        req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as resp:
                LAST_REQ = time.time()
                status = getattr(resp, "status", 200)
                body = resp.read()
                inspect_blockers(status, body, url)
                return status, body
        except urllib.error.HTTPError as e:
            LAST_REQ = time.time()
            body = e.read() if hasattr(e, "read") else b""
            inspect_blockers(e.code, body, url)
            last_err = e
            if e.code >= 500 and attempt < retries:
                log("HTTP %s retry %s %s" % (e.code, attempt, url))
                time.sleep(2)
                continue
            if e.code in STOP_STATUSES:
                raise StopCrawl("HTTP %s at %s" % (e.code, url))
            raise urllib.error.HTTPError(url, e.code, "HTTP %s" % e.code, e.headers, None)
        except StopCrawl:
            raise
        except Exception as e:
            LAST_REQ = time.time()
            last_err = e
            log("request error attempt %s %s :: %s" % (attempt, url, e))
            if attempt < retries:
                time.sleep(2.5)
                continue
            raise
    raise last_err


def ts_to_date(release_time):
    ts = int(release_time)
    if ts < 10**12:
        ts *= 1000
    dt = datetime.fromtimestamp(ts / 1000.0)
    return dt.strftime("%Y-%m-%d")


def in_range(day):
    return DATE_START <= day <= DATE_END


def keep_title(title):
    if not title:
        return False
    if DROP_RE.search(title):
        return False
    return bool(KEEP_RE.search(title))


def html_to_text(fragment):
    parser = TextExtractor()
    try:
        parser.feed(fragment)
        parser.close()
    except Exception:
        text = re.sub(r"<script[\s\S]*?</script>", " ", fragment, flags=re.I)
        text = re.sub(r"<style[\s\S]*?</style>", " ", text, flags=re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        return html_lib.unescape(re.sub(r"\s+", " ", text)).strip()
    return parser.text()


def first_match(patterns, text):
    for pat in patterns:
        m = re.search(pat, text, re.S)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:;；,，。")
            if val and val not in ("/", "-", "无", "详见招标文件"):
                return val[:200]
    return ""


def extract_summary(detail):
    for key in ("采购需求", "招标范围", "建设内容", "项目概况", "工程概况", "采购内容", "服务内容", "招标内容"):
        idx = detail.find(key)
        if idx >= 0:
            snippet = detail[idx: idx + 280].strip()
            return snippet
    return detail[:240].strip()


def parse_detail(html, meta):
    title_m = re.search(r'<h1 class="detail-title">(.*?)</h1>', html, re.S)
    title = html_to_text(title_m.group(1)) if title_m else meta["title"]
    date_m = re.search(r"发布时间：\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", html)
    published = date_m.group(1) if date_m else ts_to_date(meta["releaseTime"])
    source_m = re.search(r"来源：\s*([^<\s]+)", html)
    source_place = source_m.group(1).strip() if source_m else ""

    body_m = re.search(r'<div class="detail-body">(.*?)</div>\s*</div>\s*<script', html, re.S)
    if not body_m:
        body_m = re.search(r'<div class="detail-body">(.*)</div>\s*</div>', html, re.S)
    body_html = body_m.group(1) if body_m else html
    detail = html_to_text(body_html)
    detail = re.sub(r"浏览次数：\s*次", "", detail)
    if len(detail) > 1800:
        detail = detail[:1800]

    buyer = first_match(
        [
            r"采购人信息.{0,40}名称[：:]\s*([^\n]{2,80})",
            r"招标人[：:]\s*([^\n]{2,80})",
            r"采购人[：:]\s*([^\n]{2,80})",
            r"名\s*称[：:]\s*([^\n]{2,80})",
        ],
        detail,
    )
    place = first_match(
        [
            r"工程建设地点[：:]\s*([^\n]{2,120})",
            r"建设地点[：:]\s*([^\n]{2,120})",
            r"项目地点[：:]\s*([^\n]{2,120})",
            r"服务地点[：:]\s*([^\n]{2,120})",
            r"交货地点[：:]\s*([^\n]{2,120})",
            r"采购人信息.{0,80}地址[：:]\s*([^\n]{2,120})",
        ],
        detail,
    )
    if not place and source_place:
        place = source_place
    budget = first_match(
        [
            r"预算金额[：:]\s*([^\n]{1,40})",
            r"最高限价[：:]\s*([^\n]{1,40})",
            r"标段投资额\s*([0-9.]+ ?万?元)",
            r"项目总投资为\s*([0-9.]+ ?万?元)",
            r"建设资金为\s*([0-9.]+ ?万?元)",
            r"合同估算价[：:]\s*([^\n]{1,40})",
        ],
        detail,
    )

    public_url = BASE + meta["detail_prefix"] + str(meta["id"]) + ".jhtml"
    item = {
        "site": "天津市公共资源交易平台",
        "source_label": meta["source_label"],
        "region": "天津市",
        "business": meta["business"],
        "info_type": meta["info_type"],
        "title": title or meta["title"],
        "url": public_url,
        "detail_url": public_url,
        "summary": extract_summary(detail),
        "detail": detail,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": "天津市公共资源交易平台",
        "published_at": published,
    }
    return item


def fetch_channel_lists(ch):
    items = []
    page = 1
    total = None
    while True:
        cache_file = os.path.join(LIST_DIR, "%s_%s_p%03d.json" % (ch["list_key"], DATE_START.replace("-", "") + "_" + DATE_END.replace("-", ""), page))
        if os.path.exists(cache_file) and os.path.getsize(cache_file) > 20:
            with open(cache_file, "r", encoding="utf-8") as f:
                payload = json.load(f)
            log("list cache %s p%s" % (ch["list_key"], page))
        else:
            body = {
                "pageNo": page,
                "count": 10,
                "orderBy": "27",
                "isNew": True,
                "title": "",
                "projectType": "",
                "areaNo": "",
                "inDate": "",
                "tenderProjectCode": "",
                "channelIds": [ch["channel_id"]],
                "timeBegin": DATE_START,
                "timeEnd": DATE_END,
            }
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            status, resp = request(
                BASE + "/content/pageContent",
                data=raw,
                headers={
                    "Content-Type": "application/json;charset=UTF-8",
                    "Referer": ch["referer"],
                    "Origin": BASE,
                },
            )
            text = resp.decode("utf-8", "ignore")
            if status != 200:
                raise StopCrawl("list HTTP %s channel %s page %s" % (status, ch["channel_id"], page))
            try:
                payload = json.loads(text)
            except Exception:
                raise StopCrawl("list not json channel %s page %s" % (ch["channel_id"], page))
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            log("list fetched %s p%s total=%s n=%s" % (ch["list_key"], page, payload.get("totalElements"), len(payload.get("content") or [])))
        total = int(payload.get("totalElements") or 0)
        content = payload.get("content") or []
        if not content:
            break
        for row in content:
            day = ts_to_date(row.get("releaseTime") or 0)
            items.append(
                {
                    "id": row.get("id"),
                    "title": row.get("title") or "",
                    "releaseTime": row.get("releaseTime"),
                    "published_guess": day,
                    "api_url": row.get("url") or "",
                    "source_label": ch["source_label"],
                    "business": ch["business"],
                    "info_type": ch["info_type"],
                    "detail_prefix": ch["detail_prefix"],
                    "channel_id": ch["channel_id"],
                }
            )
        if page * 10 >= total:
            break
        page += 1
        if page > 200:
            break
    return items, total


def fetch_detail_html(meta):
    nid = str(meta["id"])
    cache_file = os.path.join(DETAIL_DIR, nid + ".html")
    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 500:
        with open(cache_file, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    url = BASE + meta["detail_prefix"] + nid + ".jhtml"
    status, body = request(url, headers={"Referer": BASE + meta["detail_prefix"].rstrip("/") + ".jhtml"})
    html = body.decode("utf-8", "ignore")
    if "detail-title" not in html and "detail-body" not in html:
        # fallback to list API url
        alt = meta.get("api_url") or ""
        if alt:
            if alt.startswith("/"):
                alt = BASE + alt
            status, body = request(alt, headers={"Referer": url})
            html = body.decode("utf-8", "ignore")
    with open(cache_file, "w", encoding="utf-8") as f:
        f.write(html)
    return html


def write_output(items, stop_reason):
    payload = {
        "scanned_at": now_str(),
        "source": "天津市公共资源交易平台",
        "total": len(items),
        "items": items,
    }
    if stop_reason:
        payload["stop_reason"] = stop_reason
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def main():
    os.makedirs(LIST_DIR, exist_ok=True)
    os.makedirs(DETAIL_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    stop_reason = ""
    collected = []
    stats = {
        "list_gcjs": 0,
        "list_zfcg": 0,
        "kept_titles": 0,
        "dropped_titles": 0,
        "details_ok": 0,
        "details_skip": 0,
        "week": 0,
    }
    try:
        all_rows = []
        for ch in CHANNELS:
            rows, total = fetch_channel_lists(ch)
            stats["list_" + ch["list_key"]] = total
            all_rows.extend(rows)
            save_progress({"stage": "listed", "channel": ch["list_key"], "total": total, "rows": len(all_rows)})

        # unique by id
        seen = set()
        uniq = []
        for row in all_rows:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            uniq.append(row)

        candidates = []
        for row in uniq:
            if not in_range(row["published_guess"]):
                stats["dropped_titles"] += 1
                continue
            if keep_title(row["title"]):
                candidates.append(row)
                stats["kept_titles"] += 1
            else:
                stats["dropped_titles"] += 1
        log("candidates after title filter: %s / listed unique %s" % (len(candidates), len(uniq)))

        for i, row in enumerate(candidates, 1):
            try:
                html = fetch_detail_html(row)
            except urllib.error.HTTPError as e:
                stats["details_skip"] += 1
                log("skip detail HTTP %s id=%s" % (e.code, row["id"]))
                continue
            if CAPTCHA_RE.search(html[:3000]) and "detail-body" not in html:
                raise StopCrawl("详情页出现验证码 id=%s" % row["id"])
            item = parse_detail(html, row)
            if not in_range(item["published_at"]):
                stats["details_skip"] += 1
                log("skip date %s %s" % (item["published_at"], item["title"][:40]))
                continue
            if DROP_RE.search(item["title"]):
                stats["details_skip"] += 1
                continue
            if not item["detail"] or len(item["detail"]) < 80 or not WORK_RE.search(item["detail"]):
                stats["details_skip"] += 1
                log("skip no work content id=%s %s" % (row["id"], item["title"][:50]))
                continue
            collected.append(item)
            stats["details_ok"] += 1
            if i % 10 == 0 or i == len(candidates):
                log("details %s/%s kept=%s" % (i, len(candidates), len(collected)))
                save_progress({"stage": "details", "i": i, "n": len(candidates), "kept": len(collected)})
                write_output(collected, "")
    except StopCrawl as e:
        stop_reason = e.reason
        log("STOP: " + stop_reason)
    except Exception as e:
        stop_reason = "采集异常: %s" % e
        log("ERROR: " + stop_reason)

    collected.sort(key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    week_n = sum(1 for x in collected if WEEK_START <= (x.get("published_at") or "") <= DATE_END)
    stats["week"] = week_n
    write_output(collected, stop_reason)
    save_progress({"stage": "done", "stats": stats, "stop_reason": stop_reason, "total": len(collected)})
    log("DONE total=%s week=%s stop=%s stats=%s" % (len(collected), week_n, stop_reason or "completed", json.dumps(stats, ensure_ascii=False)))
    print(json.dumps({"total": len(collected), "week": week_n, "stop_reason": stop_reason, "stats": stats, "samples": [x["title"] for x in collected[:3]]}, ensure_ascii=False))
    return 0 if not stop_reason else 2


if __name__ == "__main__":
    sys.exit(main())
