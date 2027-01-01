# -*- coding: utf-8 -*-
"""Collect Shandong demand notices from the official public pages.

Only used for this one-off collection. Cache stays under cache/shandong/.
"""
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
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "shandong"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_shandong.json"
SITE = "山东省公共资源交易中心"
BASE = "https://ggzyjyzx.shandong.gov.cn"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
DELAY = 1.15
STOP_CODES = {403, 405, 429}

DROP_TITLE = re.compile(
    r"(中标|成交|结果公告|结果公示|变更公告|更正公告|废标|流标|终止公告|"
    r"答疑|澄清|预公示|招标计划|招标文件公示|合同公示|合同公告)"
)
KEEP_TITLE = re.compile(
    r"(招标公告|采购公告|竞争性磋商|竞争性谈判|询价|公开招标|邀请招标)"
)
WORK_HINT = re.compile(
    r"(采购需求|招标范围|项目概况|建设规模|采购内容|工作内容|服务内容|"
    r"招标内容|采购标的|项目基本情况|建设内容)"
)

_last_request = 0.0
stop_reason = ""


class Blocked(Exception):
    pass


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._skip += 1
        elif tag in {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table"}:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1
        elif tag in {"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def wait():
    global _last_request
    now = time.time()
    gap = DELAY - (now - _last_request)
    if gap > 0:
        time.sleep(gap)
    _last_request = time.time()


def fetch(url: str, dest: Path, referer: str, data: bytes | None = None) -> str:
    global stop_reason
    wait()
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Referer": referer,
    }
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=35) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read()
            final_url = resp.geturl()
    except urllib.error.HTTPError as exc:
        status = exc.code
        body = exc.read() if exc.fp else b""
        if status in STOP_CODES:
            stop_reason = f"HTTP {status} on {url}"
            raise Blocked(stop_reason)
        if status == 404:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)
            return ""
        dest.write_bytes(body)
        raise
    if status in STOP_CODES:
        stop_reason = f"HTTP {status} on {url}"
        raise Blocked(stop_reason)
    text = decode_body(body)
    low = text.lower()
    if "验证码" in text and ("请输入验证码" in text or "captcha" in low):
        stop_reason = f"验证码 on {url}"
        raise Blocked(stop_reason)
    if "请登录" in text and "登录后" in text:
        stop_reason = f"登录墙 on {url}"
        raise Blocked(stop_reason)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return text


def decode_body(body: bytes) -> str:
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            return body.decode(enc)
        except UnicodeDecodeError:
            continue
    return body.decode("utf-8", errors="replace")


