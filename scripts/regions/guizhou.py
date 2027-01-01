# -*- coding: utf-8 -*-
"""Collect public Guizhou demand notices from ggzy.guizhou.gov.cn."""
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
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "guizhou"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_guizhou.json"
REPORT = CACHE / "report.json"
PROGRESS = CACHE / "progress.json"
LOG = CACHE / "crawl.log"

SITE_HOME = "https://ggzy.guizhou.gov.cn/"
LIST_URL = "https://ggzy.guizhou.gov.cn/tradeInfo/es/list"
SITE_NAME = "贵州省公共资源交易云"
DATE_FROM = SCAN_START
DATE_TO = SCAN_END
WEEK_FROM = SCAN_WEEK_START
PAGE_SIZE = 50
GAP = 1.3

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

CHANNELS = (
    {
        "key": "gcjs",
        "channelId": "5904475",
        "announcement": "交易公告",
        "source_label": "工程建设",
        "business": "工程建设",
        "info_type": "招标公告",
        "referer": "https://ggzy.guizhou.gov.cn/xxfw/gcjs/?gs=%E4%BA%A4%E6%98%93%E5%85%AC%E5%91%8A",
    },
    {
        "key": "zfcg",
        "channelId": "5904543",
        "announcement": "采购公告",
        "source_label": "政府采购",
        "business": "政府采购",
        "info_type": "采购公告",
        "referer": "https://ggzy.guizhou.gov.cn/xxfw/zfcg/?gs=%E9%87%87%E8%B4%AD%E5%85%AC%E5%91%8A",
    },
    {
        "key": "qttzjy",
        "channelId": "5904479",
        "announcement": "采购/出让公告",
        "source_label": "其他交易",
        "business": "其他交易",
        "info_type": "采购公告",
        "referer": "https://ggzy.guizhou.gov.cn/xxfw/qttzjy/?gs=%E9%87%87%E8%B4%AD/%E5%87%BA%E8%AE%A9%E5%85%AC%E5%91%8A",
    },
)

DROP_WORDS = (
    "中标",
    "成交",
    "结果公示",
    "结果公告",
    "中标公示",
    "成交公示",
    "交易结果",
    "变更公告",
    "更正公告",
    "废标",
    "流标",
    "终止公告",
    "答疑",
    "澄清",
    "合同公示",
    "交易证明",
)
KEEP_DEMAND = ("招标", "采购", "磋商", "谈判", "询价", "询比", "比选", "竞价", "竞争性", "资审", "资格预审")
WORK_HINTS = (
    "招标范围",
    "采购需求",
    "建设规模",
    "项目概况",
    "简要规格",
    "服务内容",
    "工作内容",
    "建设内容",
    "采购内容",
    "工程概况",
    "项目内容",
    "招标内容",
    "采购项目",
    "标段",
    "货物名称",
    "服务要求",
    "工程量",
)

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA})
LAST_AT = 0.0
STOP_REASON = ""


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def wait_gap() -> None:
    global LAST_AT
    now = time.time()
    delta = now - LAST_AT
    if LAST_AT and delta < GAP:
        time.sleep(GAP - delta)
    LAST_AT = time.time()


def blocked_text(text: str) -> str | None:
    sample = text[:4000]
    checks = (
        ("验证码", "验证码"),
        ("captcha", "验证码"),
        ("请登录", "登录墙"),
        ("登录后查看", "登录墙"),
        ("签名", "签名接口"),
        ("signature", "签名接口"),
    )
    low = sample.lower()
    for needle, reason in checks:
        if needle.lower() in low or needle in sample:
            # detail pages may mention 登录网上交易大厅 for file download; only treat as wall
            # when the page is otherwise unreadable.
            if reason == "登录墙" and "tradeInfo/detailHtml" not in sample and len(sample) > 800:
                continue
            if reason == "登录墙":
                return reason
            if reason != "登录墙":
                return reason
    return None


def request(method: str, url: str, **kwargs) -> requests.Response:
    global STOP_REASON
    last_exc = None
    resp = None
    for attempt in range(4):
        wait_gap()
        try:
            resp = SESSION.request(method, url, timeout=40, **kwargs)
            last_exc = None
            break
        except requests.RequestException as exc:
            last_exc = exc
            log(f"RETRY {attempt + 1}/4 {url} {exc}")
            time.sleep(2.5)
    if last_exc is not None or resp is None:
        STOP_REASON = f"请求失败：{last_exc}"
        raise SystemExit(STOP_REASON)
    if resp.status_code in (403, 405, 429):
        STOP_REASON = f"HTTP {resp.status_code}：{url}"
        raise SystemExit(STOP_REASON)
    text = resp.content.decode("utf-8", errors="replace")
    reason = blocked_text(text)
    if reason and resp.status_code != 200:
        STOP_REASON = f"{reason}：{url}"
        raise SystemExit(STOP_REASON)
    if reason in ("验证码", "签名接口") and ("list" in url or "detailHtml" in url):
        # homepage captcha scripts are unrelated; list/detail bodies should not require them
        if "verify" in text.lower() or "请输入验证码" in text or "访问验证" in text:
            STOP_REASON = f"{reason}：{url}"
            raise SystemExit(STOP_REASON)
    if resp.status_code != 200:
        STOP_REASON = f"HTTP {resp.status_code}：{url}"
        raise SystemExit(STOP_REASON)
    return resp


