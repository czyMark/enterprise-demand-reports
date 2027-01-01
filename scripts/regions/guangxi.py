# -*- coding: utf-8 -*-
"""广西公共资源交易平台公开公告采集（仅空 token 公开列表 + 公开详情页）。"""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html as html_lib
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "guangxi"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
PROGRESS = CACHE / "progress.json"
LOG = CACHE / "crawl.log"
OUT = ROOT / "data" / "extra_guangxi.json"

SITE_HOST = "http://ggzy.jgswj.gxzf.gov.cn"
LIST_API = SITE_HOST + "/inteligentsearchgxes/rest/esinteligentsearch/getFullTextDataNew"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DELAY = 1.15
DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
PAGE_SIZE = 20

CATEGORIES = [
    {"num": "001001001001", "business": "工程建设", "source_label": "房建市政招标公告", "info_type": "招标公告"},
    {"num": "001001002001", "business": "工程建设", "source_label": "水利工程招标公告", "info_type": "招标公告"},
    {"num": "001001003001", "business": "工程建设", "source_label": "交通工程招标公告", "info_type": "招标公告"},
    {"num": "001001004001", "business": "工程建设", "source_label": "铁路工程招标公告", "info_type": "招标公告"},
    {"num": "001001005001", "business": "工程建设", "source_label": "其他工程招标公告", "info_type": "招标公告"},
    {"num": "001002005002", "business": "政府采购", "source_label": "公开招标采购公告", "info_type": "采购公告"},
    {"num": "001002006001", "business": "政府采购", "source_label": "邀请招标采购公告", "info_type": "采购公告"},
    {"num": "001002007001", "business": "政府采购", "source_label": "竞争性谈判采购公告", "info_type": "采购公告"},
    {"num": "001002008001", "business": "政府采购", "source_label": "竞争性磋商采购公告", "info_type": "采购公告"},
    {"num": "001002009001", "business": "政府采购", "source_label": "询价采购公告", "info_type": "采购公告"},
]

DROP_TITLE_RE = re.compile(
    r"(中标|成交|结果公示|结果公告|候选人|更正|废标|流标|终止|答疑|澄清|补遗|控制价|合同公示|预公示|"
    r"(?<!国土)(?<!日常)(?<!年度)变更(?!调查))"
)
WORK_HINT_RE = re.compile(
    r"(招标范围|采购需求|项目概况|建设内容|服务内容|采购内容|工作内容|项目内容|建设规模|"
    r"工程规模|标的|采购清单|服务要求|施工内容|项目概况与招标范围|采购项目概况)"
)
STOP_MARKERS = ("验证码", "captcha", "请先登录", "请登录后", "签名无效", "signature")

_last_request_at = 0.0