def strip_html(raw: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(raw)
        parser.close()
        text = "".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = text.replace("\xa0", " ").replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def parse_list_records(raw: str) -> list[dict]:
    items = []
    for block in re.findall(r"<record><!\[CDATA\[(.*?)\]\]></record>", raw, flags=re.S):
        m = re.search(
            r'href="([^"]+)"[^>]*(?:title="([^"]*)")?[^>]*>([^<]*)</a>\s*<span[^>]*>([^<]+)</span>',
            block,
        )
        if not m:
            continue
        url = html.unescape(m.group(1)).strip()
        title = html.unescape((m.group(2) or m.group(3) or "").strip())
        date_raw = m.group(4).strip()
        published = normalize_date(date_raw, url)
        items.append({"title": title, "url": url, "published_at": published})
    return items


def normalize_date(date_raw: str, url: str) -> str:
    m = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", date_raw)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"/art/(20\d{2})/(\d{1,2})/(\d{1,2})/", url)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{1,2})-(\d{1,2})", date_raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
        year = 2027 if month == 1 else 2026
        return f"{year}-{month:02d}-{day:02d}"
    return ""


def in_range(published: str) -> bool:
    return bool(published) and DATE_START <= published <= DATE_END


def keep_title(title: str) -> bool:
    if DROP_TITLE.search(title):
        return False
    return bool(KEEP_TITLE.search(title))


def article_id(url: str) -> str:
    m = re.search(r"art_\d+_(\d+)\.html", url)
    return m.group(1) if m else re.sub(r"\W+", "_", url)[-40:]


def extract_between(raw: str, start: str, end: str) -> str:
    i = raw.find(start)
    if i < 0:
        return ""
    i += len(start)
    j = raw.find(end, i)
    return raw[i:j] if j >= 0 else raw[i:]


def first_match(patterns: list[str], text: str) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:；;，,")
            if val and val not in {"/", "-", "无"}:
                return val[:180]
    return ""


def classify(title: str, column: str, url: str) -> tuple[str, str, str]:
    if "209868" in url or column == "采购公告":
        return "采购公告", "政府采购", "采购公告"
    if re.search(r"(竞争性磋商|竞争性谈判|询价|采购)", title) and "工程" not in title:
        return "采购公告", "政府采购", "采购公告"
    return "招标公告", "工程建设", "招标公告"


def work_excerpt(text: str) -> str:
    for key in ("采购需求", "招标范围", "建设规模", "采购内容", "招标内容", "项目概况", "项目基本情况"):
        i = text.find(key)
        if i >= 0:
            return text[i : i + 280].strip()
    return text[:280].strip()


def parse_detail(raw: str, fallback_title: str, fallback_date: str) -> dict | None:
    title = first_match([r'<meta name="ArticleTitle" content="([^"]+)"'], raw) or fallback_title
    pub = first_match([r'<meta name="pubdate" content="([^"]+)"'], raw)
    published = normalize_date(pub, "") or fallback_date
    column = first_match([r'<meta name="ColumnName" content="([^"]+)"'], raw)
    body_html = extract_between(raw, 'name="ContentStart"/>', 'name="ContentEnd"')
    if not body_html:
        body_html = extract_between(raw, 'class="zhengwen"', "</div>")
    if not body_html:
        return None
    text = strip_html(body_html)
    if len(text) < 40:
        return None
    if not WORK_HINT.search(text) and not WORK_HINT.search(title):
        # still keep if the public detail is readable and describes the project
        if "项目" not in text and "采购" not in text and "招标" not in text:
            return None
    buyer = first_match(
        [
            r"采购人信息.{0,40}名称[：:]\s*([^\n]{2,80})",
            r"招标人[：:]\s*([^\n]{2,80})",
            r"采购人[：:]\s*([^\n]{2,80})",
            r"受([^\n]{2,40})委托",
        ],
        text,
    )
    place = first_match(
        [
            r"建设地点[：:]\s*([^\n]{2,80})",
            r"项目地点[：:]\s*([^\n]{2,80})",
            r"采购人信息.{0,80}地址[：:]\s*([^\n]{2,80})",
            r"地址[：:]\s*([^\n]{2,80})",
        ],
        text,
    )
    budget = first_match(
        [
            r"预算金额[：:]\s*([^\n]{1,40})",
            r"合同估算价[：:]\s*([^\n]{1,40})",
            r"最高投标限价[：:]\s*([^\n]{1,40})",
            r"最高限价[：:]\s*([^\n]{1,40})",
        ],
        text,
    )
    detail = text[:1800]
    summary = work_excerpt(text)[:280]
    return {
        "title": title,
        "published_at": published,
        "column": column,
        "detail": detail,
        "summary": summary,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "text": text,
    }


def collect_cggg_lists() -> list[dict]:
    items: list[dict] = []
    first = LIST_DIR / "cggg_index.html"
    raw = fetch(
        f"{BASE}/col/col209868/index.html",
        first,
        f"{BASE}/col/col209867/index.html",
    )
    items.extend(parse_list_records(raw))
    start = 55
    group = 54
    page_no = 2
    while True:
        end = start + group - 1
        dest = LIST_DIR / f"cggg_{start}_{end}.xml"
        query = urllib.parse.urlencode(
            {
                "startrecord": start,
                "endrecord": end,
                "perpage": 18,
                "unitid": 474655,
                "webid": 428,
                "path": f"{BASE}/",
                "webname": "%E5%B1%B1%E4%B8%9C%E7%9C%81%E5%85%AC%E5%85%B1%E8%B5%84%E6%BA%90%E4%BA%A4%E6%98%93%E4%B8%AD%E5%BF%83",
                "col": 1,
                "columnid": 209868,
                "sourceContentType": 1,
                "permissiontype": 0,
            }
        )
        url = f"{BASE}/module/web/jpage/dataproxy.jsp?{query}"
        body = (
            "col=1&webid=428&path=https://ggzyjyzx.shandong.gov.cn/"
            "&columnid=209868&sourceContentType=1&unitid=474655"
            "&webname=%25E5%25B1%25B1%25E4%25B8%259C%25E7%259C%2581%25E5%2585%25AC%25E5%2585%25B1%25E8%25B5%2584%25E6%25BA%2590%25E4%25BA%25A4%25E6%2598%2593%25E4%25B8%25AD%25E5%25BF%2583"
            "&permissiontype=0"
        ).encode("utf-8")
        raw = fetch(url, dest, f"{BASE}/col/col209868/index.html", data=body)
        if "csrf" in raw and "<record>" not in raw:
            global stop_reason
            stop_reason = "采购公告分页返回 csrf，停止继续请求"
            raise Blocked(stop_reason)
        batch = parse_list_records(raw)
        if not batch:
            break
        items.extend(batch)
        dates = [x["published_at"] for x in batch if x["published_at"]]
        if dates and min(dates) < DATE_START:
            break
        start = end + 1
        page_no += 1
        if page_no > 40:
            break
    return items


def collect_zbgg_lists() -> list[dict]:
    dest = LIST_DIR / "zbgg_index.html"
    raw = fetch(
        f"{BASE}/col/col347674/index.html",
        dest,
        f"{BASE}/",
    )
    return parse_list_records(raw)


def main() -> None:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    scanned_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    reason = ""
    can_collect = True
    items_out: list[dict] = []
    try:
        zbgg = collect_zbgg_lists()
        cggg = collect_cggg_lists()
        merged: dict[tuple[str, str], dict] = {}
        for src, rows in (("招标公告", zbgg), ("采购公告", cggg)):
            for row in rows:
                if not in_range(row["published_at"]):
                    continue
                if not keep_title(row["title"]):
                    continue
                key = (re.sub(r"\s+", "", row["title"]), row["published_at"])
                prev = merged.get(key)
                if prev is None:
                    row["source_label"] = src
                    merged[key] = row
                elif src == "采购公告" and prev["source_label"] != "采购公告":
                    # keep first; details later can replace truncated titles
                    pass
        candidates = list(merged.values())
        print(f"list candidates: {len(candidates)} zbgg={len(zbgg)} cggg={len(cggg)}")
        seen_final: set[tuple[str, str]] = set()
        for idx, row in enumerate(candidates, 1):
            dest = DETAIL_DIR / f"{article_id(row['url'])}.html"
            if dest.exists() and dest.stat().st_size > 2000:
                raw = dest.read_text(encoding="utf-8", errors="replace")
            else:
                raw = fetch(row["url"], dest, f"{BASE}/col/col347674/index.html")
            if not raw or (dest.exists() and dest.stat().st_size <= 2000):
                print(f"skip missing detail: {row['url']}")
                continue
            parsed = parse_detail(raw, row["title"], row["published_at"])
            if not parsed:
                print(f"skip empty detail: {row['title']}")
                continue
            title = parsed["title"] or row["title"]
            published = parsed["published_at"] or row["published_at"]
            if not in_range(published) or not keep_title(title):
                continue
            key = (re.sub(r"\s+", "", title), published)
            if key in seen_final:
                continue
            seen_final.add(key)
            source_label, business, info_type = classify(title, parsed.get("column") or "", row["url"])
            items_out.append(
                {
                    "site": SITE,
                    "source_label": source_label,
                    "region": "山东省",
                    "business": business,
                    "info_type": info_type,
                    "title": title,
                    "url": row["url"],
                    "detail_url": row["url"],
                    "summary": parsed["summary"],
                    "detail": parsed["detail"],
                    "buyer": parsed["buyer"],
                    "place": parsed["place"],
                    "budget": parsed["budget"],
                    "platform": SITE,
                    "published_at": published,
                }
            )
            if idx % 20 == 0:
                print(f"details {idx}/{len(candidates)} kept={len(items_out)}")
    except Blocked as exc:
        can_collect = False
        reason = str(exc)
        print("STOPPED:", reason)

    items_out.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    payload = {
        "scanned_at": scanned_at,
        "source": SITE,
        "total": len(items_out),
        "items": items_out,
        "can_collect": can_collect,
        "stop_reason": reason,
        "official_urls": {
            "platform": f"{BASE}/",
            "tender_list": f"{BASE}/col/col347674/index.html",
            "procurement_list": f"{BASE}/col/col209868/index.html",
            "ccgp_shandong": "https://www.ccgp-shandong.gov.cn/",
            "old_sdggzyjy": "http://www.sdggzyjy.gov.cn/",
        },
    }
    # User asked for the exact top-level shape. Keep extra diagnostics in cache only.
    public = {
        "scanned_at": scanned_at,
        "source": SITE,
        "total": len(items_out),
        "items": items_out,
    }
    OUT.write_text(json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8")
    week_count = sum(1 for x in items_out if x["published_at"] >= WEEK_START)
    report = {
        "official_url": f"{BASE}/",
        "can_collect": can_collect and not reason,
        "total": len(items_out),
        "week_count": week_count,
        "sample_titles": [x["title"] for x in items_out[:5]],
        "stop_reason": reason or "无",
        "old_domain": "www.sdggzyjy.gov.cn 无法解析",
        "ccgp_note": "山东政府采购网信息公开列表页 JS 要求验证码，未采集该站",
    }
    (CACHE / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
