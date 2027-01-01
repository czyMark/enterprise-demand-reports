# -*- coding: utf-8 -*-
"""Collect Anhui public demand notices. Cache only under cache/anhui."""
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
import ssl
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.ssl_ import create_urllib3_context

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "anhui"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_anhui.json"
PROGRESS = CACHE / "progress.json"

DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
INTERVAL = 1.15
CST = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DROP_WORDS = ("中标", "成交", "结果", "变更", "更正", "废标", "流标", "终止", "答疑", "澄清", "候选人")
KEEP_HINTS = ("招标", "采购", "磋商", "谈判", "询价", "比选", "竞争性")
WORK_HINTS = (
    "采购需求",
    "招标范围",
    "建设规模",
    "项目概况",
    "服务内容",
    "工程内容",
    "采购内容",
    "招标内容",
    "项目内容",
    "工作内容",
    "建设内容",
)


class TLSAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        ctx = create_urllib3_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)


class StopHost(Exception):
    def __init__(self, host: str, reason: str):
        super().__init__(reason)
        self.host = host
        self.reason = reason


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_dirs() -> None:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    (ROOT / "data").mkdir(parents=True, exist_ok=True)


def load_progress() -> dict:
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text(encoding="utf-8"))
    return {"hosts": {}, "items": [], "stop": {}}


def save_progress(prog: dict) -> None:
    PROGRESS.write_text(json.dumps(prog, ensure_ascii=False, indent=2), encoding="utf-8")


class HostClient:
    def __init__(self, host: str, referer: str):
        self.host = host
        self.referer = referer
        self.last = 0.0
        self.session = requests.Session()
        self.session.mount("https://", TLSAdapter())
        self.session.verify = False
        self.session.headers.update(
            {
                "User-Agent": UA,
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Referer": referer,
            }
        )

    def wait(self) -> None:
        gap = time.time() - self.last
        if self.last and gap < INTERVAL:
            time.sleep(INTERVAL - gap)

    def request(self, method: str, url: str, **kwargs):
        self.wait()
        try:
            resp = self.session.request(method, url, timeout=40, **kwargs)
        except Exception as exc:
            self.last = time.time()
            raise StopHost(self.host, f"请求失败: {exc}") from exc
        self.last = time.time()
        text = resp.text or ""
        low = text.lower()
        if resp.status_code in (403, 405, 429):
            raise StopHost(self.host, f"HTTP {resp.status_code}")
        if any(k in text for k in ("验证码", "请登录", "登录后", "人机验证")) and (
            "captcha" in low or "验证码" in text[:800] or "请登录" in text[:800]
        ):
            raise StopHost(self.host, "验证码或登录墙")
        if "portal-sign" in low or "验签" in text:
            raise StopHost(self.host, "签名接口")
        return resp


def strip_html(raw: str) -> str:
    text = raw or ""
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?is)<noscript[^>]*>.*?</noscript>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clip(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n]


def norm_date(value: str) -> str:
    value = (value or "").strip()
    m = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", value)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(20\d{2})(\d{2})(\d{2})", value)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def in_window(day: str) -> bool:
    return bool(day) and DATE_START <= day <= DATE_END


def title_dropped(title: str) -> bool:
    t = title or ""
    return any(w in t for w in DROP_WORDS)


def title_kept(title: str) -> bool:
    t = title or ""
    if title_dropped(t):
        return False
    return any(w in t for w in KEEP_HINTS) or t.endswith("公告")


def extract_field(text: str, patterns: list[str]) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ；;。,，")
            if val and val not in ("/", "-", "无"):
                return clip(val, 120)
    return ""


def has_work(detail: str) -> bool:
    if not detail or len(detail) < 80:
        return False
    return any(h in detail for h in WORK_HINTS) or len(detail) >= 200


