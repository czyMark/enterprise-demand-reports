# -*- coding: utf-8 -*-
"""Collect public demand notices from 上海市政府采购网."""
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
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "cache" / "shanghai_zfcg"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_shanghai_zfcg.json"
STOP_FILE = CACHE / "stop_reason.txt"
PROGRESS = CACHE / "progress.json"

SITE = "https://www.zfcg.sh.gov.cn"
SOURCE = "上海市政府采购网"
DATE_BEGIN = SCAN_START
DATE_END = SCAN_END
WEEK_BEGIN = SCAN_WEEK_START
GAP = 1.2
PAGE_SIZE = 50

LISTS = (
    {
        "source_label": "采购公告",
        "category_code": "ZcyAnnouncement2",
        "parent_id": "137027",
        "info_fallback": "采购公告",
    },
    {
        "source_label": "非政府采购项目采购招标公告",
        "category_code": "77-443449",
        "parent_id": "137257",
        "info_fallback": "招标公告",
    },
)

KEEP_PATHS = (
    "公开招标公告",
    "竞争性谈判公告",
    "竞争性磋商公告",
    "询价公告",
    "资格预审公告",
    "采购公告",
    "非政府采购项目采购招标公告",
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
    "终止",
    "更正",
    "变更",
)
WORK_MARKS = (
    "采购需求",
    "简要规格",
    "项目概况",
    "项目基本情况",
    "采购内容",
    "招标内容",
    "磋商内容",
    "项目基本概况",
    "服务内容",
    "招标范围",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Origin": SITE,
    "Referer": SITE + "/site/category?parentId=137027",
}


class StopScan(Exception):
    pass


class Client:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.last = 0.0

    def _wait(self) -> None:
        delay = GAP - (time.time() - self.last)
        if delay > 0:
            time.sleep(delay)

    def _check(self, response: requests.Response, url: str) -> str:
        if response.status_code in (403, 405, 429):
            raise StopScan(f"HTTP {response.status_code} {url}")
        text = response.text or ""
        lowered = text.lower()
        if any(word in text for word in ("请输入验证码", "验证码错误")) or "captcha" in lowered:
            raise StopScan(f"页面出现验证码 {url}")
        if any(word in text for word in ("请登录", "登录后", "用户登录")) and "portal" in url:
            raise StopScan(f"需要登录 {url}")
        if response.status_code >= 400:
            raise StopScan(f"HTTP {response.status_code} {url}")
        return text

    def post_json(self, url: str, payload: dict) -> dict:
        self._wait()
        try:
            response = self.session.post(
                url,
                json=payload,
                timeout=40,
                headers={**HEADERS, "Content-Type": "application/json"},
            )
        finally:
            self.last = time.time()
        text = self._check(response, url)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise StopScan(f"列表返回非 JSON {url}") from exc

    def get_json(self, url: str, params: dict) -> dict:
        self._wait()
        try:
            response = self.session.get(url, params=params, timeout=40)
        finally:
            self.last = time.time()
        text = self._check(response, url)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise StopScan(f"详情返回非 JSON {url}") from exc


def cache_name(article_id: str) -> str:
    digest = hashlib.md5(article_id.encode("utf-8")).hexdigest()
    return digest + ".json"


def keep_title(title: str, path_name: str) -> bool:
    blob = f"{title or ''} {path_name or ''}"
    if any(word in blob for word in DROP_WORDS):
        return False
    if path_name and path_name not in KEEP_PATHS and "招标" not in path_name and "磋商" not in path_name and "谈判" not in path_name and "询价" not in path_name:
        return False
    return True


