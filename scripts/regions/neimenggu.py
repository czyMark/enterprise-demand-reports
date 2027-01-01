# -*- coding: utf-8 -*-
"""Collect Inner Mongolia demand notices from official public GGZY pages."""

import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html as htmlmod
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

BASE = "https://ggzyjy.nmg.gov.cn"
ROOT = r"D:\Works\16-中船航海\国内企业热门需求"
CACHE = os.path.join(ROOT, "cache", "neimenggu")
OUT = os.path.join(ROOT, "data", "extra_neimenggu.json")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
START = SCAN_START
END = SCAN_END
START_DT = START + " 00:00:00"
END_DT = END + " 23:59:59"
WEEK_START = SCAN_WEEK_START
PAGE_SIZE = 50
DELAY = 1.1
STOP_CODES = {403, 405, 429}

CATEGORIES = [
    ("工程建设", "招标公告", "招标公告"),
    ("政府采购", "采购/资格预审公告", "采购公告"),
    ("非依法必招项目", "招标公告", "招标公告"),
    ("电力交易", "招标公告", "招标公告"),
    ("国资交易", "国企采购公告", "采购公告"),
]

DROP_WORDS = [
    "中标",
    "成交",
    "结果",
    "变更",
    "更正",
    "废标",
    "流标",
    "终止",
    "答疑",
    "澄清",
]

WORK_HINTS = [
    "招标范围",
    "采购需求",
    "项目概况",
    "建设内容",
    "服务内容",
    "采购内容",
    "招标内容",
    "工作内容",
    "项目内容",
    "建设规模",
    "工程规模",
    "需求概况",
    "项目基本情况",
    "简要规格",
    "服务要求",
    "采购清单",
    "磋商内容",
    "谈判内容",
    "询价内容",
    "工程概况",
    "招标规模",
    "标段划分",
    "项目名称",
    "采购项目",
]

LOGIN_HINTS = ["请登录", "用户登录", "登录后查看", "统一身份认证"]
CAPTCHA_HINTS = ["验证码", "滑动验证", "人机验证", "captcha", "verifycode"]

os.makedirs(os.path.join(CACHE, "lists"), exist_ok=True)
os.makedirs(os.path.join(CACHE, "details"), exist_ok=True)

STATE = {
    "last": 0.0,
    "stop_reason": "",
    "requests": 0,
}


def log(msg):
    line = "%s %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(os.path.join(CACHE, "crawl.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def save_progress(obj):
    path = os.path.join(CACHE, "progress.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def wait():
    gap = DELAY - (time.time() - STATE["last"])
    if gap > 0:
        time.sleep(gap)


def looks_blocked(text):
    low = (text or "").lower()
    for h in CAPTCHA_HINTS:
        if h.lower() in low:
            return "验证码"
    for h in LOGIN_HINTS:
        if h in (text or ""):
            return "登录墙"
    return ""


def fetch(url, referer, dest=None, expect_json=False):
    wait()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Referer": referer,
            "Accept": "application/json,text/html,*/*",
        },
    )
    STATE["requests"] += 1
    code = 0
    body = b""
    err = ""
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            code = resp.getcode()
            body = resp.read()
    except urllib.error.HTTPError as e:
        code = e.code
        body = e.read() if e.fp else b""
        err = "HTTP %s" % e.code
    except Exception as e:
        code = 0
        err = str(e)
    STATE["last"] = time.time()

    if dest:
        with open(dest, "wb") as f:
            f.write(body or b"")

    if code in STOP_CODES:
        STATE["stop_reason"] = "遇到 HTTP %s，立即停止：%s" % (code, url)
        raise SystemExit(STATE["stop_reason"])

    text = ""
    try:
        text = (body or b"").decode("utf-8", "ignore")
    except Exception:
        text = ""

    # Successful public JSON notice bodies often say "请登录交易系统下载文件".
    # That is announcement text, not a login wall. Only inspect HTML/error pages.
    htmlish = (not expect_json) or text.lstrip().startswith("<") or code != 200
    if htmlish:
        blocked = looks_blocked(text[:8000])
        if blocked:
            STATE["stop_reason"] = "遇到%s，立即停止：%s" % (blocked, url)
            raise SystemExit(STATE["stop_reason"])

    # 502/504 HTML from nginx is a gateway error, not a login wall.
    if expect_json and text.lstrip().startswith("<") and code in (200, 0):
        blocked = looks_blocked(text[:8000])
        if blocked:
            STATE["stop_reason"] = "遇到%s，立即停止：%s" % (blocked, url)
            raise SystemExit(STATE["stop_reason"])
        STATE["stop_reason"] = "列表/详情接口返回 HTML，疑似拦截或登录墙，立即停止：%s" % url
        raise SystemExit(STATE["stop_reason"])

    return code, body, err, text