def make_item(**kwargs) -> dict:
    detail = clip(kwargs.get("detail") or "", 1800)
    summary = clip(kwargs.get("summary") or detail, 280)
    return {
        "site": kwargs.get("site") or "",
        "source_label": kwargs.get("source_label") or "",
        "region": "安徽省",
        "business": kwargs.get("business") or "",
        "info_type": kwargs.get("info_type") or "采购公告",
        "title": kwargs.get("title") or "",
        "url": kwargs.get("url") or "",
        "detail_url": kwargs.get("detail_url") or kwargs.get("url") or "",
        "summary": summary,
        "detail": detail,
        "buyer": kwargs.get("buyer") or "",
        "place": kwargs.get("place") or "",
        "budget": kwargs.get("budget") or "",
        "platform": kwargs.get("platform") or "",
        "published_at": kwargs.get("published_at") or "",
    }


def parse_ggzy_list(html: str, base: str) -> list[dict]:
    items = []
    blocks = re.findall(
        r'<li class="list-item">\s*<a href="([^"]+)"[^>]*>.*?'
        r'<span class="area[^"]*"[^>]*>(.*?)</span>\s*'
        r'<span class="title[^"]*"[^>]*title="([^"]*)".*?'
        r'<span class="date[^"]*">([^<]+)</span>',
        html,
        flags=re.S,
    )
    if not blocks:
        blocks = re.findall(
            r'<a href="([^"]*newDetail[^"]*)"[^>]*>.*?'
            r'title="([^"]+)".*?'
            r'<span class="date[^"]*">([^<]+)</span>',
            html,
            flags=re.S,
        )
        for href, title, day in blocks:
            items.append(
                {
                    "href": urljoin(base, href),
                    "title": html_lib.unescape(title).strip(),
                    "area": "",
                    "published_at": norm_date(day),
                }
            )
        return items
    for href, area, title, day in blocks:
        items.append(
            {
                "href": urljoin(base, href),
                "title": html_lib.unescape(title).strip(),
                "area": strip_html(area),
                "published_at": norm_date(day),
            }
        )
    return items


