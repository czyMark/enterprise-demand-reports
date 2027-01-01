# -*- coding: utf-8 -*-
"""Collect Shanxi public demand notices from official sites only."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import html as html_lib
import io
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from pypdf import PdfReader

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "shanxi"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_shanxi.json"
PROGRESS = CACHE / "progress.json"
LOG = CACHE / "crawl.log"

DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
INTERVAL = 1.15
CST = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
CTX = ssl._create_unverified_context()
STOP_CODES = {403, 405, 429}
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
    "候选人",
    "控制价",
    "最高投标限价",
    "招标计划",
    "合同公示",
    "合同公告",
)
KEEP_HINTS = ("招标", "采购", "磋商", "谈判", "询价", "资审", "资格预审", "征集")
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
    "项目规模",
    "招标内容与范围",
    "简要规格描述",
)
PREC_HOST = "prec.sxzwfw.gov.cn"
CCGP_HOST = "www.ccgp-shanxi.gov.cn"

LIST_DIR.mkdir(parents=True, exist_ok=True)
DETAIL_DIR.mkdir(parents=True, exist_ok=True)


class StopCollect(Exception):
    def __init__(self, host: str, reason: str):
        super().__init__(reason)
        self.host = host
        self.reason = reason


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"{now_str()} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_progress() -> dict:
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text(encoding="utf-8"))
    return {"hosts": {}, "stop": {}, "last": {}}


def save_progress(prog: dict) -> None:
    PROGRESS.write_text(json.dumps(prog, ensure_ascii=False, indent=2), encoding="utf-8")


class HostClient:
    def __init__(self, host: str, referer: str, prog: dict):
        self.host = host
        self.referer = referer
        self.prog = prog
        self.last = float(prog.get("last", {}).get(host) or 0)

    def wait(self) -> None:
        gap = time.time() - self.last
        if gap < INTERVAL:
            time.sleep(INTERVAL - gap)

    def request(self, method: str, url: str, data=None, json_body=None, headers=None, dest: Path | None = None):
        if self.host in self.prog.get("stop", {}):
            raise StopCollect(self.host, self.prog["stop"][self.host])
        self.wait()
        h = {
            "User-Agent": UA,
            "Referer": self.referer,
            "Accept": "text/html,application/xhtml+xml,application/json,*/*",
        }
        if headers:
            h.update(headers)
        body = None
        if json_body is not None:
            body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            h["Content-Type"] = "application/json;charset=UTF-8"
        elif data is not None:
            body = urllib.parse.urlencode(data).encode("utf-8")
            h["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=40, context=CTX) as resp:
                raw = resp.read()
                status = resp.status
                ctype = resp.headers.get("Content-Type") or ""
        except urllib.error.HTTPError as e:
            raw = e.read() if hasattr(e, "read") else b""
            status = e.code
            ctype = e.headers.get("Content-Type") if e.headers else ""
            self.last = time.time()
            self.prog.setdefault("last", {})[self.host] = self.last
            save_progress(self.prog)
            if dest is not None:
                dest.write_bytes(raw)
            if status in STOP_CODES:
                reason = f"HTTP {status} {url}"
                self.prog.setdefault("stop", {})[self.host] = reason
                save_progress(self.prog)
                raise StopCollect(self.host, reason)
            raise
        except Exception as e:
            self.last = time.time()
            self.prog.setdefault("last", {})[self.host] = self.last
            save_progress(self.prog)
            raise StopCollect(self.host, f"request failed {url}: {type(e).__name__} {e}")
        self.last = time.time()
        self.prog.setdefault("last", {})[self.host] = self.last
        save_progress(self.prog)
        if dest is not None:
            dest.write_bytes(raw)
        if raw[:4] == b"%PDF" or "pdf" in (ctype or "").lower():
            return status, raw, ""
        text = raw.decode("utf-8", "replace")
        self._check_block(url, status, text, ctype)
        return status, raw, text

    def _check_block(self, url: str, status: int, text: str, ctype: str) -> None:
        low = text.lower()
        reasons = []
        if status in STOP_CODES:
            reasons.append(f"HTTP {status}")
        if any(k in text for k in ("验证码", "请完成安全验证", "滑动验证")) or "captcha" in low:
            reasons.append("验证码")
        if any(k in text for k in ("签名无效", "签名错误", "invalid sign", "sign校验")):
            reasons.append("签名接口")
        login_wall = ("请先登录" in text or "用户登录" in text) and ("cs_xq_content" not in text) and ("招标" not in text[:800])
        if login_wall and "login" in low:
            reasons.append("登录墙")
        if reasons:
            reason = f"{'+'.join(reasons)} {url}"
            self.prog.setdefault("stop", {})[self.host] = reason
            save_progress(self.prog)
            raise StopCollect(self.host, reason)


def clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:n]


def strip_html(raw: str) -> str:
    text = raw or ""
    text = re.sub(r"(?is)<!--.*?-->", " ", text)
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    text = text.replace("\xa0", " ").replace("\u200d", "")
    return re.sub(r"\s+", " ", text).strip()


def norm_day(value: str) -> str:
    value = (value or "").strip()
    m = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", value)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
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
    return any(w in t for w in KEEP_HINTS)


def extract_field(text: str, patterns: list[str]) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ；;。,，:：")
            val = re.split(
                r"(?:资金来源|项目资金|，资金|。|；|;|建设地点|招标范围|项目规模|联系人|地址)",
                val,
            )[0].strip(" ；;。,，:：")
            if val and val not in ("/", "-", "无", "详见公告"):
                return clip(val, 80)
    return ""


def has_work(detail: str) -> bool:
    if not detail or len(detail) < 80:
        return False
    return any(h in detail for h in WORK_HINTS) or len(detail) >= 200


def https_prec(url: str) -> str:
    url = (url or "").strip()
    url = url.replace("http://prec.sxzwfw.gov.cn:80/", "https://prec.sxzwfw.gov.cn/")
    url = url.replace("http://prec.sxzwfw.gov.cn/", "https://prec.sxzwfw.gov.cn/")
    return url


def parse_prec_list(html: str) -> tuple[int, list[dict]]:
    count_m = re.search(r"count:\s*(\d+)", html)
    count = int(count_m.group(1)) if count_m else 0
    rows = []
    blocks = re.findall(
        r'<a href="([^"]+)"[^>]*class="cs_two_c_2">\s*<p class="cs_bz_cont">\s*(.*?)\s*</p>\s*<p class="cs_bz_cont_1">\s*<span>交易场所：([^<]*)</span>\s*<span class="cs_bz_cont_1_time">([^<]+)</span>',
        html,
        re.S,
    )
    for href, title, origin, day in blocks:
        rows.append(
            {
                "href": https_prec(href),
                "title": strip_html(title),
                "origin": origin.strip(),
                "published_at": norm_day(day),
            }
        )
    return count, rows


def prec_query_url(page: int) -> str:
    if page <= 1:
        return "https://prec.sxzwfw.gov.cn/queryContent-jyxx.jspx"
    return f"https://prec.sxzwfw.gov.cn/queryContent_{page}-jyxx.jspx"


def collect_prec_lists(client: HostClient, channel_id: str, key: str) -> list[dict]:
    out_file = LIST_DIR / f"prec_{key}_all.json"
    host_state = client.prog["hosts"].setdefault(f"prec_{key}", {"done_lists": False, "page": 1})
    if host_state.get("done_lists") and out_file.exists():
        return json.loads(out_file.read_text(encoding="utf-8"))
    rows = []
    page = 1
    total = None
    form = {
        "title": "",
        "channelId": channel_id,
        "origin": "",
        "inDates": "",
        "beginTime": DATE_START,
        "endTime": DATE_END,
        "ext": "",
    }
    while page <= 80:
        cache_file = LIST_DIR / f"prec_{key}_{page:03d}.html"
        if cache_file.exists() and cache_file.stat().st_size > 1000:
            html = cache_file.read_text(encoding="utf-8", errors="replace")
        else:
            _, _, html = client.request(
                "POST",
                prec_query_url(page),
                data=form,
                dest=cache_file,
            )
        count, items = parse_prec_list(html)
        if total is None:
            total = count
        log(f"[prec-{key}] p{page} n={len(items)} count={count} days={items[0]['published_at'] if items else '-'}~{items[-1]['published_at'] if items else '-'}")
        if not items:
            break
        rows.extend(items)
        if total and page * 10 >= total:
            break
        page += 1
        host_state["page"] = page
        save_progress(client.prog)
    uniq = {}
    for r in rows:
        if in_window(r["published_at"]) and title_kept(r["title"]):
            uniq[r["href"]] = r
    kept = list(uniq.values())
    out_file.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    host_state["done_lists"] = True
    save_progress(client.prog)
    log(f"[prec-{key}] kept {len(kept)} / listed {len(rows)}")
    return kept


def extract_prec_detail(html: str) -> tuple[str, str, str]:
    title = ""
    m = re.search(r'<p class="cs_title_P1">(.*?)</p>', html, re.S)
    if m:
        title = strip_html(m.group(1))
    m = re.search(r'<div class="cs_xq_content">(.*)</div>\s*<br/>\s*</div>', html, re.S)
    if not m:
        m = re.search(r'<div class="cs_xq_content">(.*)', html, re.S)
    chunk = m.group(1) if m else html
    body = strip_html(chunk)
    follow = ""
    iframe = re.search(r"<iframe[^>]+src=['\"]([^'\"]+)['\"]", chunk, re.I)
    if iframe:
        follow = iframe.group(1).strip()
    else:
        link = re.search(r"https?://[^\s<>'\"]+", chunk)
        if link:
            follow = link.group(0).strip()
    return title, body, follow


def pdf_text(raw: bytes) -> str:
    reader = PdfReader(io.BytesIO(raw))
    parts = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def follow_public_detail(prog: dict, follow_url: str, referer: str) -> str:
    if not follow_url:
        return ""
    host = urlparse(follow_url).hostname or ""
    if not host:
        return ""
    client = HostClient(host, referer, prog)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", follow_url)[-80:]
    if follow_url.lower().endswith(".pdf") or "/upload/wj/" in follow_url:
        cache_file = DETAIL_DIR / f"follow_{safe}.pdf"
        if cache_file.exists() and cache_file.stat().st_size > 100:
            raw = cache_file.read_bytes()
        else:
            _, raw, _ = client.request("GET", follow_url, dest=cache_file)
        try:
            return pdf_text(raw)
        except Exception as e:
            log(f"[follow-pdf] parse fail {follow_url}: {e}")
            return ""
    cache_file = DETAIL_DIR / f"follow_{safe}.html"
    if cache_file.exists() and cache_file.stat().st_size > 200:
        html = cache_file.read_text(encoding="utf-8", errors="replace")
    else:
        _, _, html = client.request("GET", follow_url, dest=cache_file)
    iframe = re.search(r"<iframe[^>]+src=['\"]([^'\"]+)['\"]", html, re.I)
    if iframe:
        return follow_public_detail(prog, iframe.group(1).strip(), follow_url)
    m = re.search(r'<div class="article"[^>]*>(.*?)</div>', html, re.S)
    text = strip_html(m.group(1) if m else html)
    return text


def fetch_prec_detail(client: HostClient, href: str) -> str:
    name = href.rstrip("/").split("/")[-1]
    cache_file = DETAIL_DIR / name
    if cache_file.exists() and cache_file.stat().st_size > 500:
        return cache_file.read_text(encoding="utf-8", errors="replace")
    _, _, html = client.request("GET", href, dest=cache_file)
    return html


def collect_ccgp_lists(client: HostClient) -> list[dict]:
    out_file = LIST_DIR / "ccgp_all.json"
    host_state = client.prog["hosts"].setdefault("ccgp", {"done_lists": False})
    if host_state.get("done_lists") and out_file.exists():
        return json.loads(out_file.read_text(encoding="utf-8"))
    rows = []
    cats = [
        ("ZcyAnnouncement1", "采购公告"),
        ("ZcyAnnouncement10", "征集公告"),
    ]
    for cat, label in cats:
        page = 1
        while page <= 40:
            cache_file = LIST_DIR / f"ccgp_{cat}_{page:03d}.json"
            if cache_file.exists() and cache_file.stat().st_size > 20:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
            else:
                payload = {
                    "pageNo": page,
                    "pageSize": 15,
                    "categoryCode": cat,
                    "publishDateBegin": DATE_START,
                    "publishDateEnd": DATE_END,
                    "_t": int(time.time() * 1000),
                }
                _, raw, text = client.request(
                    "POST",
                    "https://www.ccgp-shanxi.gov.cn/portal/category",
                    json_body=payload,
                    headers={
                        "Origin": "https://www.ccgp-shanxi.gov.cn",
                        "Accept": "application/json, text/plain, */*",
                    },
                    dest=cache_file,
                )
                data = json.loads(text)
            if not data.get("success"):
                err = str(data.get("error") or data)
                if any(k in err for k in ("签名", "sign", "登录", "验证")):
                    raise StopCollect(client.host, f"CCGP list blocked: {err}")
                log(f"[ccgp] {cat} p{page} unsuccessful {err[:200]}")
                break
            block = ((data.get("result") or {}).get("data") or {})
            items = block.get("data") or []
            total = block.get("total") or 0
            log(f"[ccgp] {cat} p{page} n={len(items)} total={total}")
            if not items:
                break
            for it in items:
                ts = it.get("publishDate")
                day = datetime.fromtimestamp(ts / 1000, CST).strftime("%Y-%m-%d") if ts else ""
                title = (it.get("title") or "").strip()
                if not in_window(day) or not title_kept(title):
                    continue
                article_id = it.get("articleId") or ""
                detail_url = (
                    "https://www.ccgp-shanxi.gov.cn/site/detail?"
                    + urllib.parse.urlencode({"articleId": article_id})
                )
                rows.append(
                    {
                        "articleId": article_id,
                        "title": title,
                        "published_at": day,
                        "href": detail_url,
                        "author": it.get("author") or "",
                        "district": it.get("districtName") or "",
                        "pathName": it.get("pathName") or label,
                        "budgetPrice": it.get("budgetPrice") or "",
                        "purchaseName": it.get("purchaseName") or "",
                        "source_label": "政府采购",
                    }
                )
            if page * 15 >= total:
                break
            page += 1
    uniq = {r["href"]: r for r in rows}
    kept = list(uniq.values())
    out_file.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    host_state["done_lists"] = True
    save_progress(client.prog)
    log(f"[ccgp] kept {len(kept)}")
    return kept


def fetch_ccgp_detail(client: HostClient, article_id: str) -> dict:
    safe = article_id.replace("/", "_").replace("+", "-")
    cache_file = DETAIL_DIR / f"ccgp_{safe}.json"
    if cache_file.exists() and cache_file.stat().st_size > 20:
        return json.loads(cache_file.read_text(encoding="utf-8"))
    q = urllib.parse.urlencode({"articleId": article_id, "timestamp": int(time.time() * 1000)})
    _, _, text = client.request(
        "GET",
        "https://www.ccgp-shanxi.gov.cn/portal/detail?" + q,
        headers={"Accept": "application/json, text/plain, */*"},
        dest=cache_file,
    )
    return json.loads(text)


def enrich(item: dict, text: str) -> dict:
    item["detail"] = clip(text, 1800)
    item["summary"] = clip(text, 280)
    if not item.get("buyer"):
        item["buyer"] = extract_field(
            text,
            [
                r"(?:招标人为|采购人为)\s*([^。；;，,]{2,40})",
                r"名\s*称[:：]\s*([^。；;]{2,40})",
                r"(?:采购人|招标人|采购单位|招标单位)(?:名称)?[:：]\s*([^。；;，,]{2,40})",
            ],
        )
    if not item.get("place"):
        item["place"] = extract_field(
            text,
            [
                r"(?:建设地点|项目地点|服务地点|实施地点|交货地点|项目实施地点|招标项目所在地区)[:：]\s*([^。；;]{2,40})",
            ],
        )
    if not item.get("budget"):
        item["budget"] = extract_field(
            text,
            [
                r"(?:预算金额(?:（元）)?|合同估算价|最高限价(?:（元）)?|采购预算|项目预算|工程投资额约?)[:：]?\s*([^。；;\n]{1,40})",
            ],
        )
    return item


def make_item(**kwargs) -> dict:
    detail = clip(kwargs.get("detail") or "", 1800)
    summary = clip(kwargs.get("summary") or detail, 280)
    return {
        "site": kwargs.get("site") or "",
        "source_label": kwargs.get("source_label") or "",
        "region": "山西省",
        "business": kwargs.get("business") or "",
        "info_type": kwargs.get("info_type") or "招标公告",
        "title": kwargs.get("title") or "",
        "url": kwargs.get("url") or "",
        "detail_url": kwargs.get("detail_url") or "",
        "summary": summary,
        "detail": detail,
        "buyer": kwargs.get("buyer") or "",
        "place": kwargs.get("place") or "",
        "budget": kwargs.get("budget") or "",
        "platform": kwargs.get("platform") or "",
        "published_at": kwargs.get("published_at") or "",
    }


def collect_details(prog: dict) -> list[dict]:
    items = []
    prec_gc = json.loads((LIST_DIR / "prec_gc_all.json").read_text(encoding="utf-8")) if (LIST_DIR / "prec_gc_all.json").exists() else []
    prec_zc = json.loads((LIST_DIR / "prec_zc_all.json").read_text(encoding="utf-8")) if (LIST_DIR / "prec_zc_all.json").exists() else []
    ccgp_rows = json.loads((LIST_DIR / "ccgp_all.json").read_text(encoding="utf-8")) if (LIST_DIR / "ccgp_all.json").exists() else []

    if PREC_HOST not in prog.get("stop", {}):
        client = HostClient(PREC_HOST, "https://prec.sxzwfw.gov.cn/jyxxgc/index.jhtml", prog)
        try:
            for i, row in enumerate(prec_gc, 1):
                html = fetch_prec_detail(client, row["href"])
                title, text, follow = extract_prec_detail(html)
                title = title or row["title"]
                if not has_work(text) and follow:
                    try:
                        followed = follow_public_detail(prog, follow, row["href"])
                    except StopCollect as e:
                        log(f"STOP {e.host}: {e.reason}")
                        followed = ""
                    if followed:
                        text = followed
                if not title_kept(title) or not has_work(text):
                    log(f"[prec-gc-detail] skip {i}/{len(prec_gc)} {title[:40]}")
                    continue
                item = make_item(
                    site="山西省公共资源交易平台",
                    source_label="工程建设",
                    business="工程建设",
                    info_type="招标公告",
                    title=title,
                    url=row["href"],
                    detail_url=row["href"],
                    published_at=row["published_at"],
                    platform=row.get("origin") or "山西省公共资源交易平台",
                    detail=text,
                )
                items.append(enrich(item, text))
                if i % 20 == 0:
                    log(f"[prec-gc-detail] {i}/{len(prec_gc)} kept={len(items)}")
        except StopCollect as e:
            log(f"STOP {e.host}: {e.reason}")

    seen_titles = {(x["title"], x["published_at"]) for x in items}

    if CCGP_HOST not in prog.get("stop", {}):
        client = HostClient(CCGP_HOST, "https://www.ccgp-shanxi.gov.cn/", prog)
        try:
            for i, row in enumerate(ccgp_rows, 1):
                data = fetch_ccgp_detail(client, row["articleId"])
                inner = ((data.get("result") or {}).get("data") or {}) if isinstance(data, dict) else {}
                content = inner.get("content") or ""
                text = strip_html(content)
                title = (inner.get("title") or row["title"]).strip()
                if not text or not has_work(text):
                    log(f"[ccgp-detail] skip {title[:40]}")
                    continue
                budget = row.get("budgetPrice") or ""
                if budget and not str(budget).endswith("元"):
                    budget = f"{budget}元"
                item = make_item(
                    site="山西政府采购网",
                    source_label="政府采购",
                    business="政府采购",
                    info_type="采购公告",
                    title=title,
                    url=row["href"],
                    detail_url=row["href"],
                    published_at=row["published_at"],
                    buyer=row.get("purchaseName") or "",
                    place=row.get("district") or "",
                    budget=budget,
                    platform=row.get("district") or "山西政府采购网",
                    detail=text,
                )
                items.append(enrich(item, text))
                seen_titles.add((title, row["published_at"]))
        except StopCollect as e:
            log(f"STOP {e.host}: {e.reason}")

    if PREC_HOST not in prog.get("stop", {}):
        client = HostClient(PREC_HOST, "https://prec.sxzwfw.gov.cn/jyxxzc/index.jhtml", prog)
        try:
            for row in prec_zc:
                key = (row["title"], row["published_at"])
                if key in seen_titles:
                    continue
                html = fetch_prec_detail(client, row["href"])
                title, text, follow = extract_prec_detail(html)
                title = title or row["title"]
                if not has_work(text) and follow:
                    try:
                        followed = follow_public_detail(prog, follow, row["href"])
                    except StopCollect:
                        followed = ""
                    if followed:
                        text = followed
                if (title, row["published_at"]) in seen_titles:
                    continue
                if not title_kept(title) or not has_work(text):
                    continue
                item = make_item(
                    site="山西省公共资源交易平台",
                    source_label="政府采购",
                    business="政府采购",
                    info_type="采购公告",
                    title=title,
                    url=row["href"],
                    detail_url=row["href"],
                    published_at=row["published_at"],
                    platform=row.get("origin") or "山西省公共资源交易平台",
                    detail=text,
                )
                items.append(enrich(item, text))
                seen_titles.add((title, row["published_at"]))
        except StopCollect as e:
            log(f"STOP {e.host}: {e.reason}")

    items = [
        x
        for x in items
        if in_window(x.get("published_at") or "") and title_kept(x.get("title") or "") and has_work(x.get("detail") or "")
    ]
    items.sort(key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    return items


def main() -> None:
    log("start Shanxi collect")
    prog = load_progress()
    prec = HostClient(PREC_HOST, "https://prec.sxzwfw.gov.cn/jyxx/index.jhtml", prog)
    ccgp = HostClient(CCGP_HOST, "https://www.ccgp-shanxi.gov.cn/", prog)
    try:
        if PREC_HOST not in prog.get("stop", {}):
            collect_prec_lists(prec, "12", "gc")
            collect_prec_lists(prec, "18", "zc")
    except StopCollect as e:
        log(f"STOP {e.host}: {e.reason}")
    try:
        if CCGP_HOST not in prog.get("stop", {}):
            collect_ccgp_lists(ccgp)
    except StopCollect as e:
        log(f"STOP {e.host}: {e.reason}")

    items = collect_details(prog)
    week = [x for x in items if (x.get("published_at") or "") >= WEEK_START]
    payload = {
        "scanned_at": now_str(),
        "source": "山西省公共资源交易平台 / 山西政府采购网",
        "total": len(items),
        "week_total": len(week),
        "date_start": DATE_START,
        "date_end": DATE_END,
        "stop": prog.get("stop") or {},
        "items": items,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    samples = [x["title"] for x in items[:3]]
    log(f"done total={len(items)} week={len(week)} samples={samples} stop={prog.get('stop')}")


if __name__ == "__main__":
    main()