def fetch_retry(url, referer, dest=None, expect_json=False, retries=2):
    last = (0, b"", "", "")
    for i in range(retries + 1):
        last = fetch(url, referer, dest=dest, expect_json=expect_json)
        code, body, err, text = last
        if code == 200 and body:
            return last
        if code in STOP_CODES:
            return last
        log("retry %s/%s code=%s err=%s url=%s" % (i + 1, retries, code, err, url))
        time.sleep(DELAY)
    return last


def strip_html(raw):
    s = raw or ""
    s = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", s)
    s = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", s)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</p>", "\n", s)
    s = re.sub(r"(?i)</div>", "\n", s)
    s = re.sub(r"(?i)</tr>", "\n", s)
    s = re.sub(r"(?i)</h[1-6]>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = htmlmod.unescape(s)
    s = s.replace("\xa0", " ").replace("\u3000", " ")
    s = re.sub(r"#noticeArea[^{]*\{[^}]*\}", " ", s)
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    s = re.sub(r" *\n *", "\n", s)
    return s.strip()


def should_drop(title, nature):
    blob = "%s %s" % (title or "", nature or "")
    for w in DROP_WORDS:
        if w in blob:
            return True
    return False


def in_range(day):
    return bool(day) and START <= day <= END


def pick_date(s):
    m = re.search(r"(20\d{2}-\d{2}-\d{2})", s or "")
    return m.group(1) if m else ""


def first_match(text, patterns):
    for p in patterns:
        m = re.search(p, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,。；; ")
            if val and val not in ("/", "-", "无", "详见招标文件", "详见采购文件"):
                return val[:80]
    return ""


def extract_buyer(text):
    return first_match(
        text,
        [
            r"招标人为\s*([^\n，。；;]{2,60})",
            r"招标人[:：]\s*([^\n，。；;]{2,60})",
            r"采购人名称[:：]\s*([^\n，。；;]{2,60})",
            r"采购人信息[\s\S]{0,20}?名\s*称[:：]\s*([^\n]{2,60})",
            r"采购人[:：]\s*([^\n，。；;]{2,60})",
            r"采购单位[:：]\s*([^\n，。；;]{2,60})",
            r"名\s*称[:：]\s*([^\n]{2,60})",
        ],
    )


def extract_place(text):
    return first_match(
        text,
        [
            r"建设地点[:：]\s*([^\n]{2,80})",
            r"项目地点[:：]\s*([^\n]{2,80})",
            r"服务地点[:：]\s*([^\n]{2,80})",
            r"交货地点[:：]\s*([^\n]{2,80})",
            r"实施地点[:：]\s*([^\n]{2,80})",
            r"项目实施地点[:：]\s*([^\n]{2,80})",
        ],
    )


def extract_budget(text):
    return first_match(
        text,
        [
            r"预算金额[:：]\s*([^\n]{1,40})",
            r"采购预算[:：]\s*([^\n]{1,40})",
            r"最高限价[:：]\s*([^\n]{1,40})",
            r"项目计划投资[:：]\s*([^\n]{1,40})",
            r"合同估算价（万元）\s*([0-9.]+)",
            r"合同估算价[:：]\s*([^\n]{1,40})",
            r"投资额[:：]\s*([^\n]{1,40})",
            r"招标控制价[:：]\s*([^\n]{1,40})",
        ],
    )


def has_work(text):
    if not text or len(text) < 80:
        return False
    hits = sum(1 for h in WORK_HINTS if h in text)
    if hits >= 1:
        return True
    return len(text) >= 220


def summary_of(text):
    t = re.sub(r"\s+", " ", text).strip()
    for key in ["招标范围", "采购需求", "项目概况", "建设内容", "服务内容", "采购内容", "招标内容"]:
        i = t.find(key)
        if i >= 0:
            return t[i : i + 220]
    return t[:220]


def detail_url(transaction, key):
    if transaction == "工程建设":
        return BASE + "/jyxx/index_24.html?id=" + urllib.parse.quote(key)
    return BASE + "/jyxx/index_39.html?id=" + urllib.parse.quote(key)


def list_url(transaction, notice_type, page):
    q = {
        "noticeName": "",
        "projectCode": "",
        "bidSectionCodes": "",
        "pageSize": PAGE_SIZE,
        "pageNum": page,
        "noticeTypeName": notice_type,
        "platformCode": "",
        "regionCode": "",
        "startTime": START_DT,
        "endTime": END_DT,
        "transactionTypeName": transaction,
        "industriesTypeName": "",
    }
    return BASE + "/trssearch/openSearch/searchPublishResource?" + urllib.parse.urlencode(q)


def collect_lists():
    items = []
    seen = set()
    referer = BASE + "/jyxx/jyxxss/"
    for transaction, notice_type, info_type in CATEGORIES:
        page = 1
        total = None
        while True:
            fname = "list_%s_%s_%03d.json" % (
                transaction,
                notice_type.replace("/", "_"),
                page,
            )
            dest = os.path.join(CACHE, "lists", fname)
            url = list_url(transaction, notice_type, page)
            if os.path.exists(dest) and os.path.getsize(dest) > 20:
                raw = open(dest, "rb").read()
                code = 200
                text = raw.decode("utf-8", "ignore")
            else:
                code, raw, err, text = fetch_retry(url, referer, dest=dest, expect_json=True)
                if code != 200:
                    STATE["stop_reason"] = "列表请求失败 HTTP %s %s %s" % (code, err, url)
                    raise SystemExit(STATE["stop_reason"])
            data = json.loads(text)
            if data.get("state") not in (200, "200"):
                STATE["stop_reason"] = "列表接口返回异常 state=%s %s" % (data.get("state"), url)
                raise SystemExit(STATE["stop_reason"])
            payload = data.get("data") or {}
            rows = payload.get("data") or []
            total = payload.get("total") or 0
            log("list %s %s page=%s got=%s total=%s" % (transaction, notice_type, page, len(rows), total))
            for row in rows:
                key = row.get("sourceDataKey") or ""
                if not key or key in seen:
                    continue
                seen.add(key)
                day = pick_date(row.get("noticeSendTime") or row.get("docpubtime") or "")
                title = row.get("noticeName") or ""
                nature = row.get("noticeNatureName") or ""
                if not in_range(day):
                    continue
                if should_drop(title, nature):
                    continue
                items.append(
                    {
                        "sourceDataKey": key,
                        "title": title,
                        "published_at": day,
                        "transaction": transaction,
                        "notice_type": notice_type,
                        "info_type": info_type,
                        "platform": row.get("platformName") or row.get("dataSourceName") or "",
                        "regionName": row.get("regionName") or "",
                        "nature": nature,
                    }
                )
            if not rows:
                break
            if page * PAGE_SIZE >= int(total):
                break
            page += 1
            if page > 80:
                break
    path = os.path.join(CACHE, "candidates.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    log("candidates after list filter: %s" % len(items))
    return items


def load_detail(key):
    dest = os.path.join(CACHE, "details", key.replace("/", "_") + ".json")
    url = BASE + "/trssearch/openSearch/getPublishResourceDealContent?" + urllib.parse.urlencode(
        {"sourceDataKey": key}
    )
    referer = BASE + "/jyxx/"
    cached_ok = False
    if os.path.exists(dest) and os.path.getsize(dest) > 20:
        text = open(dest, encoding="utf-8", errors="ignore").read()
        if text.lstrip().startswith("{"):
            cached_ok = True
            code = 200
        else:
            os.remove(dest)
    if not cached_ok:
        code, raw, err, text = fetch_retry(url, referer, dest=dest, expect_json=True)
        if code != 200 or not (text or "").lstrip().startswith("{"):
            log("detail fail key=%s code=%s err=%s" % (key, code, err))
            if dest and os.path.exists(dest):
                try:
                    os.remove(dest)
                except OSError:
                    pass
            return None
    try:
        data = json.loads(text)
    except Exception:
        log("detail json fail key=%s" % key)
        return None
    if data.get("state") not in (200, "200"):
        log("detail state fail key=%s state=%s" % (key, data.get("state")))
        return None
    return (data.get("data") or {}).get("dealContent") or {}


def build_item(cand, dc):
    title = dc.get("noticeName") or cand["title"]
    nature = dc.get("noticeNatureName") or cand.get("nature") or ""
    if should_drop(title, nature):
        return None
    day = pick_date(dc.get("noticeSendTime") or dc.get("docpubtime") or cand["published_at"])
    if not in_range(day):
        return None
    text = strip_html(dc.get("noticeContent") or "")
    if not has_work(text):
        return None
    detail = text[:1800]
    url = detail_url(cand["transaction"], cand["sourceDataKey"])
    buyer = extract_buyer(text)
    place = extract_place(text) or cand.get("regionName") or ""
    budget = extract_budget(text)
    platform = (
        dc.get("dataSourceName")
        or dc.get("platformName")
        or cand.get("platform")
        or "内蒙古自治区公共资源交易网"
    )
    return {
        "site": "内蒙古自治区公共资源交易网",
        "source_label": cand["transaction"],
        "region": "内蒙古自治区",
        "business": cand["transaction"],
        "info_type": cand["info_type"],
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": summary_of(text),
        "detail": detail,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": platform,
        "published_at": day,
    }


def write_output(items, stop_reason):
    items = sorted(items, key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "内蒙古自治区公共资源交易网",
        "official_url": "https://ggzyjy.nmg.gov.cn/",
        "list_url": "https://ggzyjy.nmg.gov.cn/jyxx/jyxxss/",
        "date_range": [START, END],
        "total": len(items),
        "stop_reason": stop_reason,
        "items": items,
    }
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, OUT)


def main():
    log("start crawl Inner Mongolia")
    kept = []
    stop_reason = "采集完成，未遇到 403/405/429/验证码/登录墙/签名接口"
    try:
        cands = collect_lists()
        save_progress({"phase": "details", "candidates": len(cands), "done": 0, "kept": 0})
        for i, cand in enumerate(cands, 1):
            dc = load_detail(cand["sourceDataKey"])
            if dc:
                item = build_item(cand, dc)
                if item:
                    kept.append(item)
            if i % 20 == 0 or i == len(cands):
                save_progress(
                    {
                        "phase": "details",
                        "candidates": len(cands),
                        "done": i,
                        "kept": len(kept),
                    }
                )
                write_output(kept, "采集进行中")
                log("details %s/%s kept=%s" % (i, len(cands), len(kept)))
    except SystemExit as e:
        stop_reason = str(e) or STATE["stop_reason"] or "stopped"
        log("STOP %s" % stop_reason)
        write_output(kept, stop_reason)
        return 2
    except Exception:
        stop_reason = "采集异常：%s" % traceback.format_exc().splitlines()[-1]
        log(traceback.format_exc())
        write_output(kept, stop_reason)
        return 1
    write_output(kept, stop_reason)
    week = sum(1 for x in kept if x["published_at"] >= WEEK_START)
    log("done total=%s week=%s requests=%s" % (len(kept), week, STATE["requests"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