def ts_to_date(value) -> str:
    try:
        return datetime.fromtimestamp(int(value) / 1000).strftime("%Y-%m-%d")
    except Exception:
        return ""


def should_drop_title(title: str, channel_key: str) -> bool:
    t = title or ""
    if any(w in t for w in DROP_WORDS):
        return True
    if channel_key == "qttzjy":
        if any(w in t for w in ("股权", "挂牌", "招租", "拍卖")):
            return True
        if "转让" in t and not any(w in t for w in KEEP_DEMAND):
            return True
        if "处置" in t and not any(w in t for w in KEEP_DEMAND):
            return True
        if not any(w in t for w in KEEP_DEMAND):
            return True
    return False


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    zoom = soup.select_one("#Zoom") or soup.select_one(".view_con") or soup.body
    text = zoom.get_text("\n", strip=True) if zoom else soup.get_text("\n", strip=True)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def first_match(text: str, patterns: list[str]) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,。;；")
            if val and val not in ("/", "无", "-", "详见招标文件", "详见采购文件"):
                return val[:120]
    return ""


def extract_fields(text: str) -> dict:
    buyer = first_match(
        text,
        [
            r"招标人[为：:]\s*([^\n，,。；;]{2,60})",
            r"采购人信息[\s\S]{0,40}?名\s*称[：:]\s*([^\n]{2,60})",
            r"采购人[：:]\s*([^\n，,。；;]{2,60})",
            r"名\s*称[：:]\s*([^\n]{2,60})",
            r"项目业主为\s*([^\n，,。；;]{2,60})",
        ],
    )
    place = first_match(
        text,
        [
            r"建设地点[：:]\s*([^\n。]{2,80})",
            r"项目地点[：:]\s*([^\n。]{2,80})",
            r"项目所在地区[：:]\s*([^\n。]{2,80})",
            r"交货地点[：:]\s*([^\n。]{2,80})",
            r"服务地点[：:]\s*([^\n。]{2,80})",
        ],
    )
    budget = first_match(
        text,
        [
            r"预算金额[（(]?元?[)）]?[：:]\s*([0-9,，.]+ ?元?)",
            r"合同估算价[：:]\s*([^\n。]{2,40})",
            r"最高限价[（(]?元?[)）]?[：:]\s*([0-9,，.]+ ?元?)",
            r"项目总投资[（(]?元?[)）]?[：:]\s*([^\n。]{2,40})",
        ],
    )
    summary = ""
    for hint in ("采购需求", "招标范围", "建设内容", "简要规格描述或项目基本概况介绍、用途", "项目概况与建设规模", "服务内容", "工作内容"):
        idx = text.find(hint)
        if idx >= 0:
            summary = re.sub(r"\s+", " ", text[idx : idx + 280]).strip()
            break
    if not summary:
        summary = re.sub(r"\s+", " ", text[:240]).strip()
    return {"buyer": buyer, "place": place, "budget": budget, "summary": summary[:300]}


def has_work_content(text: str) -> bool:
    if len(text) < 80:
        return False
    return any(h in text for h in WORK_HINTS) or any(k in text for k in ("施工", "采购", "服务", "监理", "设计", "货物"))


def collect_lists() -> list[dict]:
    items = []
    seen = set()
    for ch in CHANNELS:
        page = 1
        total = None
        while True:
            cache_path = LIST_DIR / f"{ch['key']}_{page:03d}.json"
            if cache_path.exists():
                data = json.loads(cache_path.read_text(encoding="utf-8"))
                log(f"LIST cache {ch['key']} p{page}")
            else:
                body = {
                    "channelId": ch["channelId"],
                    "pageNum": page,
                    "pageSize": PAGE_SIZE,
                    "announcement": ch["announcement"],
                    "startTime": f"{DATE_FROM} 00:00:00",
                    "endTime": f"{DATE_TO} 23:59:59",
                }
                resp = request(
                    "POST",
                    LIST_URL,
                    data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                    headers={
                        "Accept": "application/json, text/javascript, */*; q=0.01",
                        "Content-Type": "application/json;charset=UTF-8",
                        "Origin": "https://ggzy.guizhou.gov.cn",
                        "Referer": ch["referer"],
                        "X-Requested-With": "XMLHttpRequest",
                    },
                )
                try:
                    data = resp.json()
                except Exception:
                    raise SystemExit(f"列表非 JSON：{ch['key']} p{page}")
                cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                log(f"LIST {ch['key']} p{page} total={data.get('total')} n={len(data.get('list') or [])}")
            total = int(data.get("total") or 0)
            rows = data.get("list") or []
            if not rows:
                break
            stop_old = False
            for row in rows:
                meta = str(row.get("metaDataId") or row.get("id") or "")
                if not meta or meta in seen:
                    continue
                published = ts_to_date(row.get("docRelTime"))
                if published and published < DATE_FROM:
                    stop_old = True
                    continue
                if published and published > DATE_TO:
                    continue
                title = (row.get("docTitle") or "").strip()
                if should_drop_title(title, ch["key"]):
                    continue
                url = row.get("apiUrl") or f"https://ggzy.guizhou.gov.cn/tradeInfo/detailHtml?metaId={meta}"
                seen.add(meta)
                items.append(
                    {
                        "meta": meta,
                        "title": title,
                        "url": url,
                        "published_at": published,
                        "platform": row.get("docSourceName") or SITE_NAME,
                        "source_label": ch["source_label"],
                        "business": ch["business"],
                        "info_type": "招标公告" if ("招标" in title or ch["key"] == "gcjs") else ch["info_type"],
                        "channel": ch["key"],
                    }
                )
            if stop_old or page * PAGE_SIZE >= total:
                break
            page += 1
        log(f"CHANNEL {ch['key']} kept_so_far={len(items)} listed_total={total}")
    (CACHE / "candidates.json").write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return items