def collect_ggzy_lists(client: HostClient, prog: dict) -> list[dict]:
    host_state = prog["hosts"].setdefault("ggzy", {"lists": {}, "done_lists": False})
    if host_state.get("done_lists") and (LIST_DIR / "ggzy_all.json").exists():
        return json.loads((LIST_DIR / "ggzy_all.json").read_text(encoding="utf-8"))

    catalogs = []
    for ptype, label in (
        ("1", "建筑工程"),
        ("2", "水利工程"),
        ("3", "交通工程"),
        ("4", "其他工程"),
        ("5", "农业工程"),
    ):
        catalogs.append(
            {
                "key": f"jsgc_{ptype}",
                "url": "https://ggzy.ah.gov.cn/jsgc/list",
                "data_base": {
                    "tenderProjectType": ptype,
                    "bulletinNature": "1",
                    "region": "",
                    "jyptId": "",
                },
                "source_label": "工程建设",
                "business": label,
                "info_type": "招标公告",
                "detail_kind": "jsgc",
            }
        )
    catalogs.append(
        {
            "key": "zfcg",
            "url": "https://ggzy.ah.gov.cn/zfcg/list",
            "data_base": {"bulletinNature": "1", "time": "", "region": "", "jyptId": ""},
            "source_label": "政府采购",
            "business": "政府采购",
            "info_type": "采购公告",
            "detail_kind": "zfcg",
        }
    )
    catalogs.append(
        {
            "key": "qtjy",
            "url": "https://ggzy.ah.gov.cn/qtjy/list",
            "data_base": {"bulletinNature": "1", "time": "", "region": "", "jyptId": ""},
            "source_label": "其他交易",
            "business": "其他交易",
            "info_type": "招标公告",
            "detail_kind": "qtjy",
        }
    )

    all_rows = []
    for cat in catalogs:
        page = 1
        older_pages = 0
        while page <= 250:
            cache_file = LIST_DIR / f"{cat['key']}_{page:03d}.html"
            if cache_file.exists():
                html = cache_file.read_text(encoding="utf-8", errors="ignore")
            else:
                payload = dict(cat["data_base"])
                payload["currentPage"] = str(page)
                resp = client.request("POST", cat["url"], data=payload, headers={"Content-Type": "application/x-www-form-urlencoded"})
                if resp.status_code != 200:
                    raise StopHost(client.host, f"HTTP {resp.status_code}")
                html = resp.text
                cache_file.write_text(html, encoding="utf-8")
            rows = parse_ggzy_list(html, "https://ggzy.ah.gov.cn/")
            if not rows:
                break
            kept_this_page = 0
            in_range = 0
            for row in rows:
                day = row["published_at"]
                if in_window(day):
                    in_range += 1
                    if title_kept(row["title"]):
                        kept_this_page += 1
                        all_rows.append({**row, **cat, "page": page})
            days = [r["published_at"] for r in rows if r["published_at"]]
            print(f"[ggzy-list] {cat['key']} p{page} n={len(rows)} in={in_range} keep={kept_this_page} {days[:1]}-{days[-1:]}", flush=True)
            if days and max(days) < DATE_START:
                older_pages += 1
            else:
                older_pages = 0
            if older_pages >= 1 and days and max(days) < DATE_START:
                break
            if days and min(days) < DATE_START and max(days) < DATE_START:
                break
            page += 1
        host_state["lists"][cat["key"]] = page
        save_progress(prog)

    # unique by detail url
    uniq = {}
    for row in all_rows:
        uniq[row["href"]] = row
    rows = list(uniq.values())
    (LIST_DIR / "ggzy_all.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    host_state["done_lists"] = True
    save_progress(prog)
    return rows


def fetch_ggzy_detail(client: HostClient, row: dict) -> str:
    kind = row["detail_kind"]
    guid_m = re.search(r"guid=([^&]+)", row["href"])
    guid = guid_m.group(1) if guid_m else ""
    cache_file = DETAIL_DIR / f"ggzy_{kind}_{guid}.html"
    if cache_file.exists():
        return cache_file.read_text(encoding="utf-8", errors="ignore")
    if kind == "jsgc":
        url = "https://ggzy.ah.gov.cn/jsgc/newDetailSub"
        typ = "tender"
    elif kind == "zfcg":
        url = "https://ggzy.ah.gov.cn/zfcg/newDetailSub"
        typ = "bulletin"
    else:
        url = "https://ggzy.ah.gov.cn/qtjy/newDetailSub"
        typ = "bulletin"
    resp = client.request(
        "POST",
        url,
        data={"type": typ, "bulletinNature": "1", "guid": guid, "statusGuid": ""},
        headers={"X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded"},
    )
    cache_file.write_text(resp.text, encoding="utf-8")
    return resp.text


def collect_ccgp_lists(client: HostClient, prog: dict) -> list[dict]:
    host_state = prog["hosts"].setdefault("ccgp", {"done_lists": False})
    out_file = LIST_DIR / "ccgp_all.json"
    if host_state.get("done_lists") and out_file.exists():
        return json.loads(out_file.read_text(encoding="utf-8"))
    rows = []
    page = 1
    empty_new = 0
    while page <= 80:
        cache_file = LIST_DIR / f"ccgp_{page:03d}.json"
        if cache_file.exists():
            data = json.loads(cache_file.read_text(encoding="utf-8"))
        else:
            payload = {
                "pageNo": page,
                "pageSize": 15,
                "categoryCode": "ZcyAnnouncement2",
                "districtCode": ["340000"],
                "leaf": "0",
                "_t": int(time.time() * 1000),
            }
            resp = client.request(
                "POST",
                "https://www.ccgp-anhui.gov.cn/portal/category",
                json=payload,
                headers={
                    "Accept": "application/json, text/plain, */*",
                    "Origin": "https://www.ccgp-anhui.gov.cn",
                    "Content-Type": "application/json",
                },
            )
            data = resp.json()
            cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        block = (((data or {}).get("result") or {}).get("data") or {})
        items = block.get("data") or []
        if not items:
            break
        days = []
        in_range = 0
        for it in items:
            ts = it.get("publishDate")
            day = datetime.fromtimestamp(ts / 1000, CST).strftime("%Y-%m-%d") if ts else ""
            days.append(day)
            title = (it.get("title") or "").strip()
            if in_window(day):
                in_range += 1
                if title_kept(title):
                    article_id = it.get("articleId") or ""
                    detail_url = (
                        "https://www.ccgp-anhui.gov.cn/site/detail?"
                        f"parentId=oJCosldFbaJFzmyFhz1c6Q==&articleId={article_id}"
                    )
                    rows.append(
                        {
                            "articleId": article_id,
                            "title": title,
                            "published_at": day,
                            "href": detail_url,
                            "author": it.get("author") or "",
                            "district": it.get("districtName") or "",
                            "pathName": it.get("pathName") or "",
                            "budgetPrice": it.get("budgetPrice") or "",
                            "source_label": "政府采购",
                            "business": "政府采购",
                            "info_type": "采购公告",
                        }
                    )
        print(f"[ccgp-list] p{page} n={len(items)} in={in_range} {days[:1]}-{days[-1:]}", flush=True)
        valid_days = [d for d in days if d]
        if valid_days and max(valid_days) < DATE_START:
            empty_new += 1
        else:
            empty_new = 0
        if empty_new >= 1:
            break
        page += 1
    uniq = {r["href"]: r for r in rows}
    rows = list(uniq.values())
    out_file.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    host_state["done_lists"] = True
    save_progress(prog)
    return rows


def fetch_ccgp_detail(client: HostClient, row: dict) -> dict:
    article_id = row["articleId"]
    cache_file = DETAIL_DIR / f"ccgp_{article_id.replace('/', '_')}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    resp = client.request(
        "GET",
        "https://www.ccgp-anhui.gov.cn/portal/detail",
        params={
            "articleId": article_id,
            "parentId": "oJCosldFbaJFzmyFhz1c6Q==",
            "timestamp": int(time.time() * 1000),
        },
        headers={"Accept": "application/json, text/plain, */*"},
    )
    data = resp.json()
    cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def enrich_from_text(item: dict, text: str) -> dict:
    item["detail"] = clip(text, 1800)
    item["summary"] = clip(text, 280)
    if not item.get("buyer"):
        item["buyer"] = extract_field(
            text,
            [
                r"(?:采购人|招标人|采购单位|招标单位)(?:名称|信息)?[:：]\s*([^\s。；;]{2,80})",
                r"名\s*称[:：]\s*([^\s。；;]{2,80})",
            ],
        )
    if not item.get("place"):
        item["place"] = extract_field(
            text,
            [
                r"(?:建设地点|项目地点|服务地点|实施地点|交货地点|项目实施地点)[:：]\s*([^。；;\n]{2,80})",
            ],
        )
    if not item.get("budget"):
        item["budget"] = extract_field(
            text,
            [
                r"(?:预算金额|合同估算价|最高限价|采购预算|项目预算)[:：]\s*([^。；;\n]{1,40})",
            ],
        )
    return item


