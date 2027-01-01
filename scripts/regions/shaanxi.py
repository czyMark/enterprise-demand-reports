# -*- coding: utf-8 -*-
"""Collect public Shaanxi GGZY demand notices for 2026-12-19 .. 2027-01-01."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import hashlib
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "shaanxi"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT_JSON = ROOT / "data" / "extra_shaanxi.json"
REPORT = CACHE / "report.json"
PROGRESS = CACHE / "progress.json"
LOG = CACHE / "crawl.log"

BASE = "https://www.sxggzyjy.cn"
LIST_API = BASE + "/inteligentsearch_new/rest/esinteligentsearch/getFullTextDataNew"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
CTX = ssl.create_default_context()
DELAY = 1.15
DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
PAGE_SIZE = 10

CATEGORIES = [
    {
        "cat": "001001001001",
        "source_label": "招标/资审公告",
        "business": "工程建设",
        "info_type": "招标公告",
        "referer": BASE + "/jydt/001001/001001001/001001001001/subPage.html",
    },
    {
        "cat": "001001004001",
        "source_label": "采购公告",
        "business": "政府采购",
        "info_type": "采购公告",
        "referer": BASE + "/jydt/001001/001001004/001001004001/subPage.html",
    },
    {
        "cat": "001001021001",
        "source_label": "国企采购公告",
        "business": "国企采购",
        "info_type": "采购公告",
        "referer": BASE + "/jydt/001001/001001021/001001021001/subPage.html",
    },
    {
        "cat": "001001012001",
        "source_label": "其他招标公告",
        "business": "其他",
        "info_type": "招标公告",
        "referer": BASE + "/jydt/001001/001001012/001001012001/subPage.html",
    },
]

DROP_TITLE = re.compile(
    r"(中标|成交|结果公告|结果公示|变更公告|更正公告|更正|废标|流标|终止|答疑|澄清|候选人)"
)
KEEP_HINT = re.compile(
    r"(招标|采购|磋商|谈判|询价|资审|资格预审|竞争性)"
)
WORK_HINT = re.compile(
    r"(招标范围|采购需求|工程规模|项目概况|采购内容|建设内容|服务内容|招标内容|"
    r"工程内容|合同包|采购包|标段|采购标的|项目名称|建设地点|货物名称)"
)
LOGIN_WALL = re.compile(r"(请先登录|用户登录|会员登录|账号登录|请登录后)")
CAPTCHA_WALL = re.compile(r"(请完成上方验证码|请输入验证码|滑动验证|人机验证)")

LAST_REQ = 0.0


class CrawlStop(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def save_progress(data: dict) -> None:
    PROGRESS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def wait_slot() -> None:
    global LAST_REQ
    now = time.time()
    gap = DELAY - (now - LAST_REQ)
    if gap > 0:
        time.sleep(gap)
    LAST_REQ = time.time()


def request(url: str, data: bytes | None = None, headers: dict | None = None, method: str = "GET"):
    wait_slot()
    hdrs = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Referer": BASE + "/",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=35, context=CTX) as r:
            body = r.read()
            return r.status, r.geturl(), body
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read()
        except Exception:
            body = b""
        if e.code in (403, 405, 429):
            raise CrawlStop(f"HTTP {e.code} {url}")
        return e.code, url, body
    except urllib.error.URLError as e:
        raise CrawlStop(f"网络错误 {url}: {e}") from e


def detect_block(text: str, url: str) -> None:
    snippet = text[:4000]
    if CAPTCHA_WALL.search(snippet) and "article-title" not in text and "epoint-article-content" not in text:
        raise CrawlStop(f"验证码墙 {url}")
    if LOGIN_WALL.search(snippet) and "article-title" not in text and len(text) < 2500:
        raise CrawlStop(f"登录墙 {url}")


class HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("p", "br", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table"):
            self.parts.append("\n")
        if tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if tag in ("p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = HTMLText()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", html)
        text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        return clean_text(text)
    return clean_text("".join(parser.parts))


def clean_text(text: str) -> str:
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_by_id(html: str, elem_id: str) -> str:
    m = re.search(
        rf'(?is)<([a-z0-9]+)([^>]*\sid=["\']{re.escape(elem_id)}["\'][^>]*)>',
        html,
    )
    if not m:
        return ""
    tag = m.group(1)
    start = m.end()
    # naive nested tag walk
    i = start
    depth = 1
    open_re = re.compile(rf"(?is)<{tag}\b[^>]*>")
    close_re = re.compile(rf"(?is)</{tag}\s*>")
    while i < len(html) and depth:
        mo = open_re.search(html, i)
        mc = close_re.search(html, i)
        if not mc:
            return html[start:]
        if mo and mo.start() < mc.start():
            depth += 1
            i = mo.end()
        else:
            depth -= 1
            if depth == 0:
                return html[start : mc.start()]
            i = mc.end()
    return html[start:]


def extract_by_class(html: str, class_name: str) -> str:
    m = re.search(
        rf'(?is)<([a-z0-9]+)([^>]*\sclass=["\'][^"\']*{re.escape(class_name)}[^"\']*["\'][^>]*)>',
        html,
    )
    if not m:
        return ""
    tag = m.group(1)
    start = m.end()
    i = start
    depth = 1
    open_re = re.compile(rf"(?is)<{tag}\b[^>]*>")
    close_re = re.compile(rf"(?is)</{tag}\s*>")
    while i < len(html) and depth:
        mo = open_re.search(html, i)
        mc = close_re.search(html, i)
        if not mc:
            return html[start:]
        if mo and mo.start() < mc.start():
            depth += 1
            i = mo.end()
        else:
            depth -= 1
            if depth == 0:
                return html[start : mc.start()]
            i = mc.end()
    return html[start:]


def pick_detail_html(html: str) -> str:
    for getter in (
        lambda: extract_by_id(html, "noticeArea"),
        lambda: extract_by_id(html, "mainContent"),
        lambda: extract_by_class(html, "epoint-article-content"),
        lambda: extract_by_class(html, "news_content"),
    ):
        chunk = getter()
        if chunk and len(html_to_text(chunk)) >= 40:
            return chunk
    return ""


def first_group(patterns, text: str) -> str:
    for pat in patterns:
        m = re.search(pat, text, re.S)
        if m:
            val = clean_text(m.group(1))
            val = re.sub(r"\s+", " ", val).strip(" ：:，,。;；")
            if val and val not in ("无", "/", "-", "详见招标文件", "详见采购文件"):
                return val[:180]
    return ""


def parse_fields(title: str, text: str) -> dict:
    buyer = first_group(
        [
            r"采购人信息.{0,40}名称[：:]\s*([^\n]{2,80})",
            r"招标人（项目业主）为\s*([^\n，,。]{2,80})",
            r"招标人\(项目业主\)为\s*([^\n，,。]{2,80})",
            r"招标人为\s*([^\n，,。]{2,80})",
            r"采购人为\s*([^\n，,。]{2,80})",
            r"招标人[：:]\s*([^\n]{2,80})",
            r"采购人[：:]\s*([^\n]{2,80})",
            r"项目业主为\s*([^\n，,。]{2,80})",
        ],
        text,
    )
    place = first_group(
        [
            r"建设地点[：:]\s*([^\n]{2,120})",
            r"项目地点[：:]\s*([^\n]{2,120})",
            r"工程地点[：:]\s*([^\n]{2,120})",
            r"实施地点[：:]\s*([^\n]{2,120})",
            r"采购人信息.{0,80}地址[：:]\s*([^\n]{2,120})",
            r"招标人[：:].{0,40}地址[：:]\s*([^\n]{2,120})",
        ],
        text,
    )
    budget = first_group(
        [
            r"预算金额[：:]\s*([^\n]{1,60})",
            r"采购预算[：:]\s*([^\n]{1,60})",
            r"本次招标工程估算\s*([0-9,，.]+ ?万?元)",
            r"项目投资总额[：:]\s*([^\n]{1,60})",
            r"最高限价[：:]\s*([^\n]{1,60})",
            r"合同估算价[：:]\s*([^\n]{1,60})",
            r"招标控制价[：:]\s*([^\n]{1,60})",
        ],
        text,
    )
    summary_src = first_group(
        [
            r"(采购需求[：:].{10,280})",
            r"(招标范围[：:].{10,280})",
            r"(工程规模[：:].{10,280})",
            r"(项目概况与招标范围[：:].{10,280})",
            r"(项目概况[：:].{10,280})",
            r"(采购内容[：:].{10,280})",
        ],
        text,
    )
    if (not summary_src) or ("详见" in summary_src[:40]):
        packs = re.findall(r"合同包\d+\(([^)]{4,80})\)", text)
        if not packs:
            packs = re.findall(r"采购包\d+[：:]([^。\n]{4,80})", text)
        if packs:
            summary_src = "采购/招标内容：" + "；".join(packs[:6])
    summary = summary_src or text[:320]
    summary = re.sub(r"\s+", " ", summary).strip()[:400]
    return {"buyer": buyer, "place": place, "budget": budget, "summary": summary}


def normalize_title(title: str) -> str:
    title = clean_text(title)
    title = re.sub(r"^\[(招标公告|采购公告|国企采购采购公告|国企采购)\]", "", title)
    return title.strip()


def keep_notice(title: str) -> bool:
    t = normalize_title(title)
    if DROP_TITLE.search(t):
        return False
    if KEEP_HINT.search(t):
        return True
    # 工程建设栏目标题经常只有项目名，栏目本身即招标/资审公告
    return True


def abs_url(link: str) -> str:
    if not link:
        return ""
    return urllib.parse.urljoin(BASE + "/", link)


def cache_name(url: str) -> str:
    h = hashlib.md5(url.encode("utf-8")).hexdigest()
    tail = url.rstrip("/").split("/")[-1]
    tail = re.sub(r"[^A-Za-z0-9._-]", "_", tail)[:80]
    return f"{h}_{tail}"


def list_payload(category: str, pn: int) -> dict:
    return {
        "esdsid": "1",
        "token": "",
        "pn": pn,
        "rn": PAGE_SIZE,
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title",
        "cnum": "001",
        "sort": '{"webdate":"0"}',
        "ssort": "title",
        "cl": 1000,
        "cutIngore": "title;linkurl",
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
                "startTime": DATE_START + " 00:00:00",
                "endTime": DATE_END + " 23:59:59",
                "containStart": True,
                "containEnd": True,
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


def parse_list_body(body: bytes) -> tuple[int, list]:
    text = body.decode("utf-8", errors="replace")
    detect_block(text, LIST_API)
    obj = json.loads(text)
    if str(obj.get("code")) not in ("200", "0", ""):
        # still try content
        pass
    content = obj.get("content")
    if isinstance(content, str):
        content = json.loads(content or "{}")
    result = (content or {}).get("result") or {}
    total = int(result.get("totalcount") or 0)
    records = result.get("records") or []
    return total, records


def collect_lists() -> list[dict]:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    seen_url = set()
    seen_key = set()
    for meta in CATEGORIES:
        cat = meta["cat"]
        pn = 0
        page = 0
        total = None
        while True:
            page_path = LIST_DIR / f"{cat}_p{page:03d}.json"
            if page_path.exists() and page_path.stat().st_size > 20:
                body = page_path.read_bytes()
                log(f"list cache {cat} page {page}")
            else:
                payload = json.dumps(list_payload(cat, pn), ensure_ascii=False).encode("utf-8")
                status, _, body = request(
                    LIST_API,
                    data=payload,
                    method="POST",
                    headers={
                        "Content-Type": "application/json;charset=UTF-8",
                        "Referer": meta["referer"],
                        "Origin": BASE,
                        "Accept": "application/json, text/javascript, */*; q=0.01",
                        "X-Requested-With": "XMLHttpRequest",
                    },
                )
                if status != 200:
                    raise CrawlStop(f"列表接口 HTTP {status} {cat} page {page}")
                page_path.write_bytes(body)
                log(f"list fetch {cat} page {page} bytes {len(body)}")
            total_now, records = parse_list_body(body)
            if total is None:
                total = total_now
                log(f"list {cat} total {total}")
            if not records:
                break
            stop_early = False
            for rec in records:
                title = rec.get("title") or ""
                webdate = (rec.get("webdate") or rec.get("infodate") or "")[:10]
                link = abs_url(rec.get("linkurl") or "")
                if not link or not webdate:
                    continue
                if webdate < DATE_START:
                    stop_early = True
                    continue
                if webdate > DATE_END:
                    continue
                if not keep_notice(title):
                    continue
                key = (normalize_title(title), webdate)
                if link in seen_url or key in seen_key:
                    continue
                seen_url.add(link)
                seen_key.add(key)
                info_type = meta["info_type"]
                business = meta["business"]
                nt = normalize_title(title)
                if any(k in nt for k in ("采购", "磋商", "谈判", "询价")) and "招标公告" not in nt:
                    if meta["cat"] != "001001001001":
                        info_type = "采购公告"
                if meta["cat"] == "001001012001":
                    if any(k in nt for k in ("采购", "磋商", "谈判", "询价")):
                        info_type = "采购公告"
                        business = "其他采购"
                    else:
                        info_type = "招标公告"
                        business = "其他"
                items.append(
                    {
                        "cat": cat,
                        "source_label": meta["source_label"],
                        "business": business,
                        "info_type": info_type,
                        "title": nt,
                        "raw_title": title,
                        "url": link,
                        "published_at": webdate,
                        "infoid": rec.get("infoid") or "",
                        "list_content": rec.get("content") or "",
                    }
                )
            pn += PAGE_SIZE
            page += 1
            if stop_early:
                break
            if total is not None and pn >= total:
                break
            if page > 400:
                break
    (CACHE / "candidates.json").write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log(f"candidates {len(items)}")
    return items


def load_detail(url: str) -> str:
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    path = DETAIL_DIR / (cache_name(url) + ".html")
    if path.exists() and path.stat().st_size > 200:
        html = path.read_text(encoding="utf-8", errors="replace")
        detect_block(html, url)
        return html
    status, final, body = request(url, headers={"Referer": BASE + "/jydt/trading.html"})
    if status == 404:
        log(f"detail 404 {url}")
        return ""
    if status != 200:
        raise CrawlStop(f"详情 HTTP {status} {url}")
    html = body.decode("utf-8", errors="replace")
    detect_block(html, url)
    path.write_bytes(body)
    return html


def build_item(cand: dict, html: str) -> dict | None:
    if not html:
        return None
    title_m = re.search(r'(?is)<h3[^>]*class=["\']article-title["\'][^>]*>(.*?)</h3>', html)
    title = cand["title"]
    if title_m:
        t2 = normalize_title(html_to_text(title_m.group(1)))
        if t2:
            title = t2
    if DROP_TITLE.search(title):
        return None
    chunk = pick_detail_html(html)
    text = html_to_text(chunk) if chunk else ""
    if len(text) < 80:
        # fallback: list snippet is not enough; skip unreadably short pages
        return None
    if not WORK_HINT.search(text) and not WORK_HINT.search(title):
        return None
    fields = parse_fields(title, text)
    detail = text[:1800]
    return {
        "site": "全国公共资源交易平台（陕西省）",
        "source_label": cand["source_label"],
        "region": "陕西省",
        "business": cand["business"],
        "info_type": cand["info_type"],
        "title": title,
        "url": cand["url"],
        "detail_url": cand["url"],
        "summary": fields["summary"],
        "detail": detail,
        "buyer": fields["buyer"],
        "place": fields["place"],
        "budget": fields["budget"],
        "platform": "全国公共资源交易平台（陕西省）",
        "published_at": cand["published_at"],
    }


def write_output(items: list[dict], stop_reason: str) -> dict:
    items = sorted(items, key=lambda x: (x["published_at"], x["title"]), reverse=True)
    week_count = sum(1 for x in items if WEEK_START <= x["published_at"] <= DATE_END)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "全国公共资源交易平台（陕西省）",
        "total": len(items),
        "items": items,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {
        "official_url": "https://www.sxggzyjy.cn/",
        "official_url_gov": "https://ggzy.shaanxi.gov.cn/",
        "ccgp_url": "https://www.ccgp-shaanxi.gov.cn/",
        "can_collect": stop_reason in ("无", "完成"),
        "total": len(items),
        "week_count": week_count,
        "week_range": f"{WEEK_START} 至 {DATE_END}",
        "sample_titles": [x["title"] for x in items[:3]],
        "stop_reason": stop_reason,
        "ccgp_note": "陕西省政府采购网信息公告列表页要求验证码，且接口含签名头，未采集该站；改从省公共资源交易平台公开栏目采集。",
        "date_range": f"{DATE_START} 至 {DATE_END}",
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    stop_reason = "无"
    items: list[dict] = []
    try:
        cands = collect_lists()
        save_progress({"phase": "details", "candidates": len(cands), "done": 0, "kept": 0})
        for i, cand in enumerate(cands, 1):
            html = load_detail(cand["url"])
            item = build_item(cand, html)
            if item:
                items.append(item)
            if i % 20 == 0 or i == len(cands):
                log(f"details {i}/{len(cands)} kept {len(items)}")
                save_progress(
                    {
                        "phase": "details",
                        "candidates": len(cands),
                        "done": i,
                        "kept": len(items),
                    }
                )
                write_output(items, "进行中")
        stop_reason = "无"
    except CrawlStop as e:
        stop_reason = e.reason
        log("STOP " + stop_reason)
    report = write_output(items, stop_reason)
    log(json.dumps(report, ensure_ascii=False))
    return 0 if stop_reason == "无" else 2


if __name__ == "__main__":
    sys.exit(main())
