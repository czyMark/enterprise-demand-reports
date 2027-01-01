# -*- coding: utf-8 -*-
"""Collect public Jiangsu demand notices from jsggzy.jszwfw.gov.cn."""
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
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "cache" / "jiangsu"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_jiangsu.json"
PROGRESS = CACHE / "progress.json"
LOG = CACHE / "crawl.log"

HOST = "https://jsggzy.jszwfw.gov.cn"
LIST_URL = HOST + "/inteligentsearch/rest/esinteligentsearch/getFullTextDataNew"
SITE = "江苏省公共资源交易网"
START = SCAN_START
END = SCAN_END
GAP = 1.2
PAGE_SIZE = 10

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json,text/html,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Origin": HOST,
    "Referer": HOST + "/jyxx/tradeInfonew.html",
}
CITIES = [
    "省级", "南京市", "无锡市", "徐州市", "常州市", "苏州市",
    "南通市", "连云港市", "淮安市", "盐城市", "扬州市",
    "镇江市", "泰州市", "宿迁市",
]
DROP_WORDS = (
    "中标", "成交", "结果公示", "变更公告", "更正", "废标", "流标", "终止", "答疑", "澄清",
)
WORK_WORDS = (
    "招标范围", "采购需求", "项目概况", "建设规模", "采购内容", "服务内容", "工程概况",
    "招标内容", "项目内容", "建设内容", "项目基本情况", "简要规格", "服务要求",
    "货物名称", "工程内容", "工作内容", "采购项目",
)
STOP_MARKS = ("验证码", "请登录", "访问过于频繁", "请求过于频繁")

SOURCES = (
    {
        "key": "jsgc",
        "source_label": "建设工程",
        "business": "建设工程",
        "info_type": "招标公告",
        "category": "003001001",
        "mode": "province",
    },
    {
        "key": "jtgc",
        "source_label": "交通工程",
        "business": "交通工程",
        "info_type": "招标公告",
        "category": "003002001",
        "mode": "province",
    },
    {
        "key": "slgc",
        "source_label": "水利工程",
        "business": "水利工程",
        "info_type": "招标公告",
        "category": "003003001",
        "mode": "province",
    },
    {
        "key": "zfcg",
        "source_label": "政府采购",
        "business": "政府采购",
        "info_type": "采购公告",
        "category": "003004002",
        "mode": "province",
    },
    {
        "key": "other",
        "source_label": "其他平台",
        "business": "其他平台",
        "info_type": "招标公告",
        "category": "other",
        "mode": "other",
    },
)

SESSION = requests.Session()
SESSION.headers.update(HEADERS)
LAST_REQUEST = 0.0


class StopScan(Exception):
    pass


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def save_progress(data: dict) -> None:
    PROGRESS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def wait_gap() -> None:
    global LAST_REQUEST
    now = time.time()
    remain = GAP - (now - LAST_REQUEST)
    if remain > 0:
        time.sleep(remain)
    LAST_REQUEST = time.time()


def blocked_text(text: str) -> str | None:
    blob = text or ""
    for mark in STOP_MARKS:
        if mark in blob and "招标" not in blob[:200]:
            return mark
    if "验证码" in blob and ("请输入" in blob or "captcha" in blob.lower()):
        return "验证码"
    return None


def request(method: str, url: str, **kwargs):
    wait_gap()
    try:
        resp = SESSION.request(method, url, timeout=40, **kwargs)
    except requests.RequestException as exc:
        log(f"retry after error {url}: {exc}")
        wait_gap()
        resp = SESSION.request(method, url, timeout=40, **kwargs)
    if resp.status_code in (403, 405, 429):
        raise StopScan(f"{url} 返回 {resp.status_code}")
    mark = blocked_text(resp.text[:2000] if resp.text else "")
    if mark:
        raise StopScan(f"{url} 出现{mark}")
    return resp