def collect_details(prog: dict) -> list[dict]:
    items = []
    ggzy_rows = json.loads((LIST_DIR / "ggzy_all.json").read_text(encoding="utf-8")) if (LIST_DIR / "ggzy_all.json").exists() else []
    ccgp_rows = json.loads((LIST_DIR / "ccgp_all.json").read_text(encoding="utf-8")) if (LIST_DIR / "ccgp_all.json").exists() else []

    if "ggzy.ah.gov.cn" not in prog.get("stop", {}):
        client = HostClient("ggzy.ah.gov.cn", "https://ggzy.ah.gov.cn/jsgc/list")
        try:
            for i, row in enumerate(ggzy_rows, 1):
                html = fetch_ggzy_detail(client, row)
                text = strip_html(html)
                if "此流程暂无信息" in text and len(text) < 40:
                    continue
                if not has_work(text):
                    continue
                item = make_item(
                    site="安徽省公共资源交易监管网",
                    source_label=row["source_label"],
                    business=row["business"],
                    info_type=row["info_type"],
                    title=row["title"],
                    url=row["href"],
                    detail_url=row["href"],
                    published_at=row["published_at"],
                    platform="安徽省公共资源交易监管网",
                    place=row.get("area") or "",
                )
                enrich_from_text(item, text)
                items.append(item)
                if i % 20 == 0:
                    print(f"[ggzy-detail] {i}/{len(ggzy_rows)} kept={len(items)}", flush=True)
        except StopHost as exc:
            prog.setdefault("stop", {})[exc.host] = exc.reason
            save_progress(prog)
            print(f"[stop] {exc.host} {exc.reason}", flush=True)

    if "www.ccgp-anhui.gov.cn" not in prog.get("stop", {}):
        client = HostClient("www.ccgp-anhui.gov.cn", "https://www.ccgp-anhui.gov.cn/site/category")
        try:
            for i, row in enumerate(ccgp_rows, 1):
                data = fetch_ccgp_detail(client, row)
                payload = (((data or {}).get("result") or {}).get("data") or {})
                text = strip_html(payload.get("content") or "")
                if not has_work(text):
                    continue
                item = make_item(
                    site="安徽省政府采购网",
                    source_label="政府采购",
                    business="政府采购",
                    info_type="采购公告",
                    title=row["title"],
                    url=row["href"],
                    detail_url=row["href"],
                    published_at=row["published_at"],
                    buyer=payload.get("author") or row.get("author") or "",
                    place=row.get("district") or "",
                    budget=str(payload.get("budgetPrice") or row.get("budgetPrice") or ""),
                    platform="安徽省政府采购网",
                )
                enrich_from_text(item, text)
                items.append(item)
                if i % 20 == 0:
                    print(f"[ccgp-detail] {i}/{len(ccgp_rows)} kept={len(items)}", flush=True)
        except StopHost as exc:
            prog.setdefault("stop", {})[exc.host] = exc.reason
            save_progress(prog)
            print(f"[stop] {exc.host} {exc.reason}", flush=True)
    return items


