# -*- coding: utf-8 -*-
"""Collect public Hainan demand notices. Cache only; do not touch scripts/ or notices.json."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html as htmlmod
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "hainan"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_hainan.json"
LOG = CACHE / "crawl.log"
PROGRESS = CACHE / "progress.json"

SITE = "全国公共资源交易平台（海南省）"
HOME = "https://ggzy.hainan.gov.cn"
LIST_API = HOME + "/inteligentsearch/rest/esinteligentsearch/getFullTextDataNew"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
DELAY = 1.1
START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START

CATEGORIES = [
    {
        "cat": "003001002",
        "source_label": "建设工程",
        "business": "工程建设",
        "info_type": "招标公告",
        "referer": HOME + "/ggzyjy/jyxx/003001/003001002/jyxx_list.html",
    },
    {
        "cat": "003002002",
        "source_label": "政府采购",
        "business": "政府采购",
        "info_type": "采购公告",
        "referer": HOME + "/ggzyjy/jyxx/003002/003002002/jyxx_list.html",
    },
    {
        "cat": "003007001",
        "source_label": "非依法招标",
        "business": "非依法招标",
        "info_type": "招标公告",
        "referer": HOME + "/ggzyjy/jyxx/003007/003007001/jyxx_list.html",
    },
]

DROP_TITLE = re.compile(
    r"中标|成交|结果|变更|更正|废标|流标|终止|答疑|澄清|候选人|合同公示|异常公告"
)
WORK_KEYS = (
    "建设内容",
    "建设规模",
    "招标范围",
    "采购需求",
    "采购内容",
    "项目概况",
    "工程概况",
    "服务内容",
    "监理范围",
    "简要需求",
    "主要内容",
    "工作内容",
    "项目内容",
    "采购标的",
    "招标内容",
    "建设地点",
    "项目基本情况",
    "采购方式",
)
CAPTCHA_HINTS = ("请完成验证", "人机验证", "滑动验证", "访问验证", "验证码校验失败")
LOGIN_HINTS = ("请先登录", "用户登录后查看", "登录后才能查看")
STOP_CODES = {403, 405, 429}

last_request_at = 0.0
stop_reason = ""


class StopCrawl(Exception):
    pass


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.skip += 1
        if tag in {"p", "div", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "li", "table"}:
            self.parts.append("\n")
        if tag in {"td", "th"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1
        if tag in {"p", "div", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def log(msg: str) -> None:
    line = datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " " + msg
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def wait() -> None:
    global last_request_at
    now = time.time()
    gap = DELAY - (now - last_request_at)
    if last_request_at and gap > 0:
        time.sleep(gap)
    last_request_at = time.time()


def request(url: str, data: bytes | None = None, headers: dict | None = None) -> tuple[int, bytes, str]:
    wait()
    hdrs = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Referer": HOME + "/ggzyjy/",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            body = resp.read()
            ctype = resp.headers.get("Content-Type") or ""
            return resp.status, body, ctype
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read()
        except Exception:
            pass
        return e.code, body, ""
    except Exception as e:
        raise StopCrawl(f"网络错误 {url}: {e}") from e


def check_block(status: int, body: bytes, url: str) -> None:
    global stop_reason
    if status in STOP_CODES:
        stop_reason = f"遇到 HTTP {status}，停止采集：{url}"
        raise StopCrawl(stop_reason)
    text = body[:4000].decode("utf-8", "replace")
    low = text.lower()
    if status == 200 and ("验证码" in text or "captcha" in low) and "article-info" not in text and '"records"' not in text:
        if any(h in text for h in CAPTCHA_HINTS) or "请输入验证码" in text:
            stop_reason = f"遇到验证码页面，停止采集：{url}"
            raise StopCrawl(stop_reason)
    if status in {401, 302} or (any(h in text for h in LOGIN_HINTS) and "article-info" not in text and '"records"' not in text):
        if any(h in text for h in LOGIN_HINTS):
            stop_reason = f"遇到登录墙，停止采集：{url}"
            raise StopCrawl(stop_reason)


def list_payload(cat: str, pn: int) -> dict:
    return {
        "token": "",
        "pn": pn,
        "rn": 10,
        "sdt": "",
        "edt": "",
        "wd": " ",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title",
        "cnum": "001",
        "sort": '{"istop":"0","ordernum":"0","webdate":"0"}',
        "ssort": "title",
        "cl": 200,
        "terminal": "",
        "condition": [
            {
                "fieldName": "categorynum",
                "equal": cat,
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
                "startTime": START + " 00:00:00",
                "endTime": END + " 23:59:59",
            }
        ],
        "highlights": "title",
        "statistics": None,
        "unionCondition": None,
        "accuracy": "",
        "noParticiple": "1",
        "searchRange": [],
        "isBusiness": "1",
    }


def fetch_list_page(meta: dict, page: int) -> dict:
    pn = page * 10
    path = LIST_DIR / f"{meta['cat']}_{page:03d}.json"
    if path.exists() and path.stat().st_size > 20:
        return json.loads(path.read_text(encoding="utf-8"))
    payload = json.dumps(list_payload(meta["cat"], pn), ensure_ascii=False).encode("utf-8")
    status, body, _ = request(
        LIST_API,
        data=payload,
        headers={
            "Content-Type": "application/json;charset=UTF-8",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Origin": HOME,
            "Referer": meta["referer"],
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    check_block(status, body, LIST_API)
    if status != 200:
        raise StopCrawl(f"列表请求失败 HTTP {status}：{meta['cat']} page {page}")
    text = body.decode("utf-8", "replace")
    if "签名" in text and "records" not in text:
        raise StopCrawl("列表接口要求签名，停止采集")
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        raise StopCrawl(f"列表返回非 JSON：{e}") from e
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return obj


def html_to_text(raw: str) -> str:
    parser = TextExtractor()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        raw = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", raw)
        raw = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", raw)
        raw = re.sub(r"(?is)<[^>]+>", " ", raw)
        text = htmlmod.unescape(raw)
    else:
        text = htmlmod.unescape("".join(parser.parts))
    text = text.replace("\xa0", " ").replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def extract_article_html(page: str) -> str:
    m = re.search(
        r'<div class="article-info jyxx-info">(.*?)(?:<div class="quizlist"|<!--相关公告-->|</div>\s*</div>\s*<!-- footer)',
        page,
        re.S,
    )
    if m:
        return m.group(1)
    m = re.search(r'id="noticeArea"(.*)', page, re.S)
    if m:
        return m.group(0)
    m = re.search(r'<div class="article shadow">(.*?)<div class="quizlist"', page, re.S)
    if m:
        return m.group(1)
    return page


def first_match(text: str, patterns: list[str]) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,。;；")
            if val and val not in {"/", "-", "无", "详见"}:
                return val[:180]
    return ""


def clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:n]


def make_summary(text: str) -> str:
    for key in ("采购需求", "建设内容及规模", "建设内容", "建设规模", "招标范围", "简要需求", "服务内容", "项目概况"):
        i = text.find(key)
        if i >= 0:
            return clip(text[i : i + 280], 280)
    return clip(text, 280)


def has_work(text: str) -> bool:
    if len(text) < 80:
        return False
    return any(k in text for k in WORK_KEYS)


def fetch_detail(url: str, infoid: str) -> str:
    path = DETAIL_DIR / f"{infoid}.html"
    if path.exists() and path.stat().st_size > 200:
        return path.read_text(encoding="utf-8", errors="replace")
    status, body, _ = request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "Referer": HOME + "/ggzyjy/jyxx/jyxx_list.html",
        },
    )
    check_block(status, body, url)
    if status != 200:
        log(f"skip detail HTTP {status} {url}")
        return ""
    text = body.decode("utf-8", "replace")
    path.write_text(text, encoding="utf-8")
    return text


def in_range(day: str) -> bool:
    return START <= day <= END


def keep_title(title: str) -> bool:
    if not title:
        return False
    if DROP_TITLE.search(title):
        return False
    return True


def parse_item(rec: dict, meta: dict, page_html: str) -> dict | None:
    title = (rec.get("title") or rec.get("titlenew") or "").strip()
    if not keep_title(title):
        return None
    day = (rec.get("webdate") or rec.get("infodate") or "")[:10]
    if not in_range(day):
        return None
    article_html = extract_article_html(page_html)
    text = html_to_text(article_html)
    if not has_work(text):
        # fall back to full page text if article block missed
        text = html_to_text(page_html)
        if not has_work(text):
            return None
    if any(h in page_html for h in LOGIN_HINTS) and not has_work(text):
        return None
    buyer = first_match(
        text,
        [
            r"采购人信息\s*名称[:：]\s*([^\n]{2,80})",
            r"招标人\(项目业主\)为\s*([^\n，,。]{2,80})",
            r"招标人为\s*([^\n，,。]{2,80})",
            r"招标人[:：]\s*([^\n]{2,80})",
            r"采购人[:：]\s*([^\n]{2,80})",
            r"项目业主为\s*([^\n，,。]{2,80})",
            r"受\s*([^\n]{2,60}?)\s*委托",
        ],
    )
    place = first_match(
        text,
        [
            r"建设地点[:：]\s*([^\n]{2,80})",
            r"项目地点[:：]\s*([^\n]{2,80})",
            r"实施地点[:：]\s*([^\n]{2,80})",
            r"服务地点[:：]\s*([^\n]{2,80})",
            r"交货地点[:：]\s*([^\n]{2,80})",
        ],
    )
    if not place:
        place = (rec.get("xiaquname") or "").strip()
    budget = first_match(
        text,
        [
            r"预算金额[:：]\s*([^\n]{1,40})",
            r"最高投标限价（或招标控制价\)?[:：]\s*([^\n]{1,40})",
            r"最高投标限价[:：]\s*([^\n]{1,40})",
            r"招标控制价[:：]\s*([^\n]{1,40})",
            r"合同估算价[:：]\s*([^\n]{1,40})",
            r"采购包预算金额[:：]\s*([^\n]{1,40})",
        ],
    )
    platform = (rec.get("zhuanzai") or "").strip() or SITE
    link = rec.get("linkurl") or ""
    if link.startswith("/"):
        url = HOME + "/ggzyjy" + link
    elif link.startswith("http"):
        url = link
    else:
        url = HOME + "/ggzyjy/" + link.lstrip("/")
    return {
        "site": SITE,
        "source_label": meta["source_label"],
        "region": "海南省",
        "business": meta["business"],
        "info_type": meta["info_type"],
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": make_summary(text),
        "detail": clip(text, 1800),
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": platform,
        "published_at": day,
    }


def collect_category(meta: dict) -> list[dict]:
    first = fetch_list_page(meta, 0)
    result = first.get("result") or {}
    total = int(result.get("totalcount") or 0)
    records = list(result.get("records") or [])
    pages = max(1, (total + 9) // 10) if total else 0
    log(f"list {meta['cat']} total={total} pages={pages}")
    for page in range(1, pages):
        obj = fetch_list_page(meta, page)
        recs = ((obj.get("result") or {}).get("records")) or []
        records.extend(recs)
        log(f"list {meta['cat']} page={page+1}/{pages} got={len(recs)}")
    kept: list[dict] = []
    seen = set()
    for i, rec in enumerate(records, 1):
        title = rec.get("title") or ""
        infoid = rec.get("infoid") or rec.get("id") or ""
        if infoid in seen:
            continue
        seen.add(infoid)
        if not keep_title(title):
            log(f"drop title {title}")
            continue
        day = (rec.get("webdate") or "")[:10]
        if not in_range(day):
            continue
        link = rec.get("linkurl") or ""
        url = HOME + "/ggzyjy" + link if link.startswith("/") else link
        html = fetch_detail(url, infoid.replace("/", "_"))
        if not html:
            log(f"empty detail {title}")
            continue
        item = parse_item(rec, meta, html)
        if not item:
            log(f"drop no-work/filter {title}")
            continue
        kept.append(item)
        if i % 20 == 0 or i == len(records):
            log(f"details {meta['cat']} {i}/{len(records)} kept={len(kept)}")
            PROGRESS.write_text(
                json.dumps(
                    {"category": meta["cat"], "i": i, "kept": len(kept), "stop_reason": stop_reason},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
    return kept


def main() -> None:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", encoding="utf-8")
    items: list[dict] = []
    reason = "完成采集，未遇到 403/405/429/验证码/登录墙/签名接口"
    try:
        for meta in CATEGORIES:
            items.extend(collect_category(meta))
    except StopCrawl as e:
        reason = str(e)
        log("STOP " + reason)
    # de-dup by url
    uniq = []
    seen = set()
    for it in items:
        if it["url"] in seen:
            continue
        seen.add(it["url"])
        uniq.append(it)
    uniq.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": SITE,
        "official_urls": [
            "https://ggzy.hainan.gov.cn/ggzy/",
            "https://ggzy.hainan.gov.cn/ggzyjy/",
            "https://ccgp-hainan.gov.cn/",
        ],
        "date_range": [START, END],
        "stop_reason": reason,
        "total": len(uniq),
        "week_total": sum(1 for x in uniq if x["published_at"] >= WEEK_START),
        "items": uniq,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"wrote {OUT} total={len(uniq)} week={payload['week_total']} reason={reason}")


if __name__ == "__main__":
    main()
