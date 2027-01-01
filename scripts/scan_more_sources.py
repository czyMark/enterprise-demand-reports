# -*- coding: utf-8 -*-
"""Collect public Shanghai SOE and Zhejiang notices missing from the national site."""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scan_notices as scan
from scan_window import scan_days

OUT = ROOT / "data" / "extra_more.json"
SRC = ROOT / "data" / "notices.json"
LIST_GAP = 1.1
DETAIL_GAP = 1.2
MAX_AGE_DAYS = 14
PAGE_SIZE = 20

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json,text/html,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


class StopScan(Exception):
    pass


SOURCES = (
    {
        "name": "上海市国有企业采购分平台",
        "region": "上海市",
        "host": "https://gqcg.shggzy.com",
        "referer": "https://gqcg.shggzy.com/jyxx/002001/002001001/bid_purchase.html",
        "cache": ROOT / "cache" / "shanghai",
        "lists": (
            ("公开招标", "招标公告", "002001001"),
            ("询比采购", "采购公告", "002002001"),
            ("竞价采购", "采购公告", "002002002"),
            ("谈判采购", "采购公告", "002002003"),
        ),
    },
    {
        "name": "浙江省公共资源交易服务平台",
        "region": "浙江省",
        "host": "https://ggzy.zj.gov.cn",
        "referer": "https://ggzy.zj.gov.cn/jyxxgk/list.html",
        "cache": ROOT / "cache" / "zhejiang",
        "lists": (
            ("工程建设", "招标公告", "002001001"),
            ("政府采购", "采购公告", "002002001"),
            ("竞争性磋商", "采购公告", "002002005"),
            ("竞争性谈判", "采购公告", "002002006"),
            ("询价", "采购公告", "002002008"),
        ),
    },
)


def cutoff():
    return datetime.now().date() - timedelta(days=scan_days() - 1)


def norm_title(title: str) -> str:
    text = re.sub(r"\s+", "", title or "")
    text = re.sub(r"\[A\d+\]$", "", text)
    return re.sub(r"[【】\[\]（）()《》\"'“”‘’、，,。．·:：;；]", "", text)


def keep_title(title: str) -> bool:
    blob = title or ""
    return not any(word in blob for word in scan.DROP_WORDS)


class Client:
    def __init__(self, host: str, referer: str) -> None:
        self.host = host
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.session.headers["Referer"] = referer
        self.session.headers["Origin"] = host
        self.last = 0.0

    def wait(self, gap: float) -> None:
        delay = gap - (time.time() - self.last)
        if delay > 0:
            time.sleep(delay)

    def check(self, response: requests.Response, url: str) -> None:
        if response.status_code in (403, 405, 429):
            raise StopScan(f"HTTP {response.status_code} {url}")
        text = response.text or ""
        if "验证码" in text and ("请输入" in text or "captcha" in text.lower()):
            raise StopScan("页面出现验证码，停止采集，不绕过")

    def post_list(self, category: str, page: int, start: str, end: str) -> dict:
        self.wait(LIST_GAP)
        url = self.host + "/inteligentsearch/rest/esinteligentsearch/getFullTextDataNew"
        payload = {
            "token": "",
            "pn": page * PAGE_SIZE,
            "rn": PAGE_SIZE,
            "wd": "",
            "cnum": "001",
            "sort": '{"webdate":"0","id":"0"}',
            "cl": 180,
            "condition": [
                {
                    "fieldName": "categorynum",
                    "equal": category,
                    "isLike": True,
                    "likeType": 2,
                }
            ],
            "time": [{"fieldName": "webdate", "startTime": start, "endTime": end}],
            "noParticiple": "1",
            "noWd": True,
        }
        self.wait(LIST_GAP)
        response = None
        last_error = None
        for attempt in range(3):
            try:
                response = self.session.post(
                    url,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json;charset=UTF-8"},
                    timeout=30,
                )
                last_error = None
                break
            except requests.RequestException as exc:
                last_error = exc
                print("    列表重试", attempt + 1, type(exc).__name__)
                time.sleep(2)
            finally:
                self.last = time.time()
        if last_error is not None or response is None:
            raise StopScan(f"列表请求失败 {url}")
        self.check(response, url)
        response.raise_for_status()
        data = response.json()
        if isinstance(data.get("content"), str):
            data = json.loads(data["content"])
        return data.get("result") or {}

    def get_detail(self, url: str) -> str:
        self.wait(DETAIL_GAP)
        response = None
        last_error = None
        for attempt in range(3):
            try:
                response = self.session.get(url, timeout=30)
                last_error = None
                break
            except requests.RequestException as exc:
                last_error = exc
                print("    详情重试", attempt + 1, type(exc).__name__)
                time.sleep(2)
            finally:
                self.last = time.time()
        if last_error is not None or response is None:
            print("    跳过详情失败", url)
            return ""
        self.check(response, url)
        if response.status_code == 404:
            return ""
        response.raise_for_status()
        response.encoding = response.apparent_encoding or "utf-8"
        return response.text or ""