def dedupe(items: list[dict]) -> list[dict]:
    best = {}
    for item in items:
        key = re.sub(r"\s+", "", item["title"]) + "|" + item["published_at"]
        prev = best.get(key)
        if prev is None or len(item.get("detail") or "") > len(prev.get("detail") or ""):
            best[key] = item
    out = list(best.values())
    out.sort(key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    return out


def write_output(items: list[dict], stop: dict) -> dict:
    payload = {
        "scanned_at": now_str(),
        "source": "安徽省公共资源交易监管网 / 安徽省政府采购网",
        "total": len(items),
        "items": items,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    week = [x for x in items if (x.get("published_at") or "") >= WEEK_START]
    summary = {
        "total": len(items),
        "week": len(week),
        "sample": items[0]["title"] if items else "",
        "stop": stop,
        "urls": [
            "https://ggzy.ah.gov.cn/",
            "https://www.ccgp-anhui.gov.cn/",
        ],
    }
    (CACHE / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


def main() -> None:
    ensure_dirs()
    prog = load_progress()
    ggzy = HostClient("ggzy.ah.gov.cn", "https://ggzy.ah.gov.cn/jsgc/list")
    ccgp = HostClient("www.ccgp-anhui.gov.cn", "https://www.ccgp-anhui.gov.cn/")
    try:
        collect_ggzy_lists(ggzy, prog)
    except StopHost as exc:
        prog.setdefault("stop", {})[exc.host] = exc.reason
        save_progress(prog)
        print(f"[stop] {exc.host} {exc.reason}", flush=True)
    try:
        collect_ccgp_lists(ccgp, prog)
    except StopHost as exc:
        prog.setdefault("stop", {})[exc.host] = exc.reason
        save_progress(prog)
        print(f"[stop] {exc.host} {exc.reason}", flush=True)
    items = collect_details(prog)
    items = [x for x in items if in_window(x.get("published_at") or "") and title_kept(x.get("title") or "") and has_work(x.get("detail") or "")]
    items = dedupe(items)
    write_output(items, prog.get("stop") or {})


if __name__ == "__main__":
    main()