def province_payload(category: str, offset: int) -> dict:
    return {
        "token": "",
        "pn": offset,
        "rn": str(PAGE_SIZE),
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title;zhuanzainew;categorynum;zhuanzai;webdate",
        "cnum": "001",
        "sort": '{"infodatepx":"0"}',
        "ssort": "title",
        "cl": 200,
        "terminal": "",
        "condition": [{"fieldName": "categorynum", "isLike": True, "likeType": 2, "equal": category}],
        "time": [{
            "fieldName": "infodatepx",
            "startTime": START + " 00:00:00",
            "endTime": END + " 23:59:59",
        }],
        "highlights": "title",
        "statistics": None,
        "unionCondition": [
            {"fieldName": "fieldvalue", "isLike": True, "likeType": 2, "equal": city}
            for city in CITIES
        ],
        "opCondition": None,
        "opType": 0,
        "accuracy": "",
        "noParticiple": "1",
        "searchRange": None,
        "isBusiness": "1",
    }


def other_payload(offset: int) -> dict:
    return {
        "token": "",
        "pn": offset,
        "rn": str(PAGE_SIZE),
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title;zhuanzainew;categorynum;zhuanzai;webdate",
        "cnum": "001",
        "sort": '{"infodatepx":"0"}',
        "ssort": "title",
        "cl": 200,
        "terminal": "",
        "condition": None,
        "time": [{
            "fieldName": "infodatepx",
            "startTime": START + " 00:00:00",
            "endTime": END + " 23:59:59",
        }],
        "highlights": "title",
        "statistics": None,
        "unionCondition": None,
        "opCondition": [
            {"conditionList": [
                {"fieldvalue": "JSTCC江苏招标电子交易平台系统"},
                {"fieldvalue": "中招联合招标采购网"},
                {"fieldvalue": "鑫智链电子交易平台"},
            ]},
            {"conditionList": [
                {"categorynum": "003001001"},
                {"categorynum": "003002001"},
                {"categorynum": "003003001"},
                {"categorynum": "003004002"},
                {"categorynum": "003004001"},
                {"categorynum": "003006001"},
            ]},
        ],
        "opType": 0,
        "accuracy": "",
        "noParticiple": "1",
        "searchRange": None,
        "isBusiness": "1",
    }


def keep_title(title: str) -> bool:
    blob = title or ""
    return not any(word in blob for word in DROP_WORDS)


def clean_text(text: str) -> str:
    value = unescape(text or "")
    value = re.sub(r"<[^>]+>", " ", value)
    value = unescape(value)
    value = value.replace("\xa0", " ").replace("\u3000", " ")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for node in soup(["script", "style", "noscript"]):
        node.decompose()
    block = soup.select_one(".ewb-trade-con") or soup.select_one(".ewb-trade-main")
    if block is None:
        return ""
    return clean_text(block.get_text(" ", strip=True))


def first_match(text: str, patterns: tuple[str, ...], limit: int = 80) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            value = clean_text(m.group(1))
            value = re.split(r"[。；;]", value)[0].strip(" ：:，,")
            if value and value not in ("/", "无", "详见"):
                return value[:limit]
    return ""


def extract_buyer(text: str) -> str:
    return first_match(text, (
        r"采购人信息.{0,40}单位名称[：:]\s*([^\n]{2,80})",
        r"招标人[为是：:]\s*([^\n，。；]{2,80})",
        r"采购人[：:]\s*([^\n，。；]{2,80})",
        r"项目业主为\s*([^\n，。；]{2,60})",
        r"招标人名称[：:]\s*([^\n，。；]{2,80})",
        r"采购单位[：:]\s*([^\n，。；]{2,80})",
    ), 80)


def extract_place(text: str) -> str:
    return first_match(text, (
        r"建设地点[：:]\s*([^\n]{2,80})",
        r"项目地点[：:]\s*([^\n]{2,80})",
        r"服务地点[：:]\s*([^\n]{2,80})",
        r"交货地点[：:]\s*([^\n]{2,80})",
        r"实施地点[：:]\s*([^\n]{2,80})",
    ), 80)


