# -*- coding: utf-8 -*-
"""Collect public Qinghai tender/procurement notices. Cache-only helper."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html as htmlmod
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "qinghai"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_qinghai.json"
REPORT = CACHE / "report.json"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
BASE = "https://www.qhggzyjy.gov.cn"
LIST_API = BASE + "/inteligentsearch/rest/inteligentSearch/getFullTextData"
START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START
DELAY = 1.15
STOP_CODES = {403, 405, 429}

DROP_WORDS = [
    "中标", "成交", "结果公示", "结果公告", "变更公告", "更正公告", "更正", "澄清",
    "废标", "流标", "终止", "中止", "答疑", "合同公告", "合同公示", "候选人",
]
KEEP_HINTS = ["招标", "采购", "磋商", "谈判", "询价", "资审", "资格预审"]
WORK_HINTS = [
    "招标范围", "采购需求", "项目概况", "建设内容", "招标内容", "采购内容",
    "服务内容", "工程概况", "项目基本情况", "采购项目", "标段", "工期", "服务期",
]

SITE = "青海省公共资源交易网"
REGION = "青海省"


class StopCrawl(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with (CACHE / "crawl.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def sleep():
    time.sleep(DELAY)


def request(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 30):
    h = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.geturl(), resp.read()
    except urllib.error.HTTPError as e:
        body = e.read() if e.fp else b""
        if e.code in STOP_CODES:
            raise StopCrawl(f"HTTP {e.code} {url}")
        return e.code, url, body
    except Exception as e:
        raise StopCrawl(f"请求失败 {url}: {e}")


def looks_blocked(text: str) -> str | None:
    low = text.lower()
    if "验证码" in text and ("请输入" in text or "captcha" in low):
        return "页面出现验证码"
    if "请登录" in text and "招标公告" not in text and "采购公告" not in text:
        return "页面出现登录墙"
    return None


def strip_html(raw: str) -> str:
    raw = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", raw)
    raw = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", raw)
    raw = re.sub(r"(?is)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?is)</p>", "\n", raw)
    raw = re.sub(r"(?is)</h[1-6]>", "\n", raw)
    raw = re.sub(r"(?is)<[^>]+>", " ", raw)
    raw = htmlmod.unescape(raw)
    raw = raw.replace("\xa0", " ").replace("\u3000", " ")
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n\s*\n+", "\n", raw)
    return raw.strip()


def clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:n]


def should_drop(title: str) -> bool:
    t = title or ""
    if any(w in t for w in DROP_WORDS):
        # keep titles that are clearly demand notices even if they mention 二次/重新
        if any(k in t for k in ["招标公告", "采购公告", "磋商公告", "谈判公告", "询价公告", "资格预审公告"]):
            if not any(w in t for w in ["中标", "成交公告", "结果公告", "废标", "流标", "终止公告", "更正公告", "变更公告"]):
                return False
        return True
    if not any(k in t for k in KEEP_HINTS):
        return True
    return False


def extract_field(text: str, patterns: list[str]) -> str:
    for p in patterns:
        m = re.search(p, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:　")
            if 1 < len(val) < 120:
                return val
    return ""


def parse_detail(html: str) -> tuple[str, str, str, str]:
    title = ""
    m = re.search(r'(?is)<h3[^>]*class="[^"]*ewb-info-tt[^"]*"[^>]*>(.*?)</h3>', html)
    if not m:
        m = re.search(r'(?is)<h2[^>]*class="[^"]*particulars-title[^"]*"[^>]*>(.*?)</h2>', html)
    if m:
        title = strip_html(m.group(1))
    content = ""
    m = re.search(r'(?is)<div[^>]*class="[^"]*ewb-info-content[^"]*"[^>]*>(.*?)</div>\s*(?:<div|</div>)', html)
    if not m:
        m = re.search(r'(?is)<div[^>]*class="[^"]*ewb-info-content[^"]*"[^>]*>(.*)', html)
    if m:
        content = strip_html(m.group(1))
    if len(content) < 80:
        content = strip_html(html)
    buyer = extract_field(content, [
        r"招标人[:：]\s*([^\n。；;]{2,80})",
        r"采购人[:：]\s*([^\n。；;]{2,80})",
        r"采购单位[:：]\s*([^\n。；;]{2,80})",
        r"项目业主为\s*([^\n，,。；;]{2,80})",
    ])
    place = extract_field(content, [
        r"建设地点[:：]\s*([^\n。；;]{2,80})",
        r"项目地点[:：]\s*([^\n。；;]{2,80})",
        r"服务地点[:：]\s*([^\n。；;]{2,80})",
        r"交货地点[:：]\s*([^\n。；;]{2,80})",
    ])
    budget = extract_field(content, [
        r"预算金额[:：]\s*([^\n。；;]{1,40})",
        r"采购预算[:：]\s*([^\n。；;]{1,40})",
        r"最高限价[:：]\s*([^\n。；;]{1,40})",
        r"合同估算价[:：]\s*([^\n。；;]{1,40})",
        r"招标控制价[:：]\s*([^\n。；;]{1,40})",
        r"项目总投资[:：]?\s*([^\n。；;]{1,40})",
    ])
    return title, content, buyer, place, budget


def abs_url(path: str) -> str:
    if not path:
        return ""
    if path.startswith("http"):
        return path
    if not path.startswith("/"):
        path = "/" + path
    return BASE + path


def fetch_list(category: str, page_index: int, page_size: int = 20) -> dict:
    payload = {
        "token": "",
        "pn": page_index * page_size,
        "rn": page_size,
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "title",
        "cnum": "001;002;003;004;005;006;007;008;009;010",
        "sort": '{"showdate":"0"}',
        "ssort": "title",
        "cl": 200,
        "terminal": "",
        "condition": [{"fieldName": "categorynum", "isLike": True, "likeType": 2, "equal": category}],
        "time": [{"fieldName": "showdate", "startTime": f"{START} 00:00:00", "endTime": f"{END} 23:59:59"}],
        "highlights": "title",
        "statistics": None,
        "unionCondition": None,
        "accuracy": "100",
        "noParticiple": "0",
        "searchRange": None,
        "isBusiness": 1,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    st, _, raw = request(
        LIST_API,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Referer": f"{BASE}/ggzy/jyxx/{category[:6]}/{category}/transinfo_list.html",
            "Origin": BASE,
        },
    )
    text = raw.decode("utf-8", "ignore")
    blocked = looks_blocked(text)
    if blocked:
        raise StopCrawl(blocked)
    if st != 200:
        raise StopCrawl(f"列表 HTTP {st}")
    data = json.loads(text)
    (LIST_DIR / f"{category}_{page_index:03d}.json").write_text(text, encoding="utf-8")
    return data.get("result") or {}


def resolve_detail_url(rec: dict) -> str:
    link = rec.get("linkurl") or ""
    if "projectDetail.html" in link or not link:
        infoid = (rec.get("id") or "").split("_")[0]
        if rec.get("gonggaoguid") and rec["gonggaoguid"][0]:
            infoid = rec["gonggaoguid"][0]
        json_url = f"{BASE}/qhztbjson/getDetails/{infoid}.json"
        st, _, raw = request(json_url, headers={"Referer": BASE + "/ggzy/projectDetail.html"})
        sleep()
        if st == 200:
            try:
                info = json.loads(raw.decode("utf-8", "ignore"))
                lst = info.get("infoList") or []
                if lst and lst[0].get("visiturl"):
                    visit = lst[0]["visiturl"]
                    # try city prefix from original link if any
                    if link.startswith("/") and link.count("/") >= 2:
                        prefix = "/" + link.strip("/").split("/")[0]
                        if prefix not in ("/ggzy", "/jyxx"):
                            return abs_url(prefix + visit)
                    return abs_url("/ggzy" + visit if visit.startswith("/jyxx") else visit)
            except Exception:
                pass
        if link:
            return abs_url(link)
        return abs_url(f"/ggzy/projectDetail.html?infoid={infoid}&categorynum={rec.get('categorynum','')}")
    return abs_url(link)


def collect_category(category: str, source_label: str, business: str, info_type: str) -> list[dict]:
    items = []
    page = 0
    total = None
    while True:
        result = fetch_list(category, page)
        sleep()
        recs = result.get("records") or []
        if total is None:
            total = int(result.get("totalcount") or 0)
            log(f"{category} total={total}")
        if not recs:
            break
        for rec in recs:
            title = strip_html(rec.get("title") or rec.get("titleNoHtml") or "")
            showdate = (rec.get("showdate") or rec.get("webdate") or "")[:10]
            if showdate and (showdate < START or showdate > END):
                continue
            if should_drop(title):
                continue
            detail_url = resolve_detail_url(rec)
            items.append({
                "title": title,
                "published_at": showdate,
                "detail_url": detail_url,
                "url": detail_url,
                "source_label": source_label,
                "business": business,
                "info_type": info_type,
                "xiaquname": rec.get("xiaquname") or "",
            })
        page += 1
        if page * 20 >= total or page > 80:
            break
    return items


def fill_detail(item: dict) -> dict | None:
    url = item["detail_url"]
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", urllib.parse.urlparse(url).path)[-120:]
    cache_path = DETAIL_DIR / f"{safe}.html"
    if cache_path.exists() and cache_path.stat().st_size > 500:
        html = cache_path.read_text(encoding="utf-8", errors="ignore")
        st = 200
    else:
        st, final, raw = request(url, headers={"Referer": BASE + "/ggzy/"})
        sleep()
        html = raw.decode("utf-8", "ignore")
        blocked = looks_blocked(html)
        if blocked:
            raise StopCrawl(blocked)
        if st != 200 or len(html) < 400:
            log(f"skip detail {st} {url}")
            return None
        cache_path.write_text(html, encoding="utf-8")
        url = final or url
    title2, content, buyer, place, budget = parse_detail(html)
    if title2 and len(title2) > 8:
        item["title"] = title2
    if should_drop(item["title"]):
        return None
    if len(content) < 80 or not any(h in content for h in WORK_HINTS):
        log(f"no work content {item['title'][:40]}")
        return None
    detail = content[:1800]
    item.update({
        "site": SITE,
        "region": REGION,
        "url": url,
        "detail_url": url,
        "summary": clip(content, 280),
        "detail": detail,
        "buyer": buyer,
        "place": place or item.get("xiaquname") or "",
        "budget": budget,
        "platform": SITE,
    })
    item.pop("xiaquname", None)
    return item


def main():
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    report = {
        "official_url": BASE + "/ggzy/",
        "can_collect": False,
        "total": 0,
        "week_count": 0,
        "sample_titles": [],
        "stop_reason": "无",
    }
    try:
        raw_items = []
        raw_items += collect_category("001001001", "招标公告", "工程建设", "招标公告")
        raw_items += collect_category("001001002", "资格预审公告", "工程建设", "招标公告")
        raw_items += collect_category("001002001", "采购公告", "政府采购", "采购公告")
        # dedupe by url+title
        seen = set()
        uniq = []
        for it in raw_items:
            key = (it["detail_url"], it["title"])
            if key in seen:
                continue
            seen.add(key)
            uniq.append(it)
        log(f"candidates {len(uniq)}")
        kept = []
        for i, it in enumerate(uniq, 1):
            filled = fill_detail(it)
            if filled:
                kept.append(filled)
            if i % 20 == 0:
                log(f"details {i}/{len(uniq)} kept={len(kept)}")
        kept.sort(key=lambda x: x.get("published_at") or "", reverse=True)
        payload = {
            "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": SITE,
            "total": len(kept),
            "items": kept,
        }
        OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        report.update({
            "can_collect": True,
            "total": len(kept),
            "week_count": sum(1 for x in kept if (x.get("published_at") or "") >= WEEK_START),
            "sample_titles": [x["title"] for x in kept[:5]],
            "stop_reason": "无",
        })
    except StopCrawl as e:
        report["can_collect"] = False
        report["stop_reason"] = e.reason
        log("STOP " + e.reason)
        if OUT.exists():
            try:
                old = json.loads(OUT.read_text(encoding="utf-8"))
                report["total"] = old.get("total") or 0
            except Exception:
                pass
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
