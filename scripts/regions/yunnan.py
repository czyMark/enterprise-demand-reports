# -*- coding: utf-8 -*-
"""Collect public Yunnan demand notices from ggzy.yn.gov.cn."""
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
CACHE = ROOT / "cache" / "yunnan"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_yunnan.json"
REPORT = CACHE / "report.json"

BASE = "https://ggzy.yn.gov.cn/ynggfwpt-home-api"
SITE = "云南省公共资源交易信息网"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START
START_TS = SCAN_START.replace("-", "") + "000000"
END_TS = SCAN_END.replace("-", "") + "235959"
SLEEP = 1.15
PAGE_SIZE = 50

DROP_WORDS = (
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
    "候选人",
)
KEEP_HINTS = (
    "招标",
    "采购",
    "磋商",
    "谈判",
    "询价",
    "资格预审",
    "资审",
)
WORK_HINTS = (
    "招标内容",
    "采购需求",
    "建设规模",
    "项目概况",
    "采购内容",
    "招标范围",
    "项目名称",
    "简要规格",
    "服务要求",
    "工程概况",
)

STOP = {"reason": ""}
LAST_REQ = 0.0


class _Stripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._skip += 1
        elif tag in {"p", "div", "tr", "br", "h1", "h2", "h3", "h4", "li", "table"}:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1
        elif tag in {"p", "div", "tr", "h1", "h2", "h3", "h4", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with (CACHE / "crawl.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def wait_slot() -> None:
    global LAST_REQ
    now = time.time()
    gap = SLEEP - (now - LAST_REQ)
    if LAST_REQ and gap > 0:
        time.sleep(gap)
    LAST_REQ = time.time()


def blocked_text(text: str) -> str:
    low = text.lower()
    checks = (
        ("验证码", "验证码"),
        ("captcha", "验证码"),
        ("accessdeny", "403/访问拦截"),
        ("请求已被管理员设置的策略阻断", "403/访问拦截"),
        ("签名", "签名接口"),
        ("portal-sign", "签名接口"),
        ("请登录", "登录墙"),
        ("未登录", "登录墙"),
    )
    for needle, reason in checks:
        if needle.lower() in low or needle in text:
            # public detail pages may contain 登录 as CA instruction; only treat as wall
            # when the whole payload looks like a gate, not a long notice.
            if reason == "登录墙" and len(text) > 800:
                continue
            if reason == "签名接口" and "成功" in text and '"code":"1"' in text.replace(" ", ""):
                continue
            return reason
    return ""


def request(method: str, url: str, body: dict | None = None) -> tuple[int, str]:
    wait_slot()
    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://ggzy.yn.gov.cn",
        "Referer": "https://ggzy.yn.gov.cn/",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json;charset=UTF-8"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            raw = resp.read()
            text = raw.decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            text = e.read().decode("utf-8", "replace")
        except Exception:
            text = str(e)
    except Exception as e:
        raise RuntimeError(f"request failed {url}: {e}") from e

    if status in {403, 405, 429}:
        STOP["reason"] = f"HTTP {status} {url}"
        raise SystemExit(STOP["reason"])
    ok_json = False
    try:
        obj = json.loads(text)
        ok_json = str(obj.get("code")) == "1"
    except Exception:
        obj = None
    if not ok_json:
        reason = blocked_text(text)
        if reason:
            STOP["reason"] = f"{reason} {url}"
            raise SystemExit(STOP["reason"])
        if status != 200:
            STOP["reason"] = f"HTTP {status} {url}"
            raise SystemExit(STOP["reason"])
    return status, text


def html_to_text(raw: str) -> str:
    if not raw:
        return ""
    parser = _Stripper()
    try:
        parser.feed(raw)
        parser.close()
        text = "".join(parser.parts)
    except Exception:
        text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", raw)
        text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html.unescape(text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ").replace("\u200d", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clip(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n]


def first_match(text: str, patterns: list[str]) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,;；")
            if val and val not in {"/", "-", "无"}:
                return clip(val, 80)
    return ""


def extract_fields(text: str) -> tuple[str, str, str, str]:
    buyer = first_match(
        text,
        [
            r"采购人信息\s*名\s*称[:：]\s*([^\n]{2,60})",
            r"招标人[:：]\s*([^\n]{2,60})",
            r"采购人[:：]\s*([^\n]{2,60})",
            r"建设单位[:：]\s*([^\n]{2,60})",
            r"名\s*称[:：]\s*([^\n]{2,60})",
        ],
    )
    place = first_match(
        text,
        [
            r"建设地点[:：]\s*([^\n]{2,80})",
            r"项目地点[:：]\s*([^\n]{2,80})",
            r"项目现场的具体位置和周边环境[:：]\s*([^\n]{2,80})",
            r"地\s*址[:：]\s*([^\n]{2,80})",
        ],
    )
    budget = first_match(
        text,
        [
            r"预算金额（元）[:：]\s*([0-9.,]+)",
            r"预算金额[:：]\s*([^\n]{1,40})",
            r"标段合同估算价[:：]\s*([^\n]{1,40})",
            r"合同估算价[:：]\s*([^\n]{1,40})",
            r"最高限价（元）[:：]\s*([0-9.,]+)",
        ],
    )
    summary = ""
    for key in ("采购需求", "招标内容", "本次招标内容", "建设规模", "简要规格描述", "项目概况", "招标范围"):
        i = text.find(key)
        if i >= 0:
            summary = clip(re.sub(r"\s+", " ", text[i : i + 280]), 240)
            break
    if not summary:
        summary = clip(re.sub(r"\s+", " ", text), 240)
    return buyer, place, budget, summary


def norm_date(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 10_000_000_000:
            ts /= 1000.0
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    s = str(value).strip()
    m = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(20\d{2})(\d{2})(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def in_range(day: str) -> bool:
    return bool(day) and START <= day <= END


def should_drop(title: str, nature: str = "") -> bool:
    blob = f"{title} {nature}"
    if any(w in blob for w in DROP_WORDS):
        return True
    if nature and nature not in {"正常", "正常公告", ""}:
        if any(w in nature for w in ("更正", "变更", "终止", "废标")):
            return True
    return False


def looks_like_demand(title: str, detail: str) -> bool:
    blob = title + " " + detail[:400]
    if not any(h in blob for h in KEEP_HINTS):
        return False
    if len(detail) < 80:
        return False
    if not any(h in detail for h in WORK_HINTS) and "公告" not in title:
        return False
    return True


def detail_url(guid: str, col: str, row: str) -> str:
    q = urllib.parse.urlencode(
        {"guid": guid, "colCode": col, "rowCode": row},
        encoding="utf-8",
    )
    return f"https://ggzy.yn.gov.cn/#/tradeHall/tradeDetail?{q}"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch_list_pages(name: str, path: str, base_body: dict) -> list[dict]:
    items: list[dict] = []
    page = 1
    pages = 1
    while page <= pages:
        cache_path = LIST_DIR / f"{name}_{page:03d}.json"
        if cache_path.exists():
            obj = load_json(cache_path)
            log(f"list cache {name} p{page}")
        else:
            body = dict(base_body)
            body["pageNum"] = page
            body["pageSize"] = PAGE_SIZE
            status, text = request("POST", BASE + path, body)
            cache_path.write_text(text, encoding="utf-8")
            obj = json.loads(text)
            log(f"list {name} p{page} HTTP {status}")
        if str(obj.get("code")) != "1":
            STOP["reason"] = f"列表返回异常 {name} p{page}: {obj.get('message')}"
            raise SystemExit(STOP["reason"])
        val = obj.get("value") or {}
        pages = int(val.get("pages") or 1)
        batch = val.get("list") or []
        items.extend(batch)
        if not batch:
            break
        page += 1
    return items


def fetch_detail(kind: str, guid: str, path: str) -> dict:
    cache_path = DETAIL_DIR / f"{kind}_{guid}.json"
    if cache_path.exists():
        obj = load_json(cache_path)
    else:
        url = BASE + path + "?" + urllib.parse.urlencode({"guid": guid})
        status, text = request("GET", url)
        cache_path.write_text(text, encoding="utf-8")
        obj = json.loads(text)
        log(f"detail {kind} {guid} HTTP {status}")
    if str(obj.get("code")) != "1":
        return {}
    return obj.get("value") or {}


def build_item(
    *,
    source_label: str,
    business: str,
    info_type: str,
    title: str,
    guid: str,
    col: str,
    row: str,
    published_at: str,
    html_detail: str,
    platform: str,
) -> dict | None:
    detail = clip(html_to_text(html_detail), 1800)
    if not looks_like_demand(title, detail):
        return None
    buyer, place, budget, summary = extract_fields(detail)
    url = detail_url(guid, col, row)
    return {
        "site": SITE,
        "source_label": source_label,
        "region": "云南省",
        "business": business,
        "info_type": info_type,
        "title": title.strip(),
        "url": url,
        "detail_url": url,
        "summary": summary,
        "detail": detail,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": platform or SITE,
        "published_at": published_at,
    }


def collect() -> list[dict]:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    seen: set[str] = set()

    sources = [
        {
            "name": "gcjs",
            "list_path": "/jyzyCenter/jyInfo/gcjs/getZbggList",
            "detail_path": "/jyzyCenter/jyInfo/gcjs/findZbggByGuid",
            "body": {
                "cityId": "",
                "industryCode": "",
                "childType": "",
                "tradeType": "gcjs",
                "title": "",
                "startTime": START_TS,
                "endTime": END_TS,
            },
            "title_key": "bulletinname",
            "date_key": "bulletinissuetime",
            "nature_key": "noticeNatureDesc",
            "html_key": "bulletincontent",
            "platform_key": "jyptid",
            "col": "1",
            "row": "招标公告",
            "source_label": "招标公告",
            "business": "工程建设",
            "info_type": "招标公告",
        },
        {
            "name": "zhjy",
            "list_path": "/jyzyCenter/jyInfo/gcjs/getZbggList",
            "detail_path": "/jyzyCenter/jyInfo/gcjs/findZbggByGuid",
            "body": {
                "cityId": "",
                "industryCode": "",
                "childType": "",
                "tradeType": "zhjy",
                "title": "",
                "startTime": START_TS,
                "endTime": END_TS,
            },
            "title_key": "bulletinname",
            "date_key": "bulletinissuetime",
            "nature_key": "noticeNatureDesc",
            "html_key": "bulletincontent",
            "platform_key": "jyptid",
            "col": "7",
            "row": "招标公告",
            "source_label": "招标公告",
            "business": "综合交易",
            "info_type": "招标公告",
        },
        {
            "name": "qita",
            "list_path": "/jyInfo/otherJy/getJyGgList",
            "detail_path": "/jyInfo/otherJy/findJyGgByGuid",
            "body": {
                "cityId": "",
                "industryCode": "",
                "childType": "",
                "title": "",
                "startTime": START_TS,
                "endTime": END_TS,
            },
            "title_key": "bulletinname",
            "date_key": "bulletinissuetime",
            "nature_key": "noticeNatureDesc",
            "html_key": "bulletincontent",
            "platform_key": "jyptid",
            "col": "6",
            "row": "招标公告",
            "source_label": "招标公告",
            "business": "其他",
            "info_type": "招标公告",
            "alt_title_keys": ["bulletintitle", "title", "ggName"],
            "alt_date_keys": ["bulletinstarttime", "publishTime", "fabutime"],
            "alt_html_keys": ["bulletincontent", "content", "ggContent"],
        },
        {
            "name": "cggg",
            "list_path": "/jyInfo/zfcg/getCgggList",
            "detail_path": "/jyInfo/zfcg/findCgggByGuid",
            "body": {
                "cityId": "",
                "industryCode": "",
                "childType": "",
                "title": "",
                "startTime": START_TS,
                "endTime": END_TS,
            },
            "title_key": "bulletintitle",
            "date_key": "bulletinstarttime",
            "nature_key": "noticeNatureDesc",
            "html_key": "bulletincontent",
            "platform_key": "jyptid",
            "col": "2",
            "row": "采购公告",
            "source_label": "采购公告",
            "business": "政府采购",
            "info_type": "采购公告",
        },
        {
            "name": "zfcg",
            "list_path": "/zfchw/getggList",
            "detail_path": "/zfchw/findggByGuid",
            "body": {
                "bulletinclass": "bxlx005,bxlx001,bxlx006,bxlx003,bxlx015,bxlx002,bxlx016",
                "cityId": "",
                "title": "",
                "startTime": START_TS,
                "endTime": END_TS,
            },
            "title_key": "bulletinTitle",
            "date_key": "createTime",
            "nature_key": "",
            "html_key": "fileContent",
            "platform_key": "areaName",
            "col": "21",
            "row": "采购公告",
            "source_label": "采购公告",
            "business": "政府采购",
            "info_type": "采购公告",
        },
    ]

    for src in sources:
        log(f"start source {src['name']}")
        rows = fetch_list_pages(src["name"], src["list_path"], src["body"])
        log(f"source {src['name']} listed {len(rows)}")
        kept_src = 0
        for row in rows:
            title = row.get(src["title_key"]) or ""
            if not title:
                for k in src.get("alt_title_keys") or []:
                    if row.get(k):
                        title = row.get(k)
                        break
            title = str(title).strip()
            guid = str(row.get("guid") or "")
            published = norm_date(row.get(src["date_key"]))
            if not published:
                for k in src.get("alt_date_keys") or []:
                    published = norm_date(row.get(k))
                    if published:
                        break
            nature = str(row.get(src["nature_key"]) or "") if src["nature_key"] else ""
            if not guid or not title or not in_range(published):
                continue
            if should_drop(title, nature):
                continue
            dedupe_key = f"{title}|{published}"
            if guid in seen or dedupe_key in seen:
                continue

            html_detail = row.get(src["html_key"]) or ""
            if not html_detail:
                for k in src.get("alt_html_keys") or []:
                    if row.get(k):
                        html_detail = row.get(k)
                        break
            platform = str(row.get(src["platform_key"]) or SITE)
            if not html_detail:
                detail_obj = fetch_detail(src["name"], guid, src["detail_path"])
                html_detail = (
                    detail_obj.get(src["html_key"])
                    or detail_obj.get("bulletincontent")
                    or detail_obj.get("fileContent")
                    or detail_obj.get("content")
                    or ""
                )
                if not published:
                    published = norm_date(
                        detail_obj.get(src["date_key"])
                        or detail_obj.get("bulletinissuetime")
                        or detail_obj.get("bulletinstarttime")
                    )
                if detail_obj.get(src["platform_key"]):
                    platform = str(detail_obj.get(src["platform_key"]))
                if not in_range(published):
                    continue
            item = build_item(
                source_label=src["source_label"],
                business=src["business"],
                info_type=src["info_type"],
                title=title,
                guid=guid,
                col=src["col"],
                row=src["row"],
                published_at=published,
                html_detail=html_detail,
                platform=platform,
            )
            if not item:
                continue
            seen.add(guid)
            seen.add(dedupe_key)
            records.append(item)
            kept_src += 1
        log(f"source {src['name']} kept {kept_src}")
    records.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    return records


def write_outputs(records: list[dict], stop_reason: str) -> None:
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": SITE,
        "total": len(records),
        "items": records,
    }
    save_json(OUT, payload)
    week_count = sum(1 for x in records if x["published_at"] >= WEEK_START)
    samples = [x["title"] for x in records[:3]]
    report = {
        "official_urls": [
            "https://ggzy.yn.gov.cn/",
            "http://www.ccgp-yunnan.gov.cn/",
        ],
        "used_url": "https://ggzy.yn.gov.cn/",
        "can_collect": stop_reason in {"", "无"},
        "total": len(records),
        "week_count": week_count,
        "sample_titles": samples,
        "stop_reason": stop_reason or "无",
        "ccgp_note": "云南省政府采购网列表页后续查询需行为验证码，未绕过；采购公告改从公共资源交易平台公开列表采集。",
        "date_range": [START, END],
    }
    save_json(REPORT, report)
    log(f"wrote {OUT} total={len(records)} week={week_count} stop={report['stop_reason']}")


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    try:
        records = collect()
        write_outputs(records, "无")
    except SystemExit as e:
        reason = STOP["reason"] or str(e)
        write_outputs(records, reason)
        raise


if __name__ == "__main__":
    main()