def known_titles() -> set[str]:
    if not SRC.exists():
        return set()
    data = json.loads(SRC.read_text(encoding="utf-8"))
    return {norm_title(item.get("title") or "") for item in data.get("items") or []}


def parse_detail(html: str, fallback_title: str) -> dict:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    title = fallback_title
    heading = soup.select_one("h1") or soup.select_one(".ewb-article h3") or soup.select_one("h2")
    if heading:
        text = heading.get_text(" ", strip=True)
        if text:
            title = text
    body = scan.clean(html)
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


def collect_source(source: dict, known: set[str]) -> list[dict]:
    client = Client(source["host"], source["referer"])
    start_day = cutoff()
    start = start_day.isoformat() + " 00:00:00"
    end = datetime.now().strftime("%Y-%m-%d") + " 23:59:59"
    items = []
    seen = set()
    print("来源", source["name"])
    for business, info_type, category in source["lists"]:
        print("  列表", business)
        page = 0
        kept = 0
        while page < 80:
            cache = source["cache"] / "lists" / category / f"{page:03d}.json"
            if cache.exists():
                result = json.loads(cache.read_text(encoding="utf-8"))
            else:
                result = client.post_list(category, page, start, end)
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            records = result.get("records") or []
            if not records:
                print("   ", page + 1, "空")
                break
            older = 0
            page_kept = 0
            for record in records:
                title = (record.get("titlenew") or record.get("title") or "").strip()
                published = scan.parse_day(record.get("webdate") or record.get("infodate") or "")
                link = record.get("linkurl") or ""
                if not title or published is None or not link:
                    continue
                if published < start_day:
                    older += 1
                    continue
                if not keep_title(title):
                    continue
                url = urljoin(source["host"] + "/", link)
                key = norm_title(title)
                if url in seen or (key and key in known):
                    continue
                seen.add(url)
                detail_cache = source["cache"] / "details" / (record.get("infoid") or url.rstrip("/").split("/")[-1])
                html = detail_cache.read_text(encoding="utf-8", errors="ignore") if detail_cache.exists() else ""
                if not html:
                    html = client.get_detail(url)
                    if html:
                        detail_cache.parent.mkdir(parents=True, exist_ok=True)
                        detail_cache.write_text(html, encoding="utf-8")
                if not html:
                    print("    跳过无正文", title)
                    continue
                detail = parse_detail(html, title)
                if detail["body_len"] < 40 or not detail["detail"]:
                    print("    跳过正文过短", title)
                    continue
                items.append(
                    {
                        "site": source["name"],
                        "source_label": business,
                        "region": source["region"],
                        "business": business,
                        "info_type": info_type,
                        "title": title,
                        "url": url,
                        "detail_url": url,
                        "summary": detail["summary"],
                        "detail": detail["detail"],
                        "buyer": detail["buyer"],
                        "place": detail["place"] or (record.get("infod") or ""),
                        "budget": detail["budget"],
                        "platform": source["name"],
                        "published_at": published.isoformat(),
                    }
                )
                kept += 1
                page_kept += 1
                if key:
                    known.add(key)
            print(f"    {page + 1} 新增 {page_kept} 早于窗口 {older}")
            if older == len(records):
                break
            page += 1
        print("  保留", kept)
    return items


def main() -> None:
    known = known_titles()
    items = []
    try:
        for source in SOURCES:
            items.extend(collect_source(source, known))
    except StopScan as exc:
        print("停止:", exc)
        if items:
            payload = {
                "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "source": "上海国企采购、浙江公共资源",
                "total": len(items),
                "items": items,
            }
            OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            print("写出已采集", OUT, len(items))
        raise SystemExit(2)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "上海国企采购、浙江公共资源",
        "total": len(items),
        "items": items,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出", OUT, len(items))


if __name__ == "__main__":
    main()