def extract_budget(text: str) -> str:
    return first_match(text, (
        r"预算金额[：:]\s*([^\n]{1,40})",
        r"合同估算价[：:]\s*([^\n]{1,40})",
        r"最高限价[（(]?如有[)）]?[：:]\s*([^\n]{1,40})",
        r"最高投标限价[：:]\s*([^\n]{1,40})",
        r"采购预算[：:]\s*([^\n]{1,40})",
        r"项目预算[：:]\s*([^\n]{1,40})",
    ), 40)


def extract_work(text: str) -> str:
    patterns = (
        r"(采购需求[：:].{10,400})",
        r"(招标范围[：:].{10,400})",
        r"(2\.2招标范围[：:].{10,400})",
        r"(建设规模[：:].{10,400})",
        r"(采购内容[：:].{10,400})",
        r"(服务内容[：:].{10,400})",
        r"(工程概况[：:].{10,400})",
        r"(项目概况.{10,400})",
        r"(招标内容[：:].{10,400})",
        r"(建设内容[：:].{10,400})",
    )
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return clean_text(m.group(1))[:400]
    return text[:280]


def has_work(text: str) -> bool:
    return any(word in (text or "") for word in WORK_WORDS)


def clip_detail(text: str) -> str:
    text = clean_text(text)
    if len(text) <= 1800:
        return text
    work = extract_work(text)
    head = text[:1800]
    if work and work[:40] not in head:
        keep = 1800 - min(len(work), 400) - 1
        return (text[:keep] + " " + work)[:1800]
    return head


def list_path(key: str, page: int) -> Path:
    folder = LIST_DIR / key
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{page:03d}.json"


def detail_path(infoid: str) -> Path:
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", infoid)
    return DETAIL_DIR / f"{safe}.html"


def fetch_list_page(source: dict, page: int) -> dict:
    path = list_path(source["key"], page)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    offset = page * PAGE_SIZE
    payload = other_payload(offset) if source["mode"] == "other" else province_payload(source["category"], offset)
    headers = {"Content-Type": "application/json;charset=utf-8"}
    resp = request("POST", LIST_URL, data=json.dumps(payload), headers=headers)
    try:
        data = resp.json()
    except Exception as exc:
        raise StopScan(f"列表不是公开 JSON：{exc}") from exc
    if data.get("status") == "error":
        raise StopScan(f"列表接口返回错误：{data.get('msg')}")
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def collect_lists() -> list[dict]:
    rows = []
    seen = set()
    for source in SOURCES:
        page = 0
        total = None
        while True:
            data = fetch_list_page(source, page)
            result = data.get("result") or {}
            records = result.get("records") or []
            if total is None:
                total = int(result.get("totalcount") or 0)
                log(f"list {source['key']} total={total}")
            for rec in records:
                title = clean_text(rec.get("titlenew") or rec.get("title") or "")
                link = rec.get("linkurl") or ""
                infoid = rec.get("infoid") or rec.get("id") or ""
                published = (rec.get("infodateformat") or rec.get("infodatepx") or "")[:10]
                if not title or not link:
                    continue
                if published < START or published > END:
                    continue
                if not keep_title(title):
                    continue
                url = urljoin(HOST, link)
                if url in seen:
                    continue
                seen.add(url)
                info_type = source["info_type"]
                cat = rec.get("categorynum") or ""
                if cat.startswith("003004"):
                    info_type = "采购公告"
                rows.append({
                    "source": source,
                    "title": title,
                    "url": url,
                    "infoid": infoid or url,
                    "published_at": published,
                    "place_hint": rec.get("zhuanzai") or rec.get("fieldvalue") or "",
                    "platform_hint": rec.get("zhuanzainew") or SITE,
                    "categorynum": cat,
                    "categoryname": rec.get("categoryname") or "",
                })
            page += 1
            if not records or page * PAGE_SIZE >= (total or 0):
                break
        log(f"list {source['key']} kept_so_far={len(rows)}")
    return rows


