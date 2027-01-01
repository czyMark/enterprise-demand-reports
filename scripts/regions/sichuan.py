# -*- coding: utf-8 -*-
"""Collect public demand notices from Sichuan GGZY official site."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "sichuan"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_sichuan.json"
STOP_FILE = CACHE / "stop_reason.txt"

SITE = "四川省公共资源交易信息网"
PLATFORM = "四川省公共资源交易信息网"
LIST_URL = "https://ggzyjy.sc.gov.cn/inteligentsearch/rest/esinteligentsearch/getFullTextDataNew"
BASE = "https://ggzyjy.sc.gov.cn"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DELAY = 1.15
START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START
PAGE_SIZE = 50

CATEGORIES = [
    {
        "code": "002001001",
        "source_label": "工程建设",
        "business": "工程建设",
        "info_type": "招标公告",
    },
    {
        "code": "002002001",
        "source_label": "政府采购",
        "business": "政府采购",
        "info_type": "采购公告",
    },
]

DROP_RE = re.compile(
    r"(中标(结果)?(公告|公示)|成交(公告|公示|结果)|结果(公告|公示)|"
    r"更正公告|变更公告|废标|流标|终止(公告|公示)|答疑|澄清公告|补遗)"
)
WORK_HINTS = (
    "招标范围",
    "采购需求",
    "项目概况",
    "建设规模",
    "采购内容",
    "服务内容",
    "工作内容",
    "招标内容",
    "项目内容",
    "建设内容",
    "采购项目",
    "简要规格",
    "标的名称",
    "数量",
    "施工",
    "服务",
    "货物",
)

_last_request = 0.0
STOP = None


class StopCollect(Exception):
    pass


def now_stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def throttle() -> None:
    global _last_request
    wait = DELAY - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.time()


def looks_blocked(text: str) -> str | None:
    sample = (text or "")[:2500]
    low = sample.lower()
    challenge = ("newsText" not in text) and ("records" not in text) and ('"result"' not in text)
    if challenge and ("验证码" in sample or "captcha" in low or "verifycode" in low):
        return "验证码"
    if challenge and ("请登录" in sample or "登录后访问" in sample or "未登录" in sample):
        return "登录墙"
    if challenge and "签名" in sample and ("无效" in sample or "失败" in sample or "校验" in sample):
        return "签名接口"
    return None


def request(url: str, data: bytes | None = None, headers: dict | None = None, method: str = "GET") -> tuple[int, bytes, str]:
    global STOP
    throttle()
    hdrs = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Referer": BASE + "/",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            body = resp.read()
            status = resp.status
            final = resp.geturl()
    except urllib.error.HTTPError as e:
        body = e.read() if e.fp else b""
        status = e.code
        final = url
        if status in (403, 405, 429):
            STOP = f"HTTP {status} {url}"
            raise StopCollect(STOP)
        text = body.decode("utf-8", "replace")
        reason = looks_blocked(text)
        if reason:
            STOP = f"{reason} HTTP {status} {url}"
            raise StopCollect(STOP)
        raise
    except urllib.error.URLError as e:
        STOP = f"网络错误 {url}: {e}"
        raise StopCollect(STOP)
    text = body.decode("utf-8", "replace")
    if status in (403, 405, 429):
        STOP = f"HTTP {status} {url}"
        raise StopCollect(STOP)
    reason = looks_blocked(text)
    if reason and ("login" in final.lower() or "验证码" in text[:2000] or reason == "验证码"):
        STOP = f"{reason} {url}"
        raise StopCollect(STOP)
    return status, body, final


def list_payload(category: str, pn: int) -> dict:
    return {
        "token": "",
        "pn": pn,
        "rn": PAGE_SIZE,
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "",
        "cnum": "",
        "sort": '{"ordernum":"0","webdate":"0"}',
        "ssort": "",
        "cl": 10000,
        "terminal": "",
        "condition": [
            {
                "fieldName": "categorynum",
                "equal": category,
                "notEqual": None,
                "equalList": None,
                "notEqualList": None,
                "isLike": True,
                "likeType": 2,
            }
        ],
        "time": [
            {
                "fieldName": "webdate",
                "startTime": f"{START} 00:00:00",
                "endTime": f"{END} 23:59:59",
            }
        ],
        "highlights": "",
        "statistics": None,
        "unionCondition": None,
        "accuracy": "",
        "noParticiple": "1",
        "searchRange": None,
        "noWd": True,
    }


def fetch_list_page(category: str, page: int) -> dict:
    path = LIST_DIR / category / f"{page:04d}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 20:
        return json.loads(path.read_text(encoding="utf-8"))
    payload = json.dumps(list_payload(category, page * PAGE_SIZE), ensure_ascii=False).encode("utf-8")
    status, body, _ = request(
        LIST_URL,
        data=payload,
        method="POST",
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/json;charset=UTF-8",
            "Origin": BASE,
            "Referer": BASE + "/jyxx/002001/transactionInfo.html",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    text = body.decode("utf-8", "replace")
    if not text.strip().startswith("{"):
        raise StopCollect(f"列表非JSON {category} p{page}: {text[:200]}")
    data = json.loads(text)
    if "result" not in data:
        raise StopCollect(f"列表无result {category} p{page}: {text[:200]}")
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"list {category} page {page} status {status} n={len((data.get('result') or {}).get('records') or [])}", flush=True)
    return data


def strip_html(raw: str) -> str:
    text = raw or ""
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?is)<noscript[^>]*>.*?</noscript>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n", text)
    text = re.sub(r"(?i)</div>", "\n", text)
    text = re.sub(r"(?i)</h[1-6]>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ").replace("\u3000", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def clean_one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def extract_field(text: str, patterns: list[str], maxlen: int = 80) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = clean_one_line(m.group(1))
            val = re.split(r"[。；;]", val)[0].strip(" ：:，,")
            val = re.split(r"(联系方式|联系电话|联系人|邮编|采购代理|电话[:：]|地址[:：])", val)[0].strip(" ：:，,")
            if val and val not in ("/", "-", "无", "详见"):
                return val[:maxlen]
    return ""


def parse_detail_html(raw: str) -> dict:
    title = ""
    m = re.search(r'id="title"[^>]*>(.*?)</h2>', raw, re.S)
    if m:
        title = clean_one_line(strip_html(m.group(1)))
    date = ""
    m = re.search(r'id="date"[^>]*>(.*?)</span>', raw, re.S)
    if m:
        date = clean_one_line(strip_html(m.group(1)))[:10]
    source = ""
    m = re.search(r'id="source"[^>]*>(.*?)</span>', raw, re.S)
    if m:
        source = clean_one_line(strip_html(m.group(1)))
    body = ""
    m = re.search(r'id="newsText"[^>]*>(.*)</div>\s*<div class="attach_content"', raw, re.S)
    if not m:
        m = re.search(r'id="newsText"[^>]*>(.*)', raw, re.S)
    if m:
        body = strip_html(m.group(1))
    return {"title": title, "date": date, "source": source, "body": body}


def fetch_detail(url: str, notice_id: str) -> dict:
    safe = re.sub(r"[^0-9A-Za-z._-]+", "_", notice_id)[:80]
    path = DETAIL_DIR / f"{safe}.html"
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 200:
        raw = path.read_text(encoding="utf-8", errors="replace")
    else:
        status, body, final = request(
            url,
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Referer": BASE + "/jyxx/transactionInfo.html",
            },
        )
        raw = body.decode("utf-8", "replace")
        if "news-detailed" not in raw and "newsText" not in raw and "detailed-title" not in raw:
            # still cache short pages for inspection
            path.write_text(raw, encoding="utf-8")
            return {"ok": False, "reason": "详情页无正文", "html": raw, "status": status, "final": final}
        path.write_text(raw, encoding="utf-8")
        print(f"detail {safe} {status}", flush=True)
    parsed = parse_detail_html(raw)
    parsed["ok"] = bool(parsed.get("body"))
    parsed["html"] = raw
    return parsed


def is_demand(title: str, category: str) -> bool:
    t = title or ""
    if DROP_RE.search(t):
        return False
    # Category pages already isolate demand notices; keep unless title is a result/change type.
    if category in ("002001001", "002002001"):
        return True
    return False


def has_work(text: str) -> bool:
    t = text or ""
    if len(t) < 40:
        return False
    return any(k in t for k in WORK_HINTS) or len(t) >= 120


def in_range(day: str) -> bool:
    return bool(day) and START <= day <= END


def build_item(rec: dict, meta: dict, detail: dict | None) -> dict | None:
    title = clean_one_line(rec.get("title") or rec.get("titlenew") or "")
    if detail and detail.get("title"):
        title = detail["title"] or title
    if not is_demand(title, meta["code"]):
        return None
    published = (detail.get("date") if detail else "") or (rec.get("webdate") or rec.get("infodate") or "")[:10]
    if not in_range(published):
        return None
    link = rec.get("linkurl") or ""
    if link.startswith("http"):
        url = link
    else:
        url = BASE + link
    body = ""
    if detail and detail.get("body"):
        body = detail["body"]
    if not body:
        body = rec.get("content") or ""
        body = strip_html(body)
    body = clean_one_line(body)
    if not has_work(body):
        return None
    buyer = extract_field(
        body,
        [
            r"采购人信息\s*名\s*称[:：]\s*([^\s，。；;]{2,60})",
            r"招标人为\s*([^\s，。；;]{2,60})",
            r"招标人[:：]\s*([^\s，。；;]{2,60})",
            r"采购人[:：]\s*([^\s，。；;]{2,60})",
            r"采购单位[:：]\s*([^\s，。；;]{2,60})",
            r"项目业主为\s*([^\s，。；;]{2,60})",
            r"招标人\s+([^\s，。；;]{2,60})",
        ],
        80,
    )
    if (not buyer) or any(x in buyer for x in ("不允许", "应当", "投标人", "须具有", "详见")):
        buyer = clean_one_line(rec.get("department") or rec.get("unitname") or "")
        if any(x in buyer for x in ("不允许", "应当", "投标人", "须具有")):
            buyer = ""
    place = extract_field(
        body,
        [
            r"建设地点[:：]\s*(.{2,80})",
            r"项目地点[:：]\s*(.{2,80})",
            r"实施地点[:：]\s*(.{2,80})",
            r"服务地点[:：]\s*(.{2,80})",
            r"交货地点[:：]\s*(.{2,80})",
            r"履约地点[:：]\s*(.{2,80})",
            r"采购人信息.*?地址[:：]\s*(.{2,80})",
        ],
        80,
    )
    budget = extract_field(
        body,
        [
            r"预算金额[:：]\s*([0-9.,]+\s*万?元?)",
            r"预算金额（元）[:：]\s*([0-9.,]+)",
            r"最高限价[:：]\s*([0-9.,]+\s*万?元?)",
            r"最高限价（元）[:：]\s*([0-9.,]+)",
            r"最高投标限价[:：]?\s*([0-9.,]+\s*万?元?)",
            r"招标控制价[:：]\s*([0-9.,]+\s*万?元?)",
            r"合同估算价[:：]\s*([0-9.,]+\s*万?元?)",
            r"项目预算[:：]\s*([0-9.,]+\s*万?元?)",
            r"采购预算[:：]\s*([0-9.,]+\s*万?元?)",
        ],
        40,
    )
    # Prefer work-content excerpt for summary.
    summary_src = body
    for key in ("招标范围", "采购需求", "项目概况", "建设规模", "采购内容", "简要规格描述"):
        idx = body.find(key)
        if idx >= 0:
            summary_src = body[idx:]
            break
    summary = summary_src[:280]
    detail_text = body[:1800]
    source_label = meta["source_label"]
    zhuanzai = clean_one_line(rec.get("zhuanzai") or "")
    if zhuanzai:
        source_label = f"{meta['source_label']}|{zhuanzai}"
    return {
        "site": SITE,
        "source_label": source_label,
        "region": "四川省",
        "business": meta["business"],
        "info_type": meta["info_type"],
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": summary,
        "detail": detail_text,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": PLATFORM,
        "published_at": published,
    }


def collect_category(meta: dict) -> list[dict]:
    code = meta["code"]
    first = fetch_list_page(code, 0)
    total = int((first.get("result") or {}).get("totalcount") or 0)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE) if total else 1
    print(f"{code} total={total} pages={pages}", flush=True)
    records = list((first.get("result") or {}).get("records") or [])
    for page in range(1, pages):
        data = fetch_list_page(code, page)
        recs = (data.get("result") or {}).get("records") or []
        if not recs:
            break
        records.extend(recs)
        # stop if we already passed the date window
        last_day = (recs[-1].get("webdate") or "")[:10]
        if last_day and last_day < START:
            break
    # unique by id/link
    seen = set()
    uniq = []
    for rec in records:
        key = rec.get("id") or rec.get("linkurl") or rec.get("title")
        if key in seen:
            continue
        seen.add(key)
        day = (rec.get("webdate") or rec.get("infodate") or "")[:10]
        if day and not in_range(day):
            continue
        title = rec.get("title") or ""
        if not is_demand(title, code):
            continue
        uniq.append(rec)
    print(f"{code} demand candidates {len(uniq)}", flush=True)
    items = []
    for i, rec in enumerate(uniq, 1):
        link = rec.get("linkurl") or ""
        url = link if link.startswith("http") else BASE + link
        notice_id = rec.get("id") or rec.get("syscollectguid") or str(i)
        detail = None
        list_text = strip_html(rec.get("content") or "")
        # Always try public detail; if list already has work content, detail failure can fall back.
        try:
            detail = fetch_detail(url, notice_id)
        except StopCollect:
            raise
        except Exception as e:
            print(f"detail fail {url}: {e}", flush=True)
            detail = None
        if detail and not detail.get("ok") and not has_work(list_text):
            continue
        item = build_item(rec, meta, detail if detail and detail.get("ok") else None)
        if item:
            items.append(item)
        if i % 50 == 0:
            print(f"{code} processed {i}/{len(uniq)} kept {len(items)}", flush=True)
    return items


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    scanned_at = now_stamp()
    items: list[dict] = []
    stop_reason = ""
    try:
        for meta in CATEGORIES:
            items.extend(collect_category(meta))
    except StopCollect as e:
        stop_reason = str(e)
        STOP_FILE.write_text(stop_reason, encoding="utf-8")
        print("STOP", stop_reason, flush=True)
    # dedupe by url
    seen = set()
    uniq_items = []
    for it in items:
        key = it["url"]
        if key in seen:
            continue
        seen.add(key)
        uniq_items.append(it)
    uniq_items.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    payload = {
        "scanned_at": scanned_at,
        "source": SITE,
        "total": len(uniq_items),
        "items": uniq_items,
    }
    if stop_reason:
        payload["stop_reason"] = stop_reason
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    week = sum(1 for it in uniq_items if it["published_at"] >= WEEK_START)
    print(
        json.dumps(
            {
                "total": len(uniq_items),
                "week": week,
                "stop_reason": stop_reason,
                "sample": [it["title"] for it in uniq_items[:5]],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
