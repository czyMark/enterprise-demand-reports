# -*- coding: utf-8 -*-
"""Collect Jilin public demand notices into data/extra_jilin.json. Temporary helper."""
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
import time
from datetime import date, datetime
from html import unescape
from pathlib import Path
from urllib.parse import quote, urlparse

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "cache" / "jilin"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_jilin.json"
STATUS = CACHE / "collect_status.json"

START = __import__('datetime').date.fromisoformat(SCAN_START)
END = __import__('datetime').date.fromisoformat(SCAN_END)
WEEK_START = __import__('datetime').date.fromisoformat(SCAN_WEEK_START)
GAP = 1.15
PAGE_SIZE = 50

SITE_NAME = "吉林省公共资源交易公共服务平台"
SOURCE = "吉林省公共资源交易公共服务平台"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/json,text/javascript,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://www.jl.gov.cn/ggzy/",
}

LISTS = (
    {
        "slug": "zfcg",
        "tType": "政府采购",
        "iType": "采购公告",
        "source_label": "政府采购",
        "business": "政府采购",
        "info_type": "采购公告",
        "list_url": "https://www.jl.gov.cn/ggzy/zfcg/cggg/",
    },
    {
        "slug": "gcjs",
        "tType": "工程建设",
        "iType": "招标公告",
        "source_label": "工程建设",
        "business": "工程建设",
        "info_type": "招标公告",
        "list_url": "https://www.jl.gov.cn/ggzy/gcjs/zbgg/",
    },
)

DROP_TITLE = (
    "中标",
    "成交公告",
    "成交公示",
    "成交结果",
    "结果公告",
    "结果公示",
    "变更公告",
    "变更公示",
    "更正公告",
    "更正事项",
    "废标",
    "流标",
    "终止公告",
    "终止采购",
    "答疑",
    "澄清",
    "暂停公告",
    "延期公告",
    "合同公示",
    "合同公告",
    "单一来源",
)

WORK_MARKS = (
    "采购需求",
    "招标内容",
    "招标范围",
    "项目概况",
    "项目基本情况",
    "采购内容",
    "工程概况",
    "建设内容",
    "建设规模",
    "简要规格",
    "服务内容",
    "服务要求",
    "标段内容",
    "招标范围及",
    "工程规模",
)

session = requests.Session()
session.headers.update(HEADERS)
last_host: dict[str, float] = {}


class StopScan(Exception):
    pass


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def wait_host(url: str) -> None:
    host = urlparse(url).netloc
    prev = last_host.get(host, 0.0)
    delay = GAP - (time.time() - prev)
    if delay > 0:
        time.sleep(delay)


def mark_host(url: str) -> None:
    last_host[urlparse(url).netloc] = time.time()


def https_url(url: str) -> str:
    text = (url or "").strip().replace("http://ceshi5.jl.gov.cn/", "https://www.jl.gov.cn/")
    if text.startswith("http://www.jl.gov.cn/"):
        return "https://" + text[len("http://") :]
    if text.startswith("http://jl.gov.cn/"):
        return "https://www." + text[len("http://") :]
    return text


def parse_day(ts: str) -> date | None:
    text = (ts or "").strip().replace(".", "-")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_payload(text: str) -> dict:
    raw = (text or "").strip()
    m = re.match(r"^result\((.*)\)\s*;?\s*$", raw, re.S)
    if m:
        raw = m.group(1)
    return json.loads(raw)


def looks_blocked(text: str) -> str:
    blob = text or ""
    low = blob.lower()
    if "验证码" in blob and ("请输入" in blob or "captcha" in low):
        return "页面出现验证码，停止采集，不绕过"
    if "请先登录" in blob or "用户登录" in blob and "密码" in blob:
        return "页面出现登录墙，停止采集"
    return ""


def request_get(url: str, cache_path: Path, reuse: bool = True) -> tuple[int, str]:
    if reuse and cache_path.exists() and cache_path.stat().st_size > 0:
        raw = cache_path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        return 200, text
    wait_host(url)
    try:
        resp = session.get(url, timeout=40)
    finally:
        mark_host(url)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(resp.content)
    if resp.status_code in (403, 405, 429):
        raise StopScan(f"HTTP {resp.status_code} {url}")
    resp.encoding = "utf-8"
    text = resp.text or ""
    reason = looks_blocked(text)
    if reason:
        raise StopScan(f"{reason}: {url}")
    return resp.status_code, text