class StopCrawl(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        if tag in {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1
        if tag in {"p", "div", "tr", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def wait_gap() -> None:
    global _last_request_at
    now = time.time()
    gap = DELAY - (now - _last_request_at)
    if _last_request_at and gap > 0:
        time.sleep(gap)
    _last_request_at = time.time()


def request(url: str, data: bytes | None = None, headers: dict | None = None) -> tuple[int, bytes]:
    wait_gap()
    hdrs = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            body = resp.read()
            status = resp.status
    except urllib.error.HTTPError as e:
        body = e.read() if e.fp else b""
        status = e.code
        if status in {403, 405, 429}:
            raise StopCrawl(f"HTTP {status} {url}")
        if status in {401, 407}:
            raise StopCrawl(f"登录墙 HTTP {status} {url}")
        return status, body
    except urllib.error.URLError as e:
        raise StopCrawl(f"网络错误 {url}: {e}") from e

    text = body.decode("utf-8", "replace")
    low = text.lower()
    if status in {403, 405, 429}:
        raise StopCrawl(f"HTTP {status} {url}")
    for marker in STOP_MARKERS:
        if marker.lower() in low or marker in text:
            # 详情正文可能含“登录”字样，仅拦截明确验证码/登录墙页
            if marker in {"验证码", "captcha"} or "请先登录" in text or "请登录后" in text:
                raise StopCrawl(f"遇到验证码/登录墙 {url}")
    if "waf" in low and "blocked" in low:
        raise StopCrawl(f"访问被拦截 {url}")
    return status, body


def strip_html(raw: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(raw)
        text = "".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", raw)
    text = html_lib.unescape(text)
    text = text.replace("\xa0", " ").replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def clean_field(value: str, limit: int = 200) -> str:
    value = re.sub(r"\s+", " ", value or "").strip(" ：:，,;；。.|")
    return value[:limit]


def extract_by_labels(text: str, labels: list[str], limit: int = 180) -> str:
    for label in labels:
        m = re.search(re.escape(label) + r"[:：]?\s*([^\n]{2,220})", text)
        if m:
            val = clean_field(m.group(1), limit)
            val = re.split(r"(?:地址|联系人|电话|代理机构|采购代理|招标代理)", val)[0]
            val = clean_field(val, limit)
            if val and val not in {"/", "-", "无", "详见"}:
                return val
    return ""


def extract_budget(text: str) -> str:
    patterns = [
        r"预算总金额（元）[:：]?\s*([0-9,.]+)",
        r"预算金额（元）[:：]?\s*([0-9,.]+)",
        r"预算金额价[:：]?\s*[¥￥]?\s*([0-9,.]+)\s*元?",
        r"预算金额[:：]\s*人民币[^（(]*[（(][¥￥]\s*([0-9,.]+)",
        r"预算金额[:：]\s*[¥￥]?\s*([0-9,.]+\s*万?元?)",
        r"(?:项目概算价|合同估算价|概算建安费|概算价|估算价)[:：]?\s*([0-9,.]+\s*万?元?)",
        r"(?:最高限价)[:：]?\s*[¥￥]?\s*([0-9,.]+\s*万?元?)",
    ]
    for p in patterns:
        m = re.search(p, text)
        if m:
            val = clean_field(m.group(1), 40)
            if val and "元" not in val:
                val = val + "元"
            return val
    return ""


def extract_buyer(text: str) -> str:
    patterns = [
        r"招标人(?:（项目业主）|\(项目业主\))?为\s*([^\n，,。；;（(]{2,80})",
        r"采购人信息[\s\S]{0,80}?名\s*称[:：]\s*([^\n]{2,80})",
        r"征集人信息[\s\S]{0,80}?名\s*称[:：]\s*([^\n]{2,80})",
        r"采购人名称[:：]\s*([^\n]{2,80})",
        r"征集人名称[:：]\s*([^\n]{2,80})",
        r"招标人[:：]\s*([^\n]{2,80})",
        r"采购人[:：]\s*([^\n]{2,80})",
        r"采购单位[:：]\s*([^\n]{2,80})",
        r"项目业主为\s*([^\n，,。；;]{2,80})",
    ]
    for p in patterns:
        m = re.search(p, text)
        if not m:
            continue
        val = clean_field(m.group(1), 80)
        val = re.split(r"(?:地址|联系方式|联系人|电话|代理机构|加盖公章)", val)[0]
        val = clean_field(val.replace("（加盖公章）", "").replace("(加盖公章)", "").replace("?", ""), 80)
        if val in {"信息", "名称", "/", "-", "无"} or val.startswith("信息"):
            continue
        if any(x in val for x in ["或者服务对象", "进场通知", "调度完成"]):
            continue
        if len(val) >= 2:
            return val
    return ""


def has_work_content(text: str) -> bool:
    if len(text) < 80:
        return False
    if WORK_HINT_RE.search(text):
        return True
    # 部分采购公告以项目基本情况 + 采购需求表格呈现
    return bool(re.search(r"(项目基本情况|采购项目|招标项目|服务期限|供货期|工期)", text) and len(text) >= 200)


def keep_title(title: str) -> bool:
    t = title or ""
    t_for_drop = t.replace("变更调查", "调查").replace("国土变更", "国土")
    if DROP_TITLE_RE.search(t_for_drop):
        return False
    if re.search(r"(?<![\u4e00-\u9fff])变更公告|变更公示", t):
        return False
    if "变更" in t and "变更调查" not in t and "国土变更" not in t:
        return False
    return True


def list_payload(categorynum: str, page_index: int) -> dict:
    return {
        "token": "",
        "pn": page_index * PAGE_SIZE,
        "rn": PAGE_SIZE,
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title",
        "cnum": "001",
        "sort": '{"infodatepx":"0"}',
        "ssort": "title",
        "cl": 200,
        "terminal": "",
        "condition": [
            {
                "fieldName": "categorynum",
                "equal": categorynum,
                "notEqual": None,
                "equalList": None,
                "notEqualList": None,
                "isLike": True,
                "likeType": 2,
            }
        ],
        "time": [
            {
                "fieldName": "infodatepx",
                "startTime": f"{DATE_START} 00:00:00",
                "endTime": f"{DATE_END} 23:59:59",
            }
        ],
        "highlights": "",
        "statistics": None,
        "unionCondition": None,
        "accuracy": "",
        "noParticiple": "0",
        "searchRange": None,
        "isBusiness": "1",
    }


def fetch_list_page(cat: dict, page_index: int) -> dict:
    cache_path = LIST_DIR / f"{cat['num']}_{page_index:03d}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    payload = json.dumps(list_payload(cat["num"], page_index), ensure_ascii=False).encode("utf-8")
    referer = f"{SITE_HOST}/gxggzy/jyxx/tradeInfo.html"
    status, body = request(
        LIST_API,
        data=payload,
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/json;charset=UTF-8",
            "Origin": SITE_HOST,
            "Referer": referer,
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    text = body.decode("utf-8", "replace")
    if status != 200:
        raise StopCrawl(f"列表接口 HTTP {status} category={cat['num']} page={page_index}")
    if status in {403, 405, 429}:
        raise StopCrawl(f"列表接口 HTTP {status}")
    if not text.lstrip().startswith("{"):
        raise StopCrawl(f"列表接口返回非 JSON category={cat['num']}")
    data = json.loads(text)
    cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def detail_url_of(rec: dict) -> str:
    link = rec.get("linkurl") or ""
    if link.startswith("http"):
        return link
    if link.startswith("/gxggzy/"):
        return SITE_HOST + link
    if link.startswith("/"):
        return SITE_HOST + "/gxggzy" + link
    infoid = rec.get("infoid") or ""
    cat = rec.get("categorynum") or ""
    date = (rec.get("infodatepx") or rec.get("infodate") or "")[:10].replace("-", "")
    return f"{SITE_HOST}/gxggzy/jyxx/{cat[:6]}/{cat[:9]}/{cat}/{date}/{infoid}.html"


def public_page_url(rec: dict) -> str:
    infoid = rec.get("infoid") or ""
    cat = rec.get("categorynum") or ""
    return f"{SITE_HOST}/gxggzy/projectDetails.html?infoid={infoid}&categorynum={cat}"


def fetch_detail(rec: dict) -> str | None:
    infoid = rec.get("infoid") or "unknown"
    path = DETAIL_DIR / f"{infoid}.html"
    if path.exists():
        return path.read_text(encoding="utf-8", errors="replace")
    urls = [detail_url_of(rec)]
    link = rec.get("linkurl") or ""
    if link.startswith("/") and not link.startswith("/gxggzy/"):
        urls.append(SITE_HOST + link)
    last_err = ""
    for url in urls:
        status, body = request(url, headers={"Referer": public_page_url(rec)})
        if status != 200:
            last_err = f"HTTP {status} {url}"
            continue
        text = body.decode("utf-8", "replace")
        if len(text) >= 400 and "ewb-details-info" in text:
            path.write_text(text, encoding="utf-8")
            return text
        last_err = f"详情页不可读 {url}"
    log(f"DETAIL_SKIP {infoid} {last_err}")
    return None


def extract_detail_html(page: str) -> str:
    m = re.search(r'class="ewb-details-info"[^>]*>(.*)</div>\s*</div>\s*</div>', page, re.S)
    if m:
        return m.group(1)
    m = re.search(r'class="ewb-details-info"[^>]*>(.*)', page, re.S)
    return m.group(1) if m else page


def published_at_of(rec: dict) -> str:
    raw = rec.get("infodatepx") or rec.get("infodate") or ""
    return raw[:10]


def in_range(day: str) -> bool:
    return DATE_START <= day <= DATE_END


def build_item(cat: dict, rec: dict, page_html: str) -> dict | None:
    title = (rec.get("customtitle") or rec.get("title") or "").strip()
    title = re.sub(r"<[^>]+>", "", title)
    title = html_lib.unescape(title).strip()
    if not keep_title(title):
        return None
    day = published_at_of(rec)
    if not in_range(day):
        return None
    detail_html = extract_detail_html(page_html)
    full_text = strip_html(detail_html)
    if not has_work_content(full_text):
        return None
    summary_src = ""
    for label in ["招标范围", "采购需求", "建设内容", "服务内容", "采购内容", "建设规模", "项目概况", "项目基本情况"]:
        m = re.search(re.escape(label) + r"[:：]?\s*([\s\S]{20,420})", full_text)
        if m:
            summary_src = clean_field(m.group(1).replace("\n", " "), 400)
            if summary_src and len(summary_src) >= 20:
                break
    if not summary_src:
        summary_src = full_text[:400]
    summary = clean_field(summary_src.replace("\n", " "), 400)
    buyer = extract_buyer(full_text)
    place = extract_by_labels(full_text, ["建设地点", "项目地点", "交货地点", "服务地点", "实施地点"])
    budget = extract_budget(full_text)
    detail = full_text
    platform = "全国公共资源交易平台（广西壮族自治区）"
    areaname = rec.get("areaname") or ""
    return {
        "site": "广西壮族自治区公共资源交易平台",
        "source_label": cat["source_label"],
        "region": "广西壮族自治区",
        "business": cat["business"],
        "info_type": cat["info_type"],
        "title": title,
        "url": public_page_url(rec),
        "detail_url": detail_url_of(rec),
        "summary": summary,
        "detail": detail[:1800],
        "buyer": buyer,
        "place": place or areaname,
        "budget": budget,
        "platform": platform,
        "published_at": day,
    }


def load_progress() -> dict:
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text(encoding="utf-8"))
    return {"stop_reason": "", "listed": 0, "kept": 0}


def save_progress(data: dict) -> None:
    PROGRESS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    progress = load_progress()
    stop_reason = ""
    records: list[tuple[dict, dict]] = []
    seen = set()

    try:
        for cat in CATEGORIES:
            page = 0
            total = None
            while True:
                data = fetch_list_page(cat, page)
                result = data.get("result") or {}
                if total is None:
                    total = int(result.get("totalcount") or 0)
                    log(f"LIST {cat['source_label']} total={total}")
                recs = result.get("records") or []
                if not recs:
                    break
                for rec in recs:
                    key = rec.get("infoid") or rec.get("id")
                    if not key or key in seen:
                        continue
                    title = rec.get("customtitle") or rec.get("title") or ""
                    day = published_at_of(rec)
                    if not in_range(day):
                        continue
                    if not keep_title(title):
                        continue
                    seen.add(key)
                    records.append((cat, rec))
                page += 1
                if page * PAGE_SIZE >= total or page > 500:
                    break
        log(f"LIST_DONE candidates={len(records)}")
        progress["listed"] = len(records)
        save_progress(progress)

        items = []
        skipped = 0
        for i, (cat, rec) in enumerate(records, 1):
            try:
                page_html = fetch_detail(rec)
            except StopCrawl:
                raise
            except Exception as e:
                log(f"DETAIL_FAIL {rec.get('infoid')} {e}")
                skipped += 1
                continue
            if not page_html:
                skipped += 1
                continue
            item = build_item(cat, rec, page_html)
            if item is None:
                skipped += 1
            else:
                items.append(item)
            if i % 20 == 0 or i == len(records):
                log(f"DETAIL {i}/{len(records)} kept={len(items)} skipped={skipped}")
                progress["kept"] = len(items)
                save_progress(progress)

        items.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
        payload = {
            "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": "广西壮族自治区公共资源交易平台",
            "official_urls": [
                "http://ggzy.jgswj.gxzf.gov.cn/gxggzy/",
                "http://gxggzy.gxzf.gov.cn/",
                "http://zfcg.gxzf.gov.cn/",
            ],
            "date_start": DATE_START,
            "date_end": DATE_END,
            "total": len(items),
            "week_total": sum(1 for x in items if x["published_at"] >= WEEK_START),
            "stop_reason": "",
            "items": items,
        }
        OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        progress["kept"] = len(items)
        progress["stop_reason"] = ""
        save_progress(progress)
        log(f"DONE total={len(items)} week={payload['week_total']}")
    except StopCrawl as e:
        stop_reason = e.reason
        log(f"STOP {stop_reason}")
        progress["stop_reason"] = stop_reason
        save_progress(progress)
        # 若已有部分结果，仍写出，便于排查；条数按已完成详情计
        raise


if __name__ == "__main__":
    main()