def html_to_text(html: str) -> str:
    text = html or ""
    text = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
    text = re.sub(r"(?is)<script.*?>.*?</script>", " ", text)
    text = re.sub(r"(?is)<br\s*/?>", "\n", text)
    text = re.sub(r"(?is)</p>", "\n", text)
    text = re.sub(r"(?is)</div>", "\n", text)
    text = re.sub(r"(?is)</tr>", "\n", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = unescape(text)
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s+", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def first_match(patterns: tuple[str, ...], text: str, limit: int = 80) -> str:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            value = re.sub(r"\s+", " ", match.group(1)).strip(" ：:，,;；")
            if value:
                return value[:limit]
    return ""


def extract_fields(text: str, list_row: dict, detail: dict) -> dict:
    buyer = first_match(
        (
            r"采购人信息\s*名\s*称[:：]\s*([^\n]{2,80})",
            r"采购人[:：]\s*([^\n]{2,80})",
            r"招标人[:：]\s*([^\n]{2,80})",
            r"采购单位[:：]\s*([^\n]{2,80})",
        ),
        text,
        80,
    ) or (list_row.get("purchaseName") or detail.get("author") or "")
    place = first_match(
        (
            r"采购人信息[\s\S]{0,80}?地\s*址[:：]\s*([^\n]{2,80})",
            r"地\s*址[:：]\s*([^\n]{2,80})",
        ),
        text,
        80,
    )
    budget = first_match(
        (
            r"预算金额（元）[:：]\s*([0-9.,]+)",
            r"预算金额[:：]\s*([0-9.,]+)",
        ),
        text,
        40,
    ) or re.sub(r"[^\d.]", "", list_row.get("budgetPrice") or "")
    summary = first_match(
        (
            r"简要规格描述或项目基本概况介绍、用途[:：]\s*([^\n]{8,220})",
            r"采购需求[:：]\s*([^\n]{8,220})",
            r"项目概况[:：]?\s*([^\n]{8,220})",
        ),
        text,
        220,
    )
    if not summary:
        summary = text[:220]
    return {
        "buyer": buyer.strip(),
        "place": place.strip(),
        "budget": budget.strip(),
        "summary": summary.strip(),
    }


def info_type_of(path_name: str, title: str) -> str:
    blob = f"{path_name or ''} {title or ''}"
    if "招标" in blob:
        return "招标公告"
    return "采购公告"


def published_of(ms) -> str:
    try:
        return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d")
    except Exception:
        return ""


def in_range(day: str) -> bool:
    return DATE_BEGIN <= day <= DATE_END


def detail_url(parent_id: str, article_id: str) -> str:
    return f"{SITE}/site/detail?parentId={parent_id}&articleId={quote(article_id, safe='')}"


def save_progress(data: dict) -> None:
    PROGRESS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def collect_lists(client: Client) -> list[dict]:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    seen = set()
    path_counts = {}
    for spec in LISTS:
        page = 1
        total = None
        while True:
            cache_path = LIST_DIR / spec["category_code"] / f"{page:03d}.json"
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            if cache_path.exists():
                payload = json.loads(cache_path.read_text(encoding="utf-8"))
            else:
                payload = client.post_json(
                    SITE + "/portal/category",
                    {
                        "pageNo": page,
                        "pageSize": PAGE_SIZE,
                        "categoryCode": spec["category_code"],
                        "publishDateBegin": DATE_BEGIN,
                        "publishDateEnd": DATE_END,
                    },
                )
                cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            block = ((payload.get("result") or {}).get("data")) or {}
            items = block.get("data") or []
            if total is None:
                total = int(block.get("total") or 0)
                print(f"LIST {spec['category_code']} total={total}", flush=True)
            if not items:
                break
            stop_paging = False
            for item in items:
                article_id = item.get("articleId") or ""
                title = (item.get("title") or "").strip()
                path_name = (item.get("pathName") or spec["source_label"]).strip()
                day = published_of(item.get("publishDate"))
                path_counts[path_name] = path_counts.get(path_name, 0) + 1
                if not article_id or not title or not day:
                    continue
                if day > DATE_END:
                    continue
                if day < DATE_BEGIN:
                    stop_paging = True
                    continue
                if not keep_title(title, path_name):
                    continue
                if article_id in seen:
                    continue
                seen.add(article_id)
                rows.append(
                    {
                        **item,
                        "source_label": path_name or spec["source_label"],
                        "parent_id": spec["parent_id"],
                        "published_at": day,
                    }
                )
            if stop_paging:
                break
            if page * PAGE_SIZE >= (total or 0):
                break
            page += 1
    print("PATH_COUNTS", json.dumps(path_counts, ensure_ascii=False), flush=True)
    print("KEEP_LIST", len(rows), flush=True)
    (CACHE / "kept_list.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def fetch_detail(client: Client, row: dict) -> dict | None:
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    article_id = row["articleId"]
    cache_path = DETAIL_DIR / cache_name(article_id)
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    parents = [row.get("parent_id") or "137027", "137027", "137257", "612857"]
    tried = []
    data = None
    for parent_id in parents:
        if parent_id in tried:
            continue
        tried.append(parent_id)
        payload = client.get_json(
            SITE + "/portal/detail",
            {"articleId": article_id, "parentId": parent_id},
        )
        result = ((payload.get("result") or {}).get("data")) or None
        if isinstance(result, dict) and (result.get("content") or result.get("title")):
            data = payload
            break
    if data is None:
        return None
    cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def build_item(row: dict, payload: dict) -> dict | None:
    detail = ((payload.get("result") or {}).get("data")) or {}
    html = detail.get("content") or ""
    text = html_to_text(html)
    if len(text) < 40:
        return None
    if not any(mark in text for mark in WORK_MARKS):
        return None
    fields = extract_fields(text, row, detail)
    title = (detail.get("title") or row.get("title") or "").strip()
    path_name = row.get("source_label") or ""
    parent_id = row.get("parent_id") or "137027"
    url = detail_url(parent_id, row["articleId"])
    published = row.get("published_at") or published_of(detail.get("publishDate") or row.get("publishDate"))
    if not in_range(published):
        return None
    if not keep_title(title, path_name):
        return None
    return {
        "site": SOURCE,
        "source_label": path_name,
        "region": "上海市",
        "business": "政府采购",
        "info_type": info_type_of(path_name, title),
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": fields["summary"][:220],
        "detail": text[:1800],
        "buyer": fields["buyer"],
        "place": fields["place"] or "上海市",
        "budget": fields["budget"],
        "platform": SOURCE,
        "published_at": published,
    }


def write_output(items: list[dict], stop_reason: str = "") -> None:
    items = sorted(items, key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": SOURCE,
        "total": len(items),
        "items": items,
    }
    if stop_reason:
        payload["stop_reason"] = stop_reason
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    week_count = sum(1 for item in items if (item.get("published_at") or "") >= WEEK_BEGIN)
    sample = [item["title"] for item in items[:5]]
    summary = {
        "ok": not stop_reason,
        "total": len(items),
        "week": week_count,
        "sample": sample,
        "stop_reason": stop_reason,
        "out": str(OUT),
    }
    (CACHE / "collect_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    client = Client()
    items = []
    stop_reason = ""
    try:
        rows = collect_lists(client)
        for index, row in enumerate(rows, 1):
            payload = fetch_detail(client, row)
            if payload:
                item = build_item(row, payload)
                if item:
                    items.append(item)
            if index % 20 == 0 or index == len(rows):
                print(f"DETAIL {index}/{len(rows)} kept={len(items)}", flush=True)
                save_progress({"done": index, "total": len(rows), "kept": len(items)})
    except StopScan as exc:
        stop_reason = str(exc)
        STOP_FILE.write_text(stop_reason, encoding="utf-8")
        print("STOP", stop_reason, flush=True)
    write_output(items, stop_reason)


if __name__ == "__main__":
    main()
