# -*- coding: utf-8 -*-
"""Collect public tender and procurement notices from ggzy.gov.cn."""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys_path_ready = str(ROOT / "scripts")
if sys_path_ready not in __import__("sys").path:
    __import__("sys").path.insert(0, sys_path_ready)
from scan_window import scan_days

CACHE = ROOT / "cache"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "notices.json"
PROGRESS = CACHE / "national_progress.json"
MAX_AGE_DAYS = 14
LIST_GAP = 2.3
DETAIL_GAP = 1.4
LIST_URL = "https://www.ggzy.gov.cn/information/pubTradingInfo/getTradList"
SITE = "https://www.ggzy.gov.cn"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json,text/javascript,text/html,*/*;q=0.01",
    "Referer": "https://www.ggzy.gov.cn/deal/dealList.html",
    "Origin": "https://www.ggzy.gov.cn",
    "X-Requested-With": "XMLHttpRequest",
}

PROVINCES = (
    ("110000", "北京市"),
    ("120000", "天津市"),
    ("130000", "河北省"),
    ("140000", "山西省"),
    ("150000", "内蒙古自治区"),
    ("210000", "辽宁省"),
    ("220000", "吉林省"),
    ("230000", "黑龙江省"),
    ("310000", "上海市"),
    ("320000", "江苏省"),
    ("330000", "浙江省"),
    ("340000", "安徽省"),
    ("350000", "福建省"),
    ("360000", "江西省"),
    ("370000", "山东省"),
    ("410000", "河南省"),
    ("420000", "湖北省"),
    ("430000", "湖南省"),
    ("440000", "广东省"),
    ("450000", "广西壮族自治区"),
    ("460000", "海南省"),
    ("500000", "重庆市"),
    ("510000", "四川省"),
    ("520000", "贵州省"),
    ("530000", "云南省"),
    ("540000", "西藏自治区"),
    ("610000", "陕西省"),
    ("620000", "甘肃省"),
    ("630000", "青海省"),
    ("640000", "宁夏回族自治区"),
    ("650000", "新疆维吾尔自治区"),
    ("660000", "新疆生产建设兵团"),
)

KEEP_TYPES = ("招标/资审公告", "采购/资审公告", "招标公告", "采购公告")
KEEP_WORDS = ("招标", "采购", "询价", "谈判", "磋商", "询比", "资审", "比选", "竞价")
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
    "标段内容",
    "服务要求",
)


class StopScan(Exception):
    pass


class Client:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.last_list = 0.0
        self.last_detail = 0.0

    def wait(self, kind: str) -> None:
        gap = LIST_GAP if kind == "list" else DETAIL_GAP
        last = self.last_list if kind == "list" else self.last_detail
        delay = gap - (time.time() - last)
        if delay > 0:
            time.sleep(delay)

    def mark(self, kind: str) -> None:
        if kind == "list":
            self.last_list = time.time()
        else:
            self.last_detail = time.time()

    def post_list(self, payload: dict) -> dict:
        last_error = None
        response = None
        for attempt in range(3):
            self.wait("list")
            try:
                response = self.session.post(LIST_URL, data=payload, timeout=30)
                last_error = None
                break
            except requests.RequestException as exc:
                last_error = exc
                print("  列表重试", attempt + 1, type(exc).__name__, exc)
            finally:
                self.mark("list")
        if last_error is not None or response is None:
            raise last_error
        if response.status_code in (403, 405, 429):
            raise StopScan(f"列表接口 HTTP {response.status_code}，停止采集")
        response.raise_for_status()
        data = response.json()
        code = data.get("code")
        message = str(data.get("message") or "")
        if code in (800, 829, "800", "829") or "验证码" in message or "频繁" in message:
            raise StopScan(f"列表接口返回 {code} {message}，停止采集，不绕过")
        if code not in (200, "200"):
            raise StopScan(f"列表接口返回 {code} {message}，停止采集")
        return data.get("data") or {}

    def get_html(self, url: str) -> str:
        last_error = None
        response = None
        for attempt in range(3):
            self.wait("detail")
            try:
                response = self.session.get(url, timeout=30)
                last_error = None
                break
            except requests.RequestException as exc:
                last_error = exc
                print("  详情重试", attempt + 1, type(exc).__name__, exc)
            finally:
                self.mark("detail")
        if last_error is not None or response is None:
            raise last_error
        if response.status_code in (403, 405, 429):
            raise StopScan(f"详情页 HTTP {response.status_code}，停止采集")
        response.raise_for_status()
        response.encoding = response.apparent_encoding or "utf-8"
        text = response.text or ""
        if "验证码" in text and ("请输入" in text or "captcha" in text.lower()):
            raise StopScan("详情页出现验证码，停止采集，不绕过")
        return text


def cutoff_date() -> date:
    return datetime.now().date() - timedelta(days=scan_days() - 1)


def parse_day(value: str):
    text = (value or "").strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def clean(text: str) -> str:
    from html import unescape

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


def keep_notice(item: dict) -> bool:
    title = item.get("title") or ""
    info = item.get("informationTypeText") or ""
    blob = f"{title} {info}"
    if any(word in blob for word in DROP_WORDS):
        return False
    if info in KEEP_TYPES:
        return True
    if "招标公告" in title or "采购公告" in title:
        return True
    return False


def list_cache_path(day: date, source: str, classify: str, province: str, page: int) -> Path:
    folder = LIST_DIR / day.isoformat() / source / classify / (province or "all")
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{page:03d}.json"


def load_json(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def day_payload(day: date, today: date, source: str, classify: str, stage: str, province: str, page: int) -> dict:
    payload = {
        "SOURCE_TYPE": source,
        "DEAL_CLASSIFY": classify,
        "DEAL_STAGE": stage,
        "PAGENUMBER": str(page),
    }
    if day == today:
        payload["DEAL_TIME"] = "01"
    else:
        payload["DEAL_TIME"] = "06"
        payload["TIMEBEGIN"] = day.isoformat()
        payload["TIMEEND"] = day.isoformat()
    if province:
        payload["DEAL_PROVINCE"] = province
    return payload


def fetch_list_page(client: Client, day: date, today: date, source: str, classify: str, stage: str, province: str, page: int) -> dict:
    path = list_cache_path(day, source, classify, province, page)
    cached = load_json(path)
    if cached is not None:
        return cached
    data = client.post_list(day_payload(day, today, source, classify, stage, province, page))
    save_json(path, data)
    return data


def collect_query(client: Client, day: date, today: date, source: str, classify: str, stage: str, province: str = "") -> list[dict]:
    first = fetch_list_page(client, day, today, source, classify, stage, province, 1)
    total = int(first.get("total") or 0)
    pages = int(first.get("pages") or 0)
    records = list(first.get("records") or [])
    if total >= 1000 and not province and source == "1":
        print(f"  {day} {classify} 全国 {total} 条，改按省拆开")
        split = []
        for code, name in PROVINCES:
            split.extend(collect_query(client, day, today, source, classify, stage, code))
        return split
    if total >= 1000:
        print(f"  注意 {day} source={source} classify={classify} province={province or '-'} 仍达到 {total} 上限")
    for page in range(2, pages + 1):
        data = fetch_list_page(client, day, today, source, classify, stage, province, page)
        records.extend(data.get("records") or [])
    kept = []
    for row in records:
        published = parse_day(row.get("publishTime") or "")
        if published != day:
            continue
        if not keep_notice(row):
            continue
        kept.append(row)
    print(
        f"  {day} source={source} classify={classify} province={province or '全国'} "
        f"total={total} pages={pages} kept={len(kept)}"
    )
    return kept


def detail_paths(rel_url: str) -> tuple[str, str, Path]:
    rel = rel_url or ""
    if rel.startswith("http"):
        full_a = rel
        path = rel.split(".gov.cn", 1)[-1]
    else:
        path = rel
        full_a = urljoin(SITE, rel)
    full_b = full_a.replace("/html/a/", "/html/b/")
    key = path.strip("/").replace("/", "_")
    return full_a, full_b, DETAIL_DIR / f"{key}.html"


STOP_LABELS = (
    "招标人法定代表人",
    "招标代理机构",
    "招标人联系人",
    "招标联系电话",
    "采购经办人",
    "采购人电话",
    "采购人地址",
    "采购代理机构",
    "招标类别",
    "招标内容",
    "招标方式",
    "招标内容说明",
    "本次招标工程投资额",
    "投资总额",
    "计划工期",
    "质量要求",
    "项目名称",
    "采购方式",
    "预算金额",
    "最高限价",
    "合同履行期限",
    "申请人的资格要求",
)


def clip_field(value: str, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", value or "").strip(" ：:　")
    cut = len(text)
    for label in STOP_LABELS:
        idx = text.find(label)
        if idx > 0:
            cut = min(cut, idx)
    return text[: min(cut, limit)].strip(" ：:　,，;；")


def extract_fields(text: str) -> dict:
    fields = {}
    patterns = {
        "buyer": r"(招标人|采购人|采购单位|招标单位)[（(]?[^：:]{0,8}[)）]?\s*[:：]\s*(.{2,120})",
        "place": r"(工程地点|建设地点|项目地点|实施地点)\s*[:：]\s*(.{2,80})",
        "budget": r"(预算金额|最高限价|投资总额|本次招标工程投资额|合同估算价|招标控制价)[（(]?[^：:]{0,12}[)）]?\s*[:：]?\s*([0-9.,，]+\s*万?元?)",
        "content": r"(招标内容说明|招标内容|采购需求|采购内容|招标范围)\s*[:：]\s*(.{4,240})",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            raw = match.group(2)
            fields[key] = raw.strip() if key == "budget" else clip_field(raw, 160 if key == "content" else 60)
    if not fields.get("content"):
        match = re.search(r"项目概况\s*[:：]\s*(.{8,240})", text)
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


def parse_detail(html: str) -> dict:
    soup = BeautifulSoup(html or "", "html.parser")
    title = ""
    heading = soup.select_one("h4.h4_o") or soup.select_one("h4")
    if heading:
        title = heading.get_text(" ", strip=True)
    source = ""
    platform = soup.select_one("#platformName")
    if platform:
        source = platform.get_text(" ", strip=True)
    published = ""
    meta = soup.select_one("p.p_o")
    if meta:
        match = re.search(r"发布时间：\s*([0-9:\-\s]+)", meta.get_text(" ", strip=True))
        if match:
            published = match.group(1).strip()
    body_node = soup.select_one("#mycontent") or soup.select_one(".detail_content") or soup.select_one(".detail")
    body = clean(str(body_node) if body_node else html)
    fields = extract_fields(body)
    excerpt = useful_excerpt(body)
    parts = []
    buyer = fields.get("buyer") or ""
    if buyer and "___" not in buyer and "签章" not in buyer:
        parts.append("采购/招标人：" + buyer)
    if fields.get("place"):
        parts.append("地点：" + fields["place"])
    if fields.get("content"):
        parts.append("内容：" + fields["content"])
    if fields.get("budget"):
        parts.append("金额：" + fields["budget"])
    if excerpt:
        parts.append(excerpt)
    work = " ".join(parts).strip()
    return {
        "detail_title": title,
        "platform": source,
        "published_at_full": published,
        "detail": work[:1800],
        "summary": (fields.get("content") or excerpt)[:320],
        "buyer": fields.get("buyer") or "",
        "place": fields.get("place") or "",
        "budget": fields.get("budget") or "",
        "body_len": len(body),
    }


def fetch_detail(client: Client, rel_url: str) -> dict | None:
    full_a, full_b, path = detail_paths(rel_url)
    html = ""
    if path.exists():
        html = path.read_text(encoding="utf-8", errors="ignore")
    if not html:
        try:
            html = client.get_html(full_b)
        except StopScan:
            raise
        except Exception as exc:
            print("  详情失败", full_b, type(exc).__name__, exc)
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")
    parsed = parse_detail(html)
    if parsed["body_len"] < 40 or not parsed["detail"]:
        return None
    parsed["url"] = full_a
    parsed["detail_url"] = full_b
    return parsed


def daterange(start: date, end: date):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def collect_lists(client: Client, today: date) -> list[dict]:
    start = cutoff_date()
    rows = []
    seen = set()
    jobs = (
        ("1", "01", "0101", "省平台工程建设"),
        ("1", "02", "0201", "省平台政府采购"),
        ("2", "01", "0101", "央企招投标"),
    )
    for day in daterange(start, today):
        print("采集列表", day.isoformat())
        for source, classify, stage, label in jobs:
            print(" ", label)
            try:
                batch = collect_query(client, day, today, source, classify, stage)
            except StopScan:
                raise
            except Exception as exc:
                print("  列表失败", label, type(exc).__name__, exc)
                continue
            for row in batch:
                url = row.get("url") or ""
                if not url or url in seen:
                    continue
                seen.add(url)
                row["_source_type"] = source
                row["_label"] = label
                rows.append(row)
    return rows


def enrich(client: Client, rows: list[dict], max_details: int = 0) -> list[dict]:
    items = []
    ordered = sorted(rows, key=lambda row: ((row.get("publishTime") or ""), row.get("url") or ""), reverse=True)
    if max_details > 0:
        ordered = ordered[:max_details]
    total = len(ordered)
    for index, row in enumerate(ordered, start=1):
        rel = row.get("url") or ""
        detail = fetch_detail(client, rel)
        if not detail:
            print(f"  跳过无正文 {index}/{total} {row.get('title')}")
            continue
        published = parse_day(row.get("publishTime") or "") or parse_day(detail.get("published_at_full") or "")
        if not published:
            continue
        source_type = row.get("_source_type") or "1"
        region = row.get("provinceText") or ("央企招投标" if source_type == "2" else "")
        item = {
            "site": "全国公共资源交易平台",
            "source_label": row.get("_label") or "",
            "region": region,
            "business": row.get("businessTypeText") or "",
            "info_type": row.get("informationTypeText") or "",
            "title": row.get("title") or detail.get("detail_title") or "",
            "url": detail["url"],
            "detail_url": detail["detail_url"],
            "summary": detail.get("summary") or "",
            "detail": detail.get("detail") or "",
            "buyer": detail.get("buyer") or "",
            "place": detail.get("place") or "",
            "budget": detail.get("budget") or "",
            "platform": detail.get("platform") or row.get("transactionSourcesPlatformText") or "",
            "published_at": published.isoformat(),
        }
        items.append(item)
        if index % 20 == 0 or index == total:
            print(f"  详情 {index}/{total} 有效 {len(items)}")
        if index % 100 == 0:
            save_progress(rows, items)
    items.sort(key=lambda item: (item.get("published_at") or "", item.get("url") or ""), reverse=True)
    return items


def merge_notices(new_items: list[dict], scanned_at: str, today: date) -> int:
    old_items = []
    scanned = scanned_at
    if OUT.exists():
        old = json.loads(OUT.read_text(encoding="utf-8"))
        old_items = list(old.get("items") or [])
        scanned = old.get("scanned_at") or scanned_at
    by_url = {}
    for item in old_items + new_items:
        url = item.get("url") or ""
        if url:
            by_url[url] = item
    cutoff = today - timedelta(days=13)
    kept = []
    for item in by_url.values():
        published = parse_day(item.get("published_at") or "")
        if published is None or published < cutoff:
            continue
        kept.append(item)
    kept.sort(key=lambda item: (item.get("published_at") or "", item.get("url") or ""), reverse=True)
    payload = {
        "scanned_at": scanned_at,
        "window_note": "按日补采，库内保留近 14 天。",
        "list_count": len(kept),
        "total": len(kept),
        "items": kept,
    }
    if scanned and scanned != scanned_at:
        payload["previous_scanned_at"] = scanned
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(kept)


def save_progress(rows: list[dict], items: list[dict]) -> None:
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "window_note": "DEAL_TIME=02 为近三天；接口最多返回 1000 条。本次按日、按省采集最近 14 天。",
        "list_count": len(rows),
        "total": len(items),
        "list_rows": rows,
        "items": items,
    }
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    PROGRESS.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lists-only", action="store_true")
    parser.add_argument("--details-only", action="store_true")
    parser.add_argument("--max-details", type=int, default=0)
    parser.add_argument("--days", type=int, default=0)
    args = parser.parse_args()
    if args.days > 0:
        __import__("os").environ["SCAN_DAYS"] = str(args.days)
    today = datetime.now().date()
    client = Client()
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    try:
        if args.details_only and PROGRESS.exists():
            old = json.loads(PROGRESS.read_text(encoding="utf-8"))
            rows = old.get("list_rows") or []
        if not rows:
            rows = collect_lists(client, today)
        print("列表保留", len(rows))
        items = []
        if not args.lists_only:
            items = enrich(client, rows, args.max_details)
        payload = {
            "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "window_note": "DEAL_TIME=02 为近三天；接口最多返回 1000 条。本次按日、按省采集最近 14 天。",
            "list_count": len(rows),
            "total": len(items),
            "list_rows": rows if args.lists_only else [],
            "items": items,
        }
        # Keep list rows locally so details can resume, but this file is gitignored.
        payload["list_rows"] = rows
        PROGRESS.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        merged = merge_notices(items, payload["scanned_at"], today)
        print("写出", OUT, "本次", len(items), "合计", merged)
    except StopScan as exc:
        print("停止:", exc)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