def fetch_detail_html(row: dict) -> str | None:
    path = detail_path(str(row["infoid"]))
    if path.exists():
        return path.read_text(encoding="utf-8", errors="ignore")
    resp = request("GET", row["url"], headers={"Accept": "text/html,*/*;q=0.8"})
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        log(f"detail skip status={resp.status_code} {row['url']}")
        return None
    html = resp.text or ""
    if "ewb-trade-con" not in html and "采购需求" not in html and "招标" not in html:
        mark = blocked_text(html[:3000])
        if mark:
            raise StopScan(f"详情页出现{mark}: {row['url']}")
        log(f"detail missing body {row['url']}")
        return None
    path.write_text(html, encoding="utf-8")
    return html


def build_item(row: dict, html: str) -> dict | None:
    text = html_to_text(html)
    if len(text) < 60 or not has_work(text):
        return None
    soup = BeautifulSoup(html, "html.parser")
    title_node = soup.select_one(".ewb-trade-h") or soup.find("h2")
    page_title = clean_text(title_node.get_text(" ", strip=True) if title_node else "")
    title = row["title"] or page_title
    if not keep_title(title):
        return None
    info_line = ""
    info_node = soup.select_one(".ewb-trade-info")
    if info_node:
        info_line = clean_text(info_node.get_text(" ", strip=True))
    published = row["published_at"]
    m = re.search(r"(20\d{2}-\d{2}-\d{2})", info_line)
    if m:
        published = m.group(1)
    if published < START or published > END:
        return None
    source = row["source"]
    info_type = source["info_type"]
    if (row.get("categorynum") or "").startswith("003004") or "采购公告" in (row.get("categoryname") or ""):
        info_type = "采购公告"
    detail = clip_detail(text)
    summary = extract_work(text)[:280]
    buyer = extract_buyer(text)
    place = extract_place(text) or row.get("place_hint") or ""
    budget = extract_budget(text)
    platform = SITE
    src_m = re.search(r"来源[：:]\s*([^\s]{2,40})", info_line)
    if src_m:
        platform = src_m.group(1)
    return {
        "site": SITE,
        "source_label": source["source_label"],
        "region": "江苏省",
        "business": source["business"],
        "info_type": info_type,
        "title": title,
        "url": row["url"],
        "detail_url": row["url"],
        "summary": summary,
        "detail": detail,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": platform,
        "published_at": published,
    }


def write_output(items: list[dict], stop_reason: str = "") -> None:
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": SITE,
        "total": len(items),
        "items": items,
    }
    if stop_reason:
        payload["stop_reason"] = stop_reason
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    stop_reason = ""
    try:
        rows = collect_lists()
        log(f"candidates after title filter: {len(rows)}")
        save_progress({"phase": "details", "candidates": len(rows), "done": 0, "kept": 0})
        for i, row in enumerate(rows, 1):
            html = fetch_detail_html(row)
            if html:
                item = build_item(row, html)
                if item:
                    items.append(item)
            if i % 20 == 0 or i == len(rows):
                log(f"details {i}/{len(rows)} kept={len(items)}")
                save_progress({"phase": "details", "candidates": len(rows), "done": i, "kept": len(items)})
                write_output(items)
        write_output(items)
        log(f"done total={len(items)}")
        save_progress({"phase": "done", "candidates": len(rows), "done": len(rows), "kept": len(items)})
    except StopScan as exc:
        stop_reason = str(exc)
        log(f"STOP {stop_reason}")
        write_output(items, stop_reason=stop_reason)
        save_progress({"phase": "stopped", "reason": stop_reason, "kept": len(items)})
        raise


if __name__ == "__main__":
    main()