def keep_title(title: str) -> bool:
    blob = title or ""
    return not any(word in blob for word in DROP_TITLE)


def clean_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    text = unescape(text)
    text = text.replace("\xa0", " ").replace("\u3000", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_field(text: str, patterns: tuple[str, ...], maxlen: int = 80) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            value = re.sub(r"\s+", " ", m.group(1)).strip(" ：:。；;，,")
            if value:
                return value[:maxlen]
    return ""


def has_work(text: str) -> bool:
    if len(text) < 80:
        return False
    return any(mark in text for mark in WORK_MARKS)


def summary_of(text: str) -> str:
    for mark in WORK_MARKS:
        idx = text.find(mark)
        if idx >= 0:
            return text[idx : idx + 220].strip()
    return text[:220].strip()


def parse_detail(html: str, fallback_title: str, fallback_day: str) -> dict:
    soup = BeautifulSoup(html or "", "html.parser")
    title_node = soup.select_one("h3.ewb-article-tt") or soup.select_one("meta[name=ArticleTitle]")
    if title_node and title_node.name == "meta":
        title = (title_node.get("content") or "").strip()
    elif title_node:
        title = title_node.get_text(" ", strip=True)
    else:
        title = fallback_title
    date_text = fallback_day
    src = soup.select_one(".ewb-article-sources")
    if src:
        m = re.search(r"信息时间：\s*(\d{4}-\d{2}-\d{2})", src.get_text(" ", strip=True))
        if m:
            date_text = m.group(1)
    body = soup.select_one(".ewb-article-info") or soup.select_one(".ewb-article")
    detail = clean_text(str(body) if body else html)
    if title and detail.startswith(title):
        pass
    buyer = extract_field(
        detail,
        (
            r"采购人信息.{0,40}?名\s*称[:：]\s*([^\s。；;]{2,60})",
            r"招标人信息.{0,40}?名\s*称[:：]\s*([^\s。；;]{2,60})",
            r"采购人[:：]\s*([^\s。；;]{2,60})",
            r"招标人[:：]\s*([^\s。；;]{2,60})",
            r"项目业主为\s*([^\s。；;，,]{2,60})",
            r"招标人为\s*([^\s。；;，,]{2,60})",
            r"采购单位[:：]\s*([^\s。；;]{2,60})",
        ),
        60,
    )
    place = extract_field(
        detail,
        (
            r"建设地点[:：]\s*([^。；;\n]{2,80})",
            r"项目地点[:：]\s*([^。；;\n]{2,80})",
            r"服务地点[:：]\s*([^。；;\n]{2,80})",
            r"交货地点[:：]\s*([^。；;\n]{2,80})",
        ),
        80,
    )
    budget = extract_field(
        detail,
        (
            r"预算金额（元）[:：]\s*([0-9.,]+)",
            r"预算金额[:：]\s*([0-9.,]+\s*万?元?)",
            r"招标控制价[:：]\s*([0-9.,]+\s*万?元?)",
            r"最高投标限价[:：]\s*([0-9.,]+\s*万?元?)",
            r"最高限价（元）[:：]\s*([0-9.,]+)",
            r"合同估算价[:：]\s*([0-9.,]+\s*万?元?)",
        ),
        40,
    )
    if budget and re.fullmatch(r"[0-9.,]+", budget):
        budget = budget + "元"
    platform = extract_field(
        detail,
        (
            r"(政采云平台)",
            r"(吉林省公共资源交易一体化平台)",
            r"登录(.{2,30}交易平台)",
        ),
        40,
    ) or SITE_NAME
    return {
        "title": title or fallback_title,
        "published_at": date_text,
        "detail": detail[:1800],
        "summary": summary_of(detail),
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": platform,
        "full_len": len(detail),
        "has_work": has_work(detail),
    }


def load_cached_list(slug: str, page: int) -> dict | None:
    path = LIST_DIR / f"{slug}_{page:03d}.json"
    if not path.exists():
        return None
    return parse_payload(path.read_text(encoding="utf-8", errors="replace"))


def fetch_list(meta: dict, page: int) -> dict:
    cached = load_cached_list(meta["slug"], page)
    if cached is not None:
        return cached
    word = (
        "modal<>3 and gtitle<>'' and gtitle<>'null' "
        f"and tType='{meta['tType']}' and iType='{meta['iType']}'"
    )
    url = (
        "https://was.jl.gov.cn/was5/web/search?channelid=237687"
        f"&page={page}&prepage={PAGE_SIZE}&searchword={quote(word, safe='')}"
    )
    status, text = request_get(url, LIST_DIR / f"{meta['slug']}_{page:03d}.json", reuse=False)
    if status != 200:
        raise StopScan(f"HTTP {status} {url}")
    return parse_payload(text)


def collect_candidates() -> list[dict]:
    rows = []
    seen = set()
    for meta in LISTS:
        page = 1
        while page <= 80:
            data = fetch_list(meta, page)
            items = data.get("datas") or []
            if not items:
                break
            days = []
            for item in items:
                day = parse_day(item.get("timestamp") or "")
                if day:
                    days.append(day)
                if not day or day < START or day > END:
                    continue
                title = (item.get("title") or "").replace("<br>", ",").strip()
                if not keep_title(title):
                    continue
                url = https_url(item.get("docpuburl") or "")
                if not url or url in seen:
                    continue
                seen.add(url)
                rows.append(
                    {
                        "meta": meta,
                        "title": title,
                        "url": url,
                        "published_at": day.isoformat(),
                        "area": item.get("area") or "",
                    }
                )
            if days and min(days) < START:
                break
            page += 1
    return rows


def detail_cache_path(url: str) -> Path:
    name = Path(urlparse(url).path).name or hashlib.md5(url.encode("utf-8")).hexdigest()
    if not name.endswith(".html"):
        name += ".html"
    return DETAIL_DIR / name


def main() -> None:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    status = {
        "started_at": now_text(),
        "stopped": "",
        "candidates": 0,
        "kept": 0,
        "skipped_no_detail": 0,
        "skipped_no_work": 0,
        "week": 0,
    }
    items = []
    try:
        candidates = collect_candidates()
        status["candidates"] = len(candidates)
        print("candidates", len(candidates), flush=True)
        for i, cand in enumerate(candidates, 1):
            cache_path = detail_cache_path(cand["url"])
            code, html = request_get(cand["url"], cache_path, reuse=True)
            if code == 404 or not html:
                status["skipped_no_detail"] += 1
                continue
            if code != 200:
                raise StopScan(f"HTTP {code} {cand['url']}")
            parsed = parse_detail(html, cand["title"], cand["published_at"])
            day = parse_day(parsed["published_at"]) or parse_day(cand["published_at"])
            if not day or day < START or day > END:
                continue
            if not parsed["has_work"]:
                status["skipped_no_work"] += 1
                continue
            if not keep_title(parsed["title"]):
                continue
            item = {
                "site": SITE_NAME,
                "source_label": cand["meta"]["source_label"],
                "region": "吉林省",
                "business": cand["meta"]["business"],
                "info_type": cand["meta"]["info_type"],
                "title": parsed["title"],
                "url": cand["url"],
                "detail_url": cand["url"],
                "summary": parsed["summary"],
                "detail": parsed["detail"],
                "buyer": parsed["buyer"],
                "place": parsed["place"],
                "budget": parsed["budget"],
                "platform": parsed["platform"],
                "published_at": day.isoformat(),
            }
            items.append(item)
            if i % 25 == 0 or i == len(candidates):
                print(f"progress {i}/{len(candidates)} kept {len(items)}", flush=True)
    except StopScan as exc:
        status["stopped"] = str(exc)
        print("STOP", exc, flush=True)

    items.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    week = sum(1 for x in items if WEEK_START.isoformat() <= x["published_at"] <= END.isoformat())
    status["kept"] = len(items)
    status["week"] = week
    status["finished_at"] = now_text()
    payload = {
        "scanned_at": status["finished_at"],
        "source": SOURCE,
        "total": len(items),
        "items": items,
    }
    if status["stopped"]:
        payload["stop_reason"] = status["stopped"]
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
