# -*- coding: utf-8 -*-
"""Collect public Heilongjiang demand notices. Cache only under cache/heilongjiang/."""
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
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "heilongjiang"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_heilongjiang.json"

DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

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
    "单一来源",
)
KEEP_ZFCG_TYPES = (
    "招标",
    "采购",
    "磋商",
    "谈判",
    "询价",
    "公开招标",
    "邀请招标",
    "竞争性磋商",
    "竞争性谈判",
)
WORK_HINTS = (
    "招标范围",
    "采购需求",
    "项目概况",
    "建设内容",
    "工程规模",
    "服务内容",
    "采购内容",
    "招标内容",
    "项目内容",
    "工作内容",
    "标段",
    "施工",
    "货物",
    "服务",
)

GGZY_HOST = "ggzyjyw.hlj.gov.cn"
ZFCG_HOST = "hljcg.hlj.gov.cn"
ZFCG_SITE = "94c965cc-c55d-4f92-8469-d5875c68bd04"
ZFCG_CHANNEL = "c5bff13f-21ca-4dac-b158-cb40accd3035"

LIST_DIR.mkdir(parents=True, exist_ok=True)
DETAIL_DIR.mkdir(parents=True, exist_ok=True)

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
last_hit = {GGZY_HOST: 0.0, ZFCG_HOST: 0.0}
stop_reasons: list[str] = []
blocked = {GGZY_HOST: False, ZFCG_HOST: False}


class StopCollect(Exception):
    pass


def wait_host(host: str) -> None:
    gap = 1.15
    now = time.time()
    delta = now - last_hit[host]
    if delta < gap:
        time.sleep(gap - delta)


def mark(host: str) -> None:
    last_hit[host] = time.time()


def check_block(host: str, status: int, text: str, url: str) -> None:
    snippet = (text or "")[:400]
    if status in (403, 405, 429):
        blocked[host] = True
        reason = f"{host} HTTP {status} @ {url}"
        stop_reasons.append(reason)
        raise StopCollect(reason)
    lowered = snippet.lower()
    captcha_hit = any(
        x in snippet
        for x in ("验证码错误", "请输入验证码", "请完成上方验证码", "验证码已失效")
    ) or ("captcha" in lowered and "notice" not in lowered)
    login_hit = any(x in snippet for x in ("请登录", "用户登录", "登录后查看")) and "招标" not in snippet
    if captcha_hit:
        blocked[host] = True
        reason = f"{host} 验证码 @ {url}"
        stop_reasons.append(reason)
        raise StopCollect(reason)
    if login_hit:
        blocked[host] = True
        reason = f"{host} 登录墙 @ {url}"
        stop_reasons.append(reason)
        raise StopCollect(reason)


def get(host: str, url: str, **kwargs) -> requests.Response:
    if blocked[host]:
        raise StopCollect(f"{host} already blocked")
    wait_host(host)
    try:
        resp = session.get(url, timeout=35, **kwargs)
    finally:
        mark(host)
    check_block(host, resp.status_code, resp.text, url)
    return resp


def post_json(host: str, url: str, payload: dict, headers: dict) -> requests.Response:
    if blocked[host]:
        raise StopCollect(f"{host} already blocked")
    wait_host(host)
    try:
        resp = session.post(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            timeout=35,
        )
    finally:
        mark(host)
    check_block(host, resp.status_code, resp.text, url)
    return resp


def strip_html(html: str) -> str:
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clip(text: str, n: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n]


def has_drop(title: str) -> bool:
    t = title or ""
    return any(w in t for w in DROP_WORDS)


def looks_like_work(text: str) -> bool:
    if not text or len(text) < 80:
        return False
    return any(h in text for h in WORK_HINTS)


def pick(patterns: list[str], text: str) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:;；,，。")
            if val and val not in ("/", "-", "无", "详见招标文件", "详见采购文件"):
                return clip(val, 120)
    return ""


