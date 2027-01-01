# -*- coding: utf-8 -*-
"""Collect public Henan tender/procurement notices into data/extra_henan.json."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import json
import math
import re
import time
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "cache" / "henan"
OUT = ROOT / "data" / "extra_henan.json"
START = __import__('datetime').date.fromisoformat(SCAN_START)
END = __import__('datetime').date.fromisoformat(SCAN_END)
LIST_GAP = 1.15
DETAIL_GAP = 1.15
PAGE_SIZE = 8
MAX_FREE_PAGES = 6

GGZY_HOST_HTTP = "http://hnsggzyjy.henan.gov.cn"
GGZY_HOST = "https://hnsggzyjy.henan.gov.cn"
GGZY_LIST = GGZY_HOST_HTTP + "/EpointWebBuilder/rest/frontAppCustomAction/getPageInfoListNewYzm"
GGZY_SITE_GUID = "7eb5f7f1-9041-43ad-8e13-8fcb82ea831a"
ZFCG_HOST = "https://zfcg.henan.gov.cn"

CITIES = (
    ("4100", "省本级"),
    ("4108", "焦作"),
    ("4107", "新乡"),
    ("4110", "许昌"),
    ("4112", "三门峡"),
)
GGZY_LISTS = (
    ("002001001", "工程建设", "招标公告"),
    ("002002001", "政府采购", "采购公告"),
)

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
    "采购意向",
    "合同公告",
    "失败公告",
    "异常公告",
    "单一来源",
    "国泰测试",
    "请勿报名",
    "系统测试",
)
WORK_MARKS = (
    "采购需求",
    "招标内容",
    "项目概况",
    "项目基本情况",
    "招标范围",
    "采购内容",
    "工程概况",
    "标段内容",
    "服务要求",
    "建设规模",
    "建设内容",
    "项目名称",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/json,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


class StopScan(Exception):
    pass


def daterange(start: date, end: date):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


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


def keep_title(title: str) -> bool:
    blob = title or ""
    return not any(word in blob for word in DROP_WORDS)


def has_work(text: str) -> bool:
    blob = text or ""
    if len(blob) < 80:
        return False
    return any(mark in blob for mark in WORK_MARKS) or len(blob) >= 200


def clip_field(value: str, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", value or "").strip(" ：:　")
    return text[:limit].strip(" ：:　,，;；")


def extract_fields(text: str) -> dict:
    fields = {}
    patterns = {
        "buyer": r"(招标人|采购人|采购单位|招标单位)[（(]?[^：:]{0,8}[)）]?\s*[:：为]\s*(.{2,80})",
        "place": r"(工程地点|建设地点|项目地点|实施地点|交货地点)\s*[:：]\s*(.{2,80})",
        "budget": r"(预算金额|最高限价|投资总额|本次招标工程投资额|合同估算价|招标控制价|采购预算)[（(]?[^：:]{0,12}[)）]?\s*[:：]?\s*([0-9.,，]+\s*万?元?)",
        "content": r"(招标内容说明|招标内容|采购需求|采购内容|招标范围|建设规模|建设内容)\s*[:：]\s*(.{4,240})",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            raw = match.group(2)
            fields[key] = raw.strip() if key == "budget" else clip_field(raw, 160 if key == "content" else 60)
    if not fields.get("content"):
        match = re.search(r"项目概况\s*[:：]?\s*(.{8,240})", text)
        if match:
            fields["content"] = clip_field(match.group(1), 160)
    return fields


def excerpt(text: str) -> str:
    compact = re.sub(r"\s+", " ", text or "").strip()
    start = 0
    for mark in WORK_MARKS:
        idx = compact.find(mark)
        if idx >= 0:
            start = idx
            break
    return compact[start : start + 900].strip()


def info_type_of(title: str, default: str) -> str:
    blob = title or ""
    if any(word in blob for word in ("竞争性磋商", "竞争性谈判", "询价", "采购公告")):
        return "采购公告"
    if "招标公告" in blob or "公开招标" in blob or "邀请招标" in blob:
        return "招标公告"
    return default


class Client:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.last = {}

    def wait(self, host: str, gap: float) -> None:
        last = self.last.get(host, 0.0)
        delay = gap - (time.time() - last)
        if delay > 0:
            time.sleep(delay)

    def mark(self, host: str) -> None:
        self.last[host] = time.time()

    def request(self, method: str, url: str, host: str, gap: float, **kwargs) -> requests.Response:
        last_error = None
        response = None
        for attempt in range(3):
            self.wait(host, gap)
            try:
                response = self.session.request(method, url, timeout=40, **kwargs)
                last_error = None
            except requests.RequestException as exc:
                last_error = exc
                print("  重试", attempt + 1, type(exc).__name__, url, flush=True)
                time.sleep(2)
                continue
            finally:
                self.mark(host)
            if response.status_code in (403, 405, 429):
                raise StopScan(f"HTTP {response.status_code} {url}")
            if response.status_code >= 500 and attempt < 2:
                print("  重试", attempt + 1, f"HTTP {response.status_code}", url, flush=True)
                time.sleep(2)
                continue
            text = response.text or ""
            if response.status_code == 200 and "验证码" in text and ("请输入" in text or "captcha" in text.lower() or "pageVerify" in text):
                raise StopScan(f"页面出现验证码，停止采集，不绕过 {url}")
            return response
        if last_error is not None or response is None:
            raise StopScan(f"请求失败 {url} {last_error}")
        return response


def ggzy_list_cache(category: str, city: str, start: str, end: str, page: int) -> Path:
    folder = CACHE / "ggzy" / "lists" / category / city / f"{start}_{end}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{page:03d}.json"


def zfcg_list_cache(bz: str, page: int, page_size: int = 16) -> Path:
    folder = CACHE / "zfcg" / "lists" / f"bz{bz}_ps{page_size}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{page:03d}.html"


def detect_page_size(html: str) -> int:
    block = html or ""
    idx = block.find('class="pager"')
    if idx >= 0:
        block = block[idx : idx + 2500]
    match = re.search(r"pageSize=(\d+)", block)
    if match:
        return int(match.group(1))
    return 0


def fetch_ggzy_page(client: Client, category: str, city: str, start: str, end: str, page: int) -> dict:
    path = ggzy_list_cache(category, city, start, end, page)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    if page >= MAX_FREE_PAGES:
        raise StopScan(f"河南省公共资源交易中心列表第 {page + 1} 页起需要验证码，停止采集，不绕过")
    payload = {
        "siteGuid": GGZY_SITE_GUID,
        "categoryNum": category,
        "kw": "",
        "startDate": start,
        "endDate": end,
        "pageIndex": page,
        "pageSize": PAGE_SIZE,
        "jytype": "",
        "YZM": "",
        "ImgGuid": "",
        "xiaqucode": city,
    }
    response = client.request(
        "POST",
        GGZY_LIST,
        "ggzy",
        LIST_GAP,
        data=payload,
        headers={
            "X-Requested-With": "XMLHttpRequest",
            "Origin": GGZY_HOST_HTTP,
            "Referer": GGZY_HOST_HTTP + "/jyxx/transaction_notice.html",
        },
    )
    if response.status_code != 200:
        raise StopScan(f"列表 HTTP {response.status_code} {GGZY_LIST}")
    try:
        data = response.json()
    except ValueError as exc:
        raise StopScan(f"列表未返回 JSON {exc}")
    text = json.dumps(data, ensure_ascii=False)
    if "验证码" in text or "YZM" in text and "错误" in text:
        raise StopScan("列表接口出现验证码，停止采集，不绕过")
    custom = data.get("custom") or {}
    path.write_text(json.dumps(custom, ensure_ascii=False), encoding="utf-8")
    return custom


def collect_ggzy_range(client: Client, category: str, city: str, start: date, end_exclusive: date) -> list[dict]:
    start_s = start.isoformat()
    end_s = end_exclusive.isoformat()
    first = fetch_ggzy_page(client, category, city, start_s, end_s, 0)
    count = int(first.get("count") or 0)
    rows = list(first.get("infodata") or [])
    if count <= 0:
        return []
    pages = math.ceil(count / PAGE_SIZE)
    if pages > MAX_FREE_PAGES:
        if (end_exclusive - start).days <= 1:
            raise StopScan(
                f"河南省公共资源交易中心 {category}/{city} {start_s} 单日 {count} 条，超过免验证码页数，停止采集，不绕过"
            )
        print(f"  拆日 {category} {city} {start_s}~{end_s} count={count}")
        split = []
        day = start
        while day < end_exclusive:
            split.extend(collect_ggzy_range(client, category, city, day, day + timedelta(days=1)))
            day += timedelta(days=1)
        return split
    for page in range(1, pages):
        data = fetch_ggzy_page(client, category, city, start_s, end_s, page)
        rows.extend(data.get("infodata") or [])
    return rows


def parse_zfcg_list(html: str) -> tuple[list[dict], int]:
    soup = BeautifulSoup(html or "", "html.parser")
    rows = []
    for li in soup.select("div.List2 li"):
        link = li.select_one("a")
        date_node = li.select_one("span.Gray")
        buyer_node = li.select_one("span.Blue")
        if not link:
            continue
        href = link.get("href") or ""
        title = link.get_text(" ", strip=True)
        published = (date_node.get_text(strip=True) if date_node else "")[:10]
        buyer = buyer_node.get_text(strip=True) if buyer_node else ""
        if not href or not title or not published:
            continue
        rows.append(
            {
                "title": title,
                "url": urljoin(ZFCG_HOST, href),
                "published_at": published,
                "buyer": buyer,
            }
        )
    last_page = 1
    last = soup.select_one("li.lastPage a")
    if last and last.get("href"):
        match = re.search(r"pageNo=(\d+)", last.get("href") or "")
        if match:
            last_page = int(match.group(1))
    info = soup.select_one("li.pageInfo")
    if info:
        match = re.search(r"共\s*(\d+)\s*页", info.get_text())
        if match:
            last_page = int(match.group(1))
    next_href = ""
    nxt = soup.select_one("li.nextPage a")
    if nxt and nxt.get("href"):
        next_href = nxt.get("href") or ""
    return rows, last_page, next_href


def fetch_zfcg_url(client: Client, url: str, cache_path: Path, refresh: bool = False) -> str:
    if cache_path.exists() and not refresh:
        html = cache_path.read_text(encoding="utf-8")
        if "采购公告" in html and "List2" in html and 'class="pager"' in html:
            return html
    html = ""
    for attempt in range(4):
        response = client.request("GET", url, "zfcg", LIST_GAP)
        if response.status_code != 200:
            raise StopScan(f"政府采购网列表 HTTP {response.status_code} {url}")
        response.encoding = "utf-8"
        html = response.text or ""
        if 'class="pager"' in html and "List2" in html:
            break
        print(f"  列表页不完整，重取 {attempt + 1} {url}", flush=True)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if 'class="pager"' in html:
        cache_path.write_text(html, encoding="utf-8")
    return html


def collect_zfcg_lists(client: Client) -> list[dict]:
    kept = []
    seen_urls = set()
    for bz, label in (("1", "省级"), ("2", "市县")):
        print("zfcg 列表", label, flush=True)
        url = f"{ZFCG_HOST}/henan/list2?channelCode=0101&pageNo=1&pageSize=16&bz={bz}&gglx=0"
        page = 1
        seen_pages = set()
        while page <= 220:
            cache_path = CACHE / "zfcg" / "lists" / f"bz{bz}" / f"{page:03d}.html"
            html = fetch_zfcg_url(client, url, cache_path)
            rows, last_page, next_href = parse_zfcg_list(html)
            if not rows:
                print("  空页", page, flush=True)
                break
            page_key = rows[0]["url"] + "|" + rows[-1]["url"]
            if page_key in seen_pages:
                print("  列表页重复，停止该栏目", flush=True)
                break
            seen_pages.add(page_key)
            older = 0
            new_rows = 0
            page_dates = []
            for row in rows:
                try:
                    published = datetime.strptime(row["published_at"], "%Y-%m-%d").date()
                except ValueError:
                    continue
                page_dates.append(published)
                if published < START:
                    older += 1
                    continue
                if published > END:
                    continue
                if not keep_title(row["title"]):
                    continue
                if row["url"] in seen_urls:
                    continue
                seen_urls.add(row["url"])
                row["source_label"] = label
                row["business"] = "政府采购"
                row["info_type"] = info_type_of(row["title"], "采购公告")
                row["site"] = "河南省政府采购网"
                row["platform"] = "河南省政府采购网"
                kept.append(row)
                new_rows += 1
            oldest = min(page_dates).isoformat() if page_dates else "-"
            newest = max(page_dates).isoformat() if page_dates else "-"
            print(
                f"  {label} 第{page}页 条数{len(rows)} 新增{new_rows} 日期{newest}~{oldest} 早于范围{older} 末页{last_page}",
                flush=True,
            )
            if older == len(rows):
                break
            if next_href:
                url = urljoin(ZFCG_HOST + "/henan/", next_href)
            elif page_dates and min(page_dates) >= START:
                url = (
                    f"{ZFCG_HOST}/henan/list2?channelCode=0101&pageNo={page + 1}"
                    f"&pageSize=16&bz={bz}&gglx=0"
                )
                print(f"  {label} 第{page}页无下一页链接，改用 pageNo={page + 1}", flush=True)
            else:
                break
            page += 1
    return kept


def decode_response(response: requests.Response) -> str:
    raw = response.content or b""
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def fetch_ggzy_detail(client: Client, rel: str) -> str:
    key = rel.strip("/").replace("/", "_")
    path = CACHE / "ggzy" / "details" / f"{key}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path.read_text(encoding="utf-8")
    url = GGZY_HOST_HTTP + rel
    response = client.request("GET", url, "ggzy", DETAIL_GAP)
    if response.status_code == 404:
        return ""
    if response.status_code != 200:
        print(f"  跳过详情 HTTP {response.status_code} {url}", flush=True)
        return ""
    html = decode_response(response)
    path.write_text(html, encoding="utf-8")
    return html


def fetch_zfcg_detail(client: Client, url: str) -> str:
    match = re.search(r"infoId=(\d+)", url)
    info_id = match.group(1) if match else re.sub(r"\W+", "_", url)
    html_path = CACHE / "zfcg" / "details" / f"{info_id}.html"
    cms_path = CACHE / "zfcg" / "cms" / f"{info_id}.htm"
    html_path.parent.mkdir(parents=True, exist_ok=True)
    cms_path.parent.mkdir(parents=True, exist_ok=True)
    if cms_path.exists():
        return cms_path.read_text(encoding="utf-8")
    if html_path.exists():
        html = html_path.read_text(encoding="utf-8")
    else:
        response = client.request("GET", url, "zfcg", DETAIL_GAP)
        if response.status_code == 404:
            return ""
        if response.status_code != 200:
            print(f"  跳过详情 HTTP {response.status_code} {url}", flush=True)
            return ""
        html = decode_response(response)
        html_path.write_text(html, encoding="utf-8")
    cms_match = re.search(r'\$\.get\("([^"]+\.htm)"', html)
    if not cms_match:
        return html
    cms_url = urljoin(ZFCG_HOST, cms_match.group(1))
    response = client.request("GET", cms_url, "zfcg", DETAIL_GAP)
    if response.status_code == 404:
        return html
    if response.status_code != 200:
        print(f"  跳过详情正文 HTTP {response.status_code} {cms_url}", flush=True)
        return html
    body = decode_response(response)
    cms_path.write_text(body, encoding="utf-8")
    return body


def parse_detail_html(html: str, fallback_title: str) -> dict:
    soup = BeautifulSoup(html or "", "html.parser")
    title = fallback_title
    heading = soup.select_one(".title-text") or soup.select_one("h1") or soup.select_one("h2")
    if heading:
        text = heading.get_text(" ", strip=True)
        if text and len(text) > 4:
            title = re.sub(r"^\[.*?\]", "", text).strip() or fallback_title
    body_node = (
        soup.select_one(".text.detail-list")
        or soup.select_one("table.Content")
        or soup.select_one("#print-content")
        or soup.select_one(".Content")
        or soup.select_one("#content")
    )
    body = clean(str(body_node) if body_node else html)
    fields = extract_fields(body)
    summary = excerpt(body)
    parts = []
    if fields.get("buyer"):
        parts.append("采购/招标人：" + fields["buyer"])
    if fields.get("place"):
        parts.append("地点：" + fields["place"])
    if fields.get("content"):
        parts.append("内容：" + fields["content"])
    if fields.get("budget"):
        parts.append("金额：" + fields["budget"])
    if summary:
        parts.append(summary)
    work = " ".join(parts).strip() or body[:1800]
    return {
        "title": title or fallback_title,
        "detail": work[:1800],
        "summary": (fields.get("content") or summary or body)[:320],
        "buyer": fields.get("buyer") or "",
        "place": fields.get("place") or "",
        "budget": fields.get("budget") or "",
        "body": body,
    }


def collect_ggzy(client: Client) -> list[dict]:
    items = []
    end_exclusive = END + timedelta(days=1)
    for category, business, default_type in GGZY_LISTS:
        for city, city_name in CITIES:
            print("ggzy 列表", business, city_name, flush=True)
            rows = collect_ggzy_range(client, category, city, START, end_exclusive)
            print("  条数", len(rows), flush=True)
            for row in rows:
                title = (row.get("title") or "").strip()
                published = (row.get("infodate") or "")[:10]
                rel = row.get("infourl") or ""
                if not title or not published or not rel:
                    continue
                try:
                    day = datetime.strptime(published, "%Y-%m-%d").date()
                except ValueError:
                    continue
                if day < START or day > END:
                    continue
                if not keep_title(title):
                    continue
                items.append(
                    {
                        "site": "河南省公共资源交易中心",
                        "source_label": business,
                        "region": "河南省",
                        "business": business,
                        "info_type": info_type_of(title, default_type),
                        "title": title,
                        "url": GGZY_HOST + rel,
                        "detail_url": GGZY_HOST + rel,
                        "rel": rel,
                        "buyer": "",
                        "place": city_name if city_name != "省本级" else "河南省",
                        "budget": "",
                        "platform": "河南省公共资源交易中心",
                        "published_at": published,
                        "kind": "ggzy",
                    }
                )
    return items


def enrich(client: Client, rows: list[dict]) -> list[dict]:
    out = []
    seen = set()
    for idx, row in enumerate(rows, 1):
        key = re.sub(r"\s+", "", row["title"]) + "|" + row["published_at"]
        if key in seen:
            continue
        print(f"详情 {idx}/{len(rows)} {row['published_at']} {row['title'][:40]}", flush=True)
        if row["kind"] == "ggzy":
            html = fetch_ggzy_detail(client, row["rel"])
        else:
            html = fetch_zfcg_detail(client, row["url"])
        parsed = parse_detail_html(html, row["title"])
        if not has_work(parsed["body"]):
            print("  跳过无工作内容")
            continue
        seen.add(key)
        item = {
            "site": row["site"],
            "source_label": row["source_label"],
            "region": "河南省",
            "business": row["business"],
            "info_type": row["info_type"],
            "title": row["title"],
            "url": row["url"],
            "detail_url": row.get("detail_url") or row["url"],
            "summary": parsed["summary"],
            "detail": parsed["detail"],
            "buyer": parsed["buyer"] or row.get("buyer") or "",
            "place": parsed["place"] or row.get("place") or "",
            "budget": parsed["budget"] or "",
            "platform": row["platform"],
            "published_at": row["published_at"],
        }
        out.append(item)
    out.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    return out


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    client = Client()
    stop_reason = ""
    items = []
    try:
        ggzy_rows = collect_ggzy(client)
        zfcg_rows = collect_zfcg_lists(client)
        for row in zfcg_rows:
            row["kind"] = "zfcg"
            row["region"] = "河南省"
            row["detail_url"] = row["url"]
            row["place"] = ""
            row["budget"] = ""
        print("列表合计 ggzy", len(ggzy_rows), "zfcg", len(zfcg_rows), flush=True)
        items = enrich(client, ggzy_rows + zfcg_rows)
    except StopScan as exc:
        stop_reason = str(exc)
        print("停止", stop_reason, flush=True)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "河南省公共资源交易中心、河南省政府采购网",
        "total": len(items),
        "items": items,
    }
    if stop_reason:
        payload["stop_reason"] = stop_reason
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    week_start = date(2026, 12, 28)
    week_n = sum(1 for item in items if item.get("published_at", "") >= week_start.isoformat())
    print("写出", OUT, "total", len(items), "week", week_n, flush=True)
    if items:
        print("样例", items[0]["title"], flush=True)
    if stop_reason:
        print("停止原因", stop_reason, flush=True)


if __name__ == "__main__":
    main()