def fetch_detail(item: dict) -> dict | None:
    path = DETAIL_DIR / f"{item['meta']}.html"
    if path.exists():
        html = path.read_text(encoding="utf-8", errors="replace")
    else:
        resp = request(
            "GET",
            item["url"],
            headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Referer": SITE_HOME},
        )
        html = resp.content.decode("utf-8", errors="replace")
        path.write_text(html, encoding="utf-8")
    if "请登录" in html[:1500] and "Zoom" not in html:
        raise SystemExit(f"登录墙：{item['url']}")
    soup = BeautifulSoup(html, "lxml")
    pub = ""
    meta_pub = soup.find("meta", attrs={"name": "PubDate"})
    if meta_pub and meta_pub.get("content"):
        pub = meta_pub.get("content")[:10]
    fbrq = soup.select_one(".fbrq")
    if not pub and fbrq:
        pub = re.sub(r"\s+", "", fbrq.get_text())[:10]
    published = pub or item.get("published_at") or ""
    if published < DATE_FROM or published > DATE_TO:
        return None
    title = item["title"]
    h3 = soup.select_one("#title")
    if h3 and h3.get_text(strip=True):
        title = h3.get_text(strip=True)
    if should_drop_title(title, item["channel"]):
        return None
    text = html_to_text(html)
    if not has_work_content(text):
        return None
    fields = extract_fields(text)
    detail = text[:1800]
    info_type = item["info_type"]
    if item["channel"] == "zfcg" or any(k in title for k in ("采购", "磋商", "谈判", "询价", "询比")):
        if "招标公告" not in title:
            info_type = "采购公告"
    if item["channel"] == "gcjs":
        info_type = "招标公告"
    return {
        "site": SITE_NAME,
        "source_label": item["source_label"],
        "region": "贵州省",
        "business": item["business"],
        "info_type": info_type,
        "title": title,
        "url": item["url"],
        "detail_url": item["url"],
        "summary": fields["summary"],
        "detail": detail,
        "buyer": fields["buyer"],
        "place": fields["place"],
        "budget": fields["budget"],
        "platform": item["platform"],
        "published_at": published,
    }


def save_output(records: list[dict], stop_reason: str) -> None:
    records = sorted(records, key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": SITE_NAME,
        "official_url": SITE_HOME,
        "date_from": DATE_FROM,
        "date_to": DATE_TO,
        "total": len(records),
        "week_total": sum(1 for x in records if WEEK_FROM <= (x.get("published_at") or "") <= DATE_TO),
        "stop_reason": stop_reason,
        "items": records,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    REPORT.write_text(
        json.dumps(
            {
                "official_url": SITE_HOME,
                "can_collect": stop_reason.startswith("完成") or stop_reason == "",
                "total": payload["total"],
                "week_total": payload["week_total"],
                "samples": [x["title"] for x in records[:3]],
                "stop_reason": stop_reason,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main() -> None:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", encoding="utf-8")
    records: list[dict] = []
    stop_reason = "完成：公开列表与详情均可读取"
    try:
        # confirm official homepage
        home = request("GET", SITE_HOME, headers={"Accept": "text/html"})
        home_text = home.content.decode("utf-8", errors="replace")
        if "贵州省公共资源交易云" not in home_text:
            raise SystemExit("官方首页标题不符")
        candidates = collect_lists()
        log(f"CANDIDATES {len(candidates)}")
        done = 0
        for item in candidates:
            rec = fetch_detail(item)
            done += 1
            if rec:
                records.append(rec)
            if done % 20 == 0:
                PROGRESS.write_text(
                    json.dumps({"done": done, "kept": len(records), "total": len(candidates)}, ensure_ascii=False),
                    encoding="utf-8",
                )
                log(f"DETAIL {done}/{len(candidates)} kept={len(records)}")
        save_output(records, stop_reason)
        log(f"DONE total={len(records)}")
    except SystemExit as exc:
        stop_reason = str(exc) or STOP_REASON or "已停止"
        save_output(records, stop_reason)
        log(f"STOP {stop_reason} kept={len(records)}")
        raise


if __name__ == "__main__":
    main()