def extract_fields(text: str) -> tuple[str, str, str, str]:
    buyer = pick(
        [
            r"招标人[（(]?项目业主[)）]?为([^，。；;\n]{2,80})",
            r"招标人[:：]\s*([^，。；;\n]{2,80})",
            r"采购人信息.{0,12}名\s*称[:：]\s*([^，。；;\n]{2,80})",
            r"采购人[:：]\s*([^，。；;\n]{2,80})",
            r"采购单位[:：]\s*([^，。；;\n]{2,80})",
            r"名\s*称[:：]\s*([^，。；;\n]{2,80})",
        ],
        text,
    )
    place = pick(
        [
            r"建设地点[:：]\s*([^。；;\n]{2,80})",
            r"项目地点[:：]\s*([^。；;\n]{2,80})",
            r"服务地点[:：]\s*([^。；;\n]{2,80})",
            r"实施地点[:：]\s*([^。；;\n]{2,80})",
            r"工程地点[:：]\s*([^。；;\n]{2,80})",
            r"地\s*址[:：]\s*([^，。；;\n]{4,80})",
        ],
        text,
    )
    budget = pick(
        [
            r"预算金额[:：]\s*([0-9,，.．]+\s*万?元)",
            r"采购预算[:：]\s*([0-9,，.．]+\s*万?元)",
            r"最高投标限价[^0-9]{0,20}([0-9,，.．]+\s*万?元)",
            r"合同估算价[:：]\s*([0-9,，.．]+\s*万?元)",
            r"合同估算价（万元）[:：]\s*([0-9,，.．]+)",
        ],
        text,
    )
    summary = ""
    for key in ("招标范围", "采购需求", "建设内容", "工程规模", "服务内容", "项目概况", "采购内容"):
        i = text.find(key)
        if i >= 0:
            summary = clip(text[i : i + 280], 280)
            break
    if not summary:
        summary = clip(text, 280)
    return buyer, place, budget, summary


def in_window(day: str) -> bool:
    return bool(day) and DATE_START <= day <= DATE_END


def ggzy_payload(category: str, page_index: int, page_size: int = 15) -> dict:
    return {
        "token": "",
        "pn": page_index * page_size,
        "rn": page_size,
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "",
        "cnum": "012",
        "sort": '{"webdate":"0","id":"0"}',
        "ssort": "",
        "cl": 200,
        "terminal": "",
        "condition": [
            {
                "fieldName": "categorynum",
                "equal": category,
                "notEqual": None,
                "equalList": None,
                "notEqualList": None,
                "isLike": True,
                "likeType": 2,
            }
        ],
        "time": [
            {
                "fieldName": "webdate",
                "startTime": f"{DATE_START} 00:00:00",
                "endTime": f"{DATE_END} 23:59:59",
            }
        ],
        "highlights": "",
        "statistics": None,
        "unionCondition": None,
        "accuracy": "",
        "noParticiple": "1",
        "searchRange": None,
        "noWd": True,
    }


def collect_ggzy_lists() -> list[dict]:
    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Content-Type": "application/json;charset=UTF-8",
        "Origin": "https://ggzyjyw.hlj.gov.cn",
        "Referer": "https://ggzyjyw.hlj.gov.cn/jyfwdt/003002/003002001/003002001001/about2.html",
        "X-Requested-With": "XMLHttpRequest",
    }
    cats = [
        ("003002001001", "工程建设", "招标公告", "gcjs"),
        ("003002002001", "政府采购", "采购公告", "zfcg"),
    ]
    rows = []
    url = "https://ggzyjyw.hlj.gov.cn/inteligentsearch/rest/esinteligentsearch/getFullTextDataNew"
    for cat, business, info_type, tag in cats:
        page = 0
        total = None
        while True:
            resp = post_json(GGZY_HOST, url, ggzy_payload(cat, page), headers)
            data = resp.json()
            cache_path = LIST_DIR / f"ggzy_{tag}_p{page:03d}.json"
            cache_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            result = data.get("result") or {}
            if total is None:
                total = int(result.get("totalcount") or 0)
                print(f"GGZY {tag} total={total}")
            recs = result.get("records") or []
            if not recs:
                break
            for rec in recs:
                title = (rec.get("title") or "").strip()
                day = (rec.get("webdate") or rec.get("infodate") or "")[:10]
                link = rec.get("linkurl") or ""
                if not title or not link or not in_window(day) or has_drop(title):
                    continue
                rows.append(
                    {
                        "title": title,
                        "day": day,
                        "url": urljoin("https://ggzyjyw.hlj.gov.cn/", link),
                        "business": business,
                        "info_type": info_type,
                        "source_label": business,
                        "site": "黑龙江公共资源交易网",
                        "platform": "黑龙江省公共资源交易平台",
                        "xiaqucode": rec.get("xiaqucode") or "",
                    }
                )
            page += 1
            if page * 15 >= total or page > 80:
                break
    # de-dup
    seen = set()
    uniq = []
    for row in rows:
        if row["url"] in seen:
            continue
        seen.add(row["url"])
        uniq.append(row)
    print("GGZY list kept", len(uniq))
    return uniq


