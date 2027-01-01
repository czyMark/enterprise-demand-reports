# -*- coding: utf-8 -*-
"""Collect public Beijing tender and procurement notices missing from the national site."""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_window import scan_days

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scan_notices as scan

CACHE = ROOT / "cache" / "beijing"
OUT = ROOT / "data" / "extra_notices.json"
SITE = "https://ggzyfw.beijing.gov.cn"
LIST_GAP = 1.1
DETAIL_GAP = 1.2
MAX_AGE_DAYS = 14

LISTS = (
    ("工程建设", "招标公告", SITE + "/jyxxggjtbyqs/"),
    ("政府采购", "采购公告", SITE + "/jyxxcggg/"),
    ("政府集中采购", "采购公告", SITE + "/xmcgzbgg/"),
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": SITE + "/",
}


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
        try:
            response = self.session.get(url, timeout=30)
        finally:
            self.last = time.time()
        if response.status_code in (403, 405, 429):
            raise StopScan(f"HTTP {response.status_code} {url}")
        if response.status_code == 404:
            return ""
        response.raise_for_status()
        response.encoding = "utf-8"
        text = response.text or ""
        if "验证码" in text and ("请输入" in text or "captcha" in text.lower()):
            raise StopScan("页面出现验证码，停止采集，不绕过")
        return text


def cutoff():
    return datetime.now().date() - timedelta(days=scan_days() - 1)


def page_url(base: str, page: int) -> str:
    return base + ("index.html" if page == 1 else f"index_{page}.html")


def norm_title(title: str) -> str:
    text = re.sub(r"\s+", "", title or "")
    text = re.sub(r"[【】\[\]（）()《》\"'“”‘’、，,。．·:：;；]", "", text)
    return text


def keep_title(title: str) -> bool:
    blob = title or ""
    if any(word in blob for word in scan.DROP_WORDS):
        return False
    return any(word in blob for word in scan.KEEP_WORDS)


def parse_list(html: str) -> list[dict]:
    soup = BeautifulSoup(html or "", "html.parser")
    rows = []
    for li in soup.select("ul.article-listjy2 li"):
        link = li.select_one("a")
        date_node = li.select_one(".list-times1")
        if not link:
            continue
        href = link.get("href") or ""
        title = (link.get("title") or link.get_text(" ", strip=True)).strip()
        published = (date_node.get_text(strip=True) if date_node else "")[:10]
        if not href or not title or not published:
            continue
        rows.append(
            {
                "title": title,
                "url": urljoin(SITE, href),
                "published_at": published,
            }
        )
    return rows


def parse_detail(html: str, fallback_title: str) -> dict:
    soup = BeautifulSoup(html or "", "html.parser")
    title = fallback_title
    heading = soup.select_one("h1") or soup.select_one(".content-title") or soup.select_one("h2")
    if heading:
        text = heading.get_text(" ", strip=True)
        if text:
            title = text
    body_node = (
        soup.select_one(".content-article")
        or soup.select_one(".article")
        or soup.select_one("#cmsContent")
        or soup.select_one(".content")
    )
    body = scan.clean(str(body_node) if body_node else html)
    fields = scan.extract_fields(body)
    excerpt = scan.useful_excerpt(body)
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
    return {
        "title": title,
        "detail": work[:1800],
        "summary": (fields.get("content") or excerpt or body)[:320],
        "buyer": fields.get("buyer") or "",
        "place": fields.get("place") or "",
        "budget": fields.get("budget") or "",
        "body_len": len(body),
    }


def collect_lists(client: Client) -> list[dict]:
    start = cutoff()
    rows = []
    seen = set()
    for business, info_type, base in LISTS:
        print("列表", business)
        page = 1
        while page <= 80:
            url = page_url(base, page)
            cache = CACHE / "lists" / business / f"{page:03d}.html"
            html = cache.read_text(encoding="utf-8", errors="ignore") if cache.exists() else ""
            if not html:
                html = client.get(url, LIST_GAP)
                if not html:
                    break
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(html, encoding="utf-8")
            batch = parse_list(html)
            if not batch:
                break
            older = 0
            kept = 0
            for row in batch:
                published = scan.parse_day(row["published_at"])
                if published is None:
                    continue
                if published < start:
                    older += 1
                    continue
                if not keep_title(row["title"]):
                    continue
                if row["url"] in seen:
                    continue
                seen.add(row["url"])
                row["business"] = business
                row["info_type"] = info_type
                rows.append(row)
                kept += 1
            print(f"  {page} 保留 {kept} 早于窗口 {older}")
            if older == len(batch):
                break
            page += 1
    return rows


def enrich(client: Client, rows: list[dict]) -> list[dict]:
    items = []
    total = len(rows)
    for index, row in enumerate(rows, start=1):
        key = row["url"].rstrip("/").split("/")[-1]
        cache = CACHE / "details" / f"{key}.html"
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
        if detail["body_len"] < 40 or not detail["detail"]:
            print("  跳过正文过短", row["title"])
            continue
        region = "北京"
        place_blob = f"{detail['place']} {row['title']}"
        for province, label in (
            ("河北", "河北省"),
            ("天津", "天津市"),
            ("山西", "山西省"),
            ("内蒙古", "内蒙古自治区"),
            ("辽宁", "辽宁省"),
            ("山东", "山东省"),
            ("河南", "河南省"),
        ):
            if province in place_blob and "北京" not in (detail["place"] or ""):
                region = label
                break
        items.append(
            {
                "site": "北京市公共资源交易服务平台",
                "source_label": row["business"],
                "region": region,
                "business": row["business"],
                "info_type": row["info_type"],
                "title": row["title"] or detail["title"],
                "url": row["url"],
                "detail_url": row["url"],
                "summary": detail["summary"],
                "detail": detail["detail"],
                "buyer": detail["buyer"],
                "place": detail["place"],
                "budget": detail["budget"],
                "platform": "北京市公共资源交易服务平台",
                "published_at": row["published_at"],
            }
        )
        if index % 20 == 0 or index == total:
            print(f"  详情 {index}/{total} 有效 {len(items)}")
    return items


def main() -> None:
    client = Client()
    CACHE.mkdir(parents=True, exist_ok=True)
    try:
        rows = collect_lists(client)
        print("列表保留", len(rows))
        items = enrich(client, rows)
    except StopScan as exc:
        print("停止:", exc)
        raise SystemExit(2)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "北京市公共资源交易服务平台",
        "total": len(items),
        "items": items,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出", OUT, len(items))


if __name__ == "__main__":
    main()
