# -*- coding: utf-8 -*-
"""Collect public Chongqing demand notices from cqggzy.com HTML pages."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import json
import re
import time
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "cache" / "chongqing"
OUT = ROOT / "data" / "extra_chongqing.json"
SITE = "https://www.cqggzy.com"
SOURCE = "重庆市公共资源交易网"
START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START
LIST_GAP = 1.2
DETAIL_GAP = 1.2

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": SITE + "/",
}

LISTS = (
    {
        "trade": "014001",
        "category": "014001001",
        "business": "工程建设",
        "source_label": "工程招投标",
        "info_type": "招标公告",
    },
    {
        "trade": "014005",
        "category": "014005001",
        "business": "政府采购",
        "source_label": "政府采购",
        "info_type": "采购公告",
    },
    {
        "trade": "014012",
        "category": "014012001",
        "business": "阳光采购",
        "source_label": "阳光采购",
        "info_type": "采购公告",
    },
)

DROP_WORDS = (
    "中标",
    "成交",
    "结果公示",
    "结果公告",
    "中标公示",
    "成交公示",
    "答疑",
    "澄清",
    "变更公告",
    "变更文件",
    "【已变更】",
    "更正公告",
    "更正事项",
    "更正及延期",
    "合同公告",
    "终止公告",
    "废标",
    "流标",
    "失败公告",
    "异常公告",
    "变更",
    "更正",
    "结果",
    "终止",
)

WORK_MARKS = (
    "采购需求",
    "招标内容",
    "项目概况",
    "招标范围",
    "采购内容",
    "工程概况",
    "建设规模",
    "建设内容",
    "服务内容",
    "项目基本情况",
    "采购方式",
    "招标项目",
    "项目名称",
    "招标条件",
    "询比内容",
    "询比范围",
    "比选内容",
    "比选范围",
    "谈判内容",
    "磋商内容",
    "采购范围",
    "项目内容",
    "招标内容",
    "询价内容",
    "谈判邀请",
    "采购邀请",
    "需求明细",
    "需求公告",
    "拟采购",
)

CONTENT_MARKS = (
    "采购需求",
    "招标内容说明",
    "招标内容",
    "项目概况",
    "项目基本情况",
    "招标范围",
    "采购内容",
    "工程概况",
    "建设内容",
    "服务内容",
    "标段内容",
    "服务要求",
    "询比内容",
    "比选内容",
    "谈判内容",
    "采购范围",
    "询比范围",
    "比选范围",
    "需求明细",
    "需求公告",
)


class StopScan(Exception):
    pass


class Client:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.last = 0.0

    def get(self, url: str, gap: float) -> str:
        delay = gap - (time.time() - self.last)
        if delay > 0:
            time.sleep(delay)
        last_error = None
        response = None
        for attempt in range(3):
            try:
                response = self.session.get(url, timeout=30, allow_redirects=True)
                last_error = None
                break
            except requests.RequestException as exc:
                last_error = exc
                print("  请求重试", attempt + 1, type(exc).__name__)
                time.sleep(2)
            finally:
                self.last = time.time()
        if last_error is not None or response is None:
            raise StopScan(f"请求失败 {url}")
        if response.status_code in (403, 405, 429):
            raise StopScan(f"HTTP {response.status_code} {url}")
        if response.status_code == 404:
            return ""
        response.raise_for_status()
        response.encoding = response.apparent_encoding or "utf-8"
        text = response.text or ""
        lower = text.lower()
        if "验证码" in text and ("请输入" in text or "captcha" in lower):
            raise StopScan("页面出现验证码，停止采集，不绕过")
        if "captcha" in lower and ("请输入验证码" in text or "验证码错误" in text):
            raise StopScan("页面出现验证码，停止采集，不绕过")
        final = str(response.url or "")
        if any(mark in final.lower() for mark in ("/login", "oauth2login", "sso/login")):
            raise StopScan(f"遇到登录墙 {final}")
        if "请登录" in text and "用户登录" in text and "招标公告" not in text and "采购公告" not in text:
            raise StopScan(f"遇到登录墙 {url}")
        return text


def clean(text: str) -> str:
    value = text or ""
    for _ in range(4):
        value = unescape(value)
        if "<" not in value:
            break
        soup = BeautifulSoup(value, "html.parser")
        for node in soup(["script", "style"]):
            node.decompose()
        value = soup.get_text(" ", strip=True)
    value = unescape(value)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def clip_field(raw: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", raw or "").strip()
    for sep in ("。", "；", ";", "  "):
        idx = text.find(sep)
        if 8 <= idx <= limit:
            return text[:idx].strip(" ：:　,，;；")
    return text[:limit].strip(" ：:　,，;；")


def extract_fields(text: str) -> dict:
    fields = {}
    patterns = {
        "buyer": r"(招标人|采购人|采购单位|招标单位)[（(]?[^：:]{0,8}[)）]?\s*[:：为]\s*(.{2,80})",
        "place": r"(工程地点|建设地点|项目地点|实施地点|交货地点|服务地点)\s*[:：]\s*(.{2,80})",
        "budget": r"(预算金额|最高限价|投资总额|估算金额|合同估算价|招标控制价|采购估算金额)[（(]?[^：:]{0,16}[)）]?\s*[:：]?\s*([0-9.,，]+\s*万?元?)",
        "content": r"(招标内容说明|招标内容|采购需求|采购内容|招标范围|建设内容)\s*[:：]\s*(.{4,240})",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            raw = match.group(2)
            if key == "budget":
                fields[key] = raw.strip()
            elif key == "buyer":
                fields[key] = re.split(r"[，,。；;]|采购经办人|招标代理|代理机构|地址|电话", raw, maxsplit=1)[0]
                fields[key] = clip_field(fields[key], 60)
            else:
                fields[key] = clip_field(raw, 180 if key == "content" else 80)
    if not fields.get("content"):
        match = re.search(r"项目概况(?:与招标范围|与建设规模)?\s*[:：]?\s*(.{8,240})", text)
        if match:
            fields["content"] = clip_field(match.group(1), 180)
    return fields


def useful_excerpt(text: str) -> str:
    compact = re.sub(r"\s+", " ", text or "").strip()
    if not compact:
        return ""
    start = 0
    for mark in CONTENT_MARKS:
        idx = compact.find(mark)
        if idx >= 0:
            start = idx
            break
    excerpt = compact[start : start + 900]
    if start == 0:
        excerpt = compact[:900]
    return excerpt.strip()


def keep_title(title: str) -> bool:
    blob = title or ""
    return not any(word in blob for word in DROP_WORDS)


def list_url(trade: str, category: str, page: int) -> str:
    query = urlencode(
        {
            "categoryNum": category,
            "date": "range",
            "startDate": START,
            "endDate": END,
            "pageNum": str(page),
        }
    )
    return f"{SITE}/trade/{trade}?{query}"


def resolve(parsed, idx, seen=None):
    if seen is None:
        seen = {}
    if not isinstance(idx, int) or idx < 0 or idx >= len(parsed):
        return idx
    if idx in seen:
        return seen[idx]
    val = parsed[idx]
    if isinstance(val, list):
        if val and isinstance(val[0], str) and val[0] in (
            "ShallowReactive",
            "Reactive",
            "Ref",
            "ShallowRef",
            "EmptyRef",
        ):
            return resolve(parsed, val[1], seen) if len(val) > 1 else None
        out = []
        seen[idx] = out
        for item in val:
            out.append(resolve(parsed, item, seen) if isinstance(item, int) else item)
        return out
    if isinstance(val, dict):
        out = {}
        seen[idx] = out
        for key, item in val.items():
            out[key] = resolve(parsed, item, seen) if isinstance(item, int) else item
        return out
    return val


def parse_list(html: str, trade: str) -> dict:
    match = re.search(r'id="__NUXT_DATA__">(.*?)</script>', html or "", re.S)
    if not match:
        return {"total": 0, "rows": []}
    parsed = json.loads(match.group(1))
    data = None
    for item in parsed:
        if isinstance(item, dict) and any(str(k).startswith("page-component-search") for k in item):
            data = item
            break
    if not data:
        return {"total": 0, "rows": []}
    search_key = [k for k in data if str(k).startswith("page-component-search")][0]
    search = resolve(parsed, data[search_key]) or {}
    records = search.get("records") or []
    total = int(search.get("totalcount") or 0)
    rows = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        title = str(rec.get("titlenew") or rec.get("title") or "").strip()
        infoid = str(rec.get("infoid") or rec.get("infoId") or "").strip()
        category = str(rec.get("categorynum") or "").strip()
        published = str(rec.get("webdate") or rec.get("infodate") or rec.get("pubinwebdate") or "")[:10]
        if not title or not infoid or not published:
            continue
        url = f"{SITE}/trade/{trade}/{infoid}"
        if category:
            url += f"?categoryNum={category}"
        rows.append(
            {
                "title": title,
                "url": url,
                "infoid": infoid,
                "published_at": published,
                "categorynum": category,
                "buyer": str(rec.get("companyname") or "").strip(),
                "place": str(rec.get("infoc") or "").strip(),
                "list_content": clean(str(rec.get("content") or "")),
            }
        )
    return {"total": total, "rows": rows}


def detail_body(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for node in soup(["script", "style", "noscript"]):
        node.decompose()
    node = (
        soup.select_one(".app-detail")
        or soup.select_one(".wrap-post")
        or soup.select_one(".detail-wrapper")
    )
    if node:
        return clean(str(node))
    chunks = []
    heading = soup.select_one(".gonggaotitle")
    if heading:
        chunks.append(heading.get_text(" ", strip=True))
    for block in soup.select(".titleStr, .content"):
        text = block.get_text(" ", strip=True)
        if text:
            chunks.append(text)
    if chunks:
        return clean(" ".join(chunks))
    main = soup.select_one("section") or soup.body
    return clean(str(main) if main else html)


def parse_detail(html: str, fallback_title: str) -> dict:
    soup = BeautifulSoup(html or "", "html.parser")
    title = fallback_title
    heading = (
        soup.select_one(".gonggaotitle")
        or soup.select_one(".detail-wrapper .font-bold")
        or soup.select_one("h1")
        or soup.select_one("h2")
    )
    if heading:
        text = heading.get_text(" ", strip=True)
        if text:
            title = text
    elif soup.title:
        page_title = soup.title.get_text(" ", strip=True)
        if page_title and "重庆市公共资源交易网" not in page_title:
            title = page_title
    body = detail_body(html)
    fields = extract_fields(body)
    excerpt = useful_excerpt(body)
    parts = []
    if fields.get("buyer"):
        parts.append("采购/招标人：" + fields["buyer"])
    if fields.get("place"):
        parts.append("地点：" + fields["place"])
    if fields.get("content"):
        parts.append("内容：" + fields["content"])
    if fields.get("budget"):
        parts.append("金额：" + fields["budget"])
    if excerpt:
        parts.append(excerpt)
    work = " ".join(parts).strip() or body[:1800]
    empty = body.strip() in ("", "暂无内容")
    has_party = any(word in body for word in ("采购人", "招标人", "比选人", "询比人", "项目业主"))
    has_scope = any(word in body for word in ("范围", "内容", "项目", "工程", "服务", "货物"))
    has_work = (not empty) and len(body) >= 80 and (
        any(mark in body for mark in WORK_MARKS) or (has_party and has_scope)
    )
    return {
        "title": title,
        "detail": work[:1800],
        "summary": (fields.get("content") or excerpt or body)[:320],
        "buyer": fields.get("buyer") or "",
        "place": fields.get("place") or "",
        "budget": fields.get("budget") or "",
        "body_len": len(body),
        "has_work": has_work,
        "body": body,
    }


def in_window(day: str) -> bool:
    return START <= day <= END


def choose_info_type(default: str, title: str, business: str) -> str:
    blob = title or ""
    if business == "工程建设":
        return "招标公告"
    if any(word in blob for word in ("招标公告", "公开招标")) and "采购公告" not in blob:
        return "招标公告"
    return default


def collect_lists(client: Client) -> list[dict]:
    rows = []
    seen = set()
    for spec in LISTS:
        trade = spec["trade"]
        category = spec["category"]
        print("列表", spec["source_label"], category)
        page = 1
        total = None
        while page <= 200:
            url = list_url(trade, category, page)
            cache = CACHE / "lists" / category / f"{page:03d}.html"
            html = cache.read_text(encoding="utf-8", errors="ignore") if cache.exists() else ""
            if not html:
                html = client.get(url, LIST_GAP)
                if html:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text(html, encoding="utf-8")
            if not html:
                break
            parsed = parse_list(html, trade)
            if total is None:
                total = parsed["total"]
                print("  窗口总数", total)
            batch = parsed["rows"]
            if not batch:
                break
            kept = 0
            older = 0
            for row in batch:
                if not in_window(row["published_at"]):
                    older += 1
                    continue
                if not keep_title(row["title"]):
                    continue
                if row["url"] in seen:
                    continue
                seen.add(row["url"])
                row.update(spec)
                rows.append(row)
                kept += 1
            print(f"  {page} 保留 {kept} 窗口外 {older}")
            if total and page * 12 >= total:
                break
            if older == len(batch):
                break
            page += 1
    return rows


def enrich(client: Client, rows: list[dict]) -> list[dict]:
    items = []
    total = len(rows)
    for index, row in enumerate(rows, start=1):
        cache = CACHE / "details" / f"{row['infoid']}.html"
        html = cache.read_text(encoding="utf-8", errors="ignore") if cache.exists() else ""
        if not html:
            html = client.get(row["url"], DETAIL_GAP)
            if html:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(html, encoding="utf-8")
        if not html:
            print("  跳过无正文", row["title"])
            continue
        detail = parse_detail(html, row["title"])
        if not keep_title(detail["title"]):
            print("  跳过非需求", detail["title"])
            continue
        if detail["body_len"] < 80 or not detail["has_work"] or not detail["detail"]:
            print("  跳过无工作内容", row["title"])
            continue
        buyer = detail["buyer"] or row.get("buyer") or ""
        place = detail["place"] or row.get("place") or ""
        items.append(
            {
                "site": SOURCE,
                "source_label": row["source_label"],
                "region": "重庆市",
                "business": row["business"],
                "info_type": choose_info_type(row["info_type"], detail["title"] or row["title"], row["business"]),
                "title": row["title"] or detail["title"],
                "url": row["url"],
                "detail_url": row["url"],
                "summary": detail["summary"],
                "detail": detail["detail"][:1800],
                "buyer": buyer,
                "place": place,
                "budget": detail["budget"],
                "platform": SOURCE,
                "published_at": row["published_at"],
            }
        )
        if index % 20 == 0 or index == total:
            print(f"  详情 {index}/{total} 有效 {len(items)}")
    return items


def write_output(items: list[dict], stop_reason: str = "") -> None:
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": SOURCE,
        "total": len(items),
        "items": items,
    }
    if stop_reason:
        payload["stop_reason"] = stop_reason
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    week = sum(1 for item in items if item.get("published_at", "") >= WEEK_START)
    print("写出", OUT, "total", len(items), "week", week)
    if items:
        print("样例", items[0]["title"])
    if stop_reason:
        print("停止原因", stop_reason)


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    client = Client()
    items = []
    try:
        rows = collect_lists(client)
        print("列表保留", len(rows))
        items = enrich(client, rows)
        write_output(items)
    except StopScan as exc:
        write_output(items, str(exc))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