def parse_ggzy_detail(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one(".ewb-art-bd") or soup.select_one(".ewb-art") or soup.body
    return strip_html(str(node) if node else html)


def collect_ggzy_details(rows: list[dict]) -> list[dict]:
    items = []
    for i, row in enumerate(rows, 1):
        uid = row["url"].rstrip("/").split("/")[-1].replace(".html", "")
        cache_path = DETAIL_DIR / f"ggzy_{uid}.html"
        if cache_path.exists() and cache_path.stat().st_size > 500:
            html = cache_path.read_text(encoding="utf-8", errors="ignore")
        else:
            resp = get(
                GGZY_HOST,
                row["url"],
                headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"},
            )
            html = resp.text
            cache_path.write_text(html, encoding="utf-8")
        if "验证码" in html and "招标" not in html[:2000]:
            raise StopCollect("ggzy detail captcha")
        detail = parse_ggzy_detail(html)
        if not looks_like_work(detail):
            print(" skip no work", row["title"])
            continue
        buyer, place, budget, summary = extract_fields(detail)
        items.append(
            {
                "site": row["site"],
                "source_label": row["source_label"],
                "region": "黑龙江省",
                "business": row["business"],
                "info_type": row["info_type"],
                "title": row["title"],
                "url": row["url"],
                "detail_url": row["url"],
                "summary": summary,
                "detail": clip(detail, 1800),
                "buyer": buyer,
                "place": place,
                "budget": budget,
                "platform": row["platform"],
                "published_at": row["day"],
            }
        )
        if i % 20 == 0:
            print(f" GGZY details {i}/{len(rows)} kept {len(items)}")
    return items


def zfcg_keep(row: dict) -> bool:
    title = row.get("title") or ""
    type_name = (row.get("noticeTypeName") or "") + (row.get("purchaseMannerName") or "")
    manner = str(row.get("purchaseManner") or "")
    blob = title + type_name
    if has_drop(title) or "单一来源" in blob:
        return False
    if any(k in blob for k in KEEP_ZFCG_TYPES):
        return True
    # purchaseManner 1 often 公开招标; keep unknown 采购公告 titles that are demand notices
    if "公告" in title and not has_drop(title):
        return True
    return manner in {"1", "2", "3", "4", "5", "6"}


def collect_zfcg_first_public_page() -> list[dict]:
    """Homepage public list API. Search/pagination requires captcha; do not bypass."""
    url = "https://hljcg.hlj.gov.cn/gpcms/rest/web/v2/info/selectInfoMoreChannel"
    params = {
        "siteId": ZFCG_SITE,
        "channel": ZFCG_CHANNEL,
        "currPage": 1,
        "pageSize": 40,
        "noticeType": "00101",
    }
    resp = get(
        ZFCG_HOST,
        url,
        params=params,
        headers={
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://hljcg.hlj.gov.cn/",
        },
    )
    data = resp.json()
    (LIST_DIR / "zfcg_public_first_page.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if str(data.get("code")) == "4009" or "验证码" in str(data.get("msg") or ""):
        raise StopCollect("hljcg.hlj.gov.cn 验证码: " + str(data.get("msg")))
    rows = (data.get("data") or {}).get("rows") or []
    kept = []
    for row in rows:
        day = (row.get("noticeTime") or "")[:10]
        title = (row.get("title") or "").strip()
        if not title or not in_window(day) or not zfcg_keep(row):
            continue
        kept.append(row)
    print("ZFCG first public page kept", len(kept), "of", len(rows))
    stop_reasons.append(
        "黑龙江省政府采购网采购公告检索/翻页需验证码（selectInfoForIndex 返回验证码错误；栏目页提示请完成验证码），未填写验证码、未继续翻页；仅收录首页公开列表可直接读取的采购公告"
    )
    return kept


def collect_zfcg_details(rows: list[dict]) -> list[dict]:
    items = []
    for row in rows:
        nid = row.get("id")
        if not nid:
            continue
        cache_path = DETAIL_DIR / f"zfcg_{nid}.json"
        if cache_path.exists() and cache_path.stat().st_size > 200:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
        else:
            resp = get(
                ZFCG_HOST,
                "https://hljcg.hlj.gov.cn/gpcms/rest/web/v2/info/getInfoById",
                params={"id": nid},
                headers={
                    "User-Agent": UA,
                    "Accept": "application/json, text/plain, */*",
                    "Referer": f"https://hljcg.hlj.gov.cn/maincms-web/noticeHlj?type=notice&id={nid}",
                },
            )
            data = resp.json()
            cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        if str(data.get("code")) == "4009" or "验证码" in str(data.get("msg") or ""):
            raise StopCollect("hljcg detail captcha")
        info = data.get("data") or {}
        html = info.get("content") or info.get("noticeContent") or ""
        detail = strip_html(html) if html else (info.get("description") or "")
        title = (info.get("title") or row.get("title") or "").strip()
        day = (info.get("noticeTime") or row.get("noticeTime") or "")[:10]
        if not title or not in_window(day) or has_drop(title):
            continue
        if not looks_like_work(detail):
            print(" skip zfcg no work", title)
            continue
        buyer, place, budget, summary = extract_fields(detail)
        if not buyer:
            buyer = (info.get("purchaser") or row.get("purchaser") or "")[:120]
        if not budget and (info.get("budget") or row.get("budget")):
            budget = str(info.get("budget") or row.get("budget"))
        detail_url = f"https://hljcg.hlj.gov.cn/maincms-web/noticeHlj?type=notice&id={nid}"
        items.append(
            {
                "site": "黑龙江省政府采购网",
                "source_label": "政府采购",
                "region": "黑龙江省",
                "business": "政府采购",
                "info_type": "采购公告",
                "title": title,
                "url": detail_url,
                "detail_url": detail_url,
                "summary": summary,
                "detail": clip(detail, 1800),
                "buyer": buyer,
                "place": place or (info.get("regionName") or row.get("regionName") or ""),
                "budget": budget,
                "platform": "黑龙江省政府采购网",
                "published_at": day,
            }
        )
    print("ZFCG details kept", len(items))
    return items


def main() -> None:
    items: list[dict] = []
    ggzy_ok = False
    zfcg_ok = False
    try:
        ggzy_rows = collect_ggzy_lists()
        items.extend(collect_ggzy_details(ggzy_rows))
        ggzy_ok = True
    except StopCollect as e:
        print("GGZY STOP", e)
        stop_reasons.append(str(e))

    try:
        zfcg_rows = collect_zfcg_first_public_page()
        items.extend(collect_zfcg_details(zfcg_rows))
        zfcg_ok = True
    except StopCollect as e:
        print("ZFCG STOP", e)
        stop_reasons.append(str(e))

    # de-dup by title+date+site
    seen = set()
    uniq = []
    for it in items:
        key = (it["site"], it["title"], it["published_at"], it["url"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)
    uniq.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)

    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "黑龙江公共资源交易网 / 黑龙江省政府采购网",
        "official_urls": [
            "https://ggzyjyw.hlj.gov.cn/",
            "https://hljcg.hlj.gov.cn/",
        ],
        "date_start": DATE_START,
        "date_end": DATE_END,
        "ggzy_collectable": ggzy_ok,
        "zfcg_collectable": zfcg_ok,
        "stop_reasons": stop_reasons,
        "total": len(uniq),
        "week_total": sum(1 for x in uniq if x["published_at"] >= WEEK_START),
        "items": uniq,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WROTE", OUT, "total", payload["total"], "week", payload["week_total"])
    for it in uniq[:3]:
        print("SAMPLE", it["published_at"], it["title"])
    print("STOPS", stop_reasons)


if __name__ == "__main__":
    main()
