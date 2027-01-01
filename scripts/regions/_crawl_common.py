# Shared helpers for regional extra crawls. Not part of scripts/.
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import hashlib
import html as html_lib
import json
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
CTX = ssl.create_default_context()
DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
INTERVAL = 1.15
STOP_CODES = {403, 405, 429}
DROP_TITLE = re.compile(
    r"中标|成交|结果公示|结果公告|变更公告|更正公告|废标|流标|终止|答疑|澄清|"
    r"候选人|异常公告|合同公示|失败公告|资格预审结果"
)
KEEP_HINT = re.compile(r"招标公告|采购公告|磋商|谈判|询价|资格预审公告|公开招标|竞争性")
WORK_HINT = re.compile(
    r"招标范围|招标内容|项目规模|工程规模|采购需求|采购内容|项目概况|"
    r"建设内容|服务内容|标段|工作内容|货物需求|简要规格"
)
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
CAPTCHA_RE = re.compile(r"验证码|滑动验证|请完成安全验证")
LOGIN_RE = re.compile(r"请先登录|用户登录后|登录超时")


class StopCrawl(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Fetcher:
    def __init__(self, cache_dir: str, referer: str = ""):
        self.cache_dir = cache_dir
        self.referer = referer
        self.last = 0.0
        socket.setdefaulttimeout(40)
        os.makedirs(cache_dir, exist_ok=True)
        os.makedirs(os.path.join(cache_dir, "lists"), exist_ok=True)
        os.makedirs(os.path.join(cache_dir, "details"), exist_ok=True)

    def wait(self):
        gap = time.time() - self.last
        if self.last and gap < INTERVAL:
            time.sleep(INTERVAL - gap)

    def cache_path(self, kind: str, key: str, ext: str) -> str:
        digest = hashlib.md5(key.encode("utf-8")).hexdigest()
        return os.path.join(self.cache_dir, kind, digest + ext)

    def request(self, url, method="GET", data=None, headers=None, timeout=35, binary=False):
        self.wait()
        h = {
            "User-Agent": UA,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        if self.referer:
            h["Referer"] = self.referer
        if headers:
            h.update(headers)
        body = None
        if isinstance(data, (dict, list)):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            h.setdefault("Content-Type", "application/json;charset=UTF-8")
        elif isinstance(data, bytes):
            body = data
        elif isinstance(data, str):
            body = data.encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        raw = b""
        status = 0
        last_err = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=timeout, context=CTX) as resp:
                    raw = resp.read()
                    status = resp.status
                    self.last = time.time()
                    last_err = None
                    break
            except urllib.error.HTTPError as e:
                self.last = time.time()
                raw = e.read() if e.fp else b""
                status = e.code
                last_err = None
                if status in STOP_CODES or status < 500 or attempt == 2:
                    break
                time.sleep(INTERVAL)
            except Exception as e:
                self.last = time.time()
                last_err = e
                if attempt == 2:
                    break
                time.sleep(INTERVAL)
        if last_err is not None:
            raise StopCrawl("请求失败：%s %s" % (url, last_err))
        text = "" if binary else raw.decode("utf-8", "ignore")
        if status in STOP_CODES:
            raise StopCrawl("HTTP %s：%s" % (status, url))
        if not binary and CAPTCHA_RE.search(text) and ("验证码" in text[:2000] or "请完成安全验证" in text):
            # only stop when the page is a challenge, not a normal notice mentioning 验证码
            if "招标" not in text[:500] and "采购" not in text[:500] and len(text) < 8000:
                raise StopCrawl("遇到验证码：%s" % url)
        if not binary and LOGIN_RE.search(text) and "招标公告" not in text and "采购公告" not in text and len(text) < 6000:
            raise StopCrawl("遇到登录墙：%s" % url)
        return status, raw, text


def strip_html(value: str) -> str:
    if not value:
        return ""
    text = html_lib.unescape(value)
    text = re.sub(r"(?is)<!--.*?-->", " ", text)
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = TAG_RE.sub(" ", text)
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = WS_RE.sub(" ", text).strip()
    return text


def clip(text: str, n: int) -> str:
    text = (text or "").strip()
    if len(text) <= n:
        return text
    return text[:n]


def in_range(day: str) -> bool:
    return bool(day) and DATE_START <= day <= DATE_END


def keep_title(title: str) -> bool:
    title = title or ""
    if DROP_TITLE.search(title):
        return False
    return True


def has_work(text: str) -> bool:
    return bool(text) and len(text) >= 40 and bool(WORK_HINT.search(text))


def pick(text: str, patterns) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = m.group(1).strip(" ：:，,。;；")
            if val and val not in ("无", "/", "-", "详见"):
                return clip(val, 80)
    return ""


def extract_fields(text: str):
    buyer = pick(
        text,
        [
            r"招标人为\s*([^\s，,。；;]{2,40})",
            r"招标人[：:]\s*([^\s，,。；;]{2,40})",
            r"采购人信息.{0,30}?名\s*称[：:]\s*([^\s，,。；;]{2,40})",
            r"采购人[：:]\s*([^\s，,。；;]{2,40})",
            r"采购单位[为：:]\s*([^\s，,。；;]{2,40})",
            r"项目业主为\s*([^\s，,。；;]{2,40})",
        ],
    )
    place = pick(
        text,
        [
            r"建设地点[：:]\s*(.{2,40}?)(?:\s+[一二三四五六七八九十]、|\s+\d+[\.、．]|项目规模|工程规模|招标范围|采购需求|$)",
            r"(?:招标)?项目所在地区[：:]\s*([^\s，,。；;]{2,40})",
            r"项目所在地[：:]\s*([^\s，,。；;]{2,40})",
            r"实施地点[：:]\s*(.{2,40}?)(?:\s+[一二三四五六七八九十]、|\s+\d+[\.、．]|$)",
            r"交货地点[：:]\s*(.{2,40}?)(?:\s+[一二三四五六七八九十]、|\s+\d+[\.、．]|$)",
        ],
    )
    budget = pick(
        text,
        [
            r"预算金额[（(]?元?[）)]?[：:]\s*([0-9,.]+(?:万元|元)?)",
            r"预算金额[：:]\s*([^\s，,。；;]{1,30})",
            r"采购需求：.{0,80}?预算金额[（(]?元?[）)]?[：:]\s*([0-9,.]+(?:万元|元)?)",
            r"合同估算价[：:]\s*([^\s，,。；;]{1,30})",
            r"计划投资额为\s*([0-9,.]+万元)",
            r"项目总投资\s*([0-9,.]+万元)",
        ],
    )
    return buyer, place, budget


def make_item(*, site, source_label, region, business, info_type, title, url, detail, published_at, platform):
    full = strip_html(detail)
    if not has_work(full):
        return None
    detail = clip(full, 1800)
    buyer, place, budget = extract_fields(full)
    return {
        "site": site,
        "source_label": source_label,
        "region": region,
        "business": business,
        "info_type": info_type,
        "title": strip_html(title),
        "url": url,
        "detail_url": url,
        "summary": clip(detail, 280),
        "detail": detail,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": platform or site,
        "published_at": published_at,
    }


def write_outputs(out_json, report_json, source, items, official_url, stop_reason, extra=None):
    items = [x for x in items if x]
    items.sort(key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": source,
        "total": len(items),
        "items": items,
    }
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    week_count = sum(1 for x in items if (x.get("published_at") or "") >= WEEK_START)
    report = {
        "official_url": official_url,
        "can_collect": stop_reason in ("无", "") and len(items) > 0 or (stop_reason in ("无", "")),
        "total": len(items),
        "week_count": week_count,
        "sample_titles": [x["title"] for x in items[:5]],
        "stop_reason": stop_reason or "无",
    }
    if extra:
        report.update(extra)
    os.makedirs(os.path.dirname(report_json), exist_ok=True)
    with open(report_json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return report
