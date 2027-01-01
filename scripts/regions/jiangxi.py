# -*- coding: utf-8 -*-
"""Collect Jiangxi public demand notices from jxsggzy.cn. Cache-only helper."""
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
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "jiangxi"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_jiangxi.json"
STATE = CACHE / "collect_state.json"
LOG = CACHE / "collect.log"

SITE = "江西省公共资源交易平台"
BASE = "https://www.jxsggzy.cn"
LIST_URL = BASE + "/XZinterface/rest/esinteligentsearch/getFullTextDataNew"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
INTERVAL = 1.15
PAGE_SIZE = 50
START = SCAN_START + " 00:00:00"
END = SCAN_END + " 23:59:59"
WEEK_START = SCAN_WEEK_START
RANGE_START = SCAN_START
RANGE_END = SCAN_END

# Official list categories used by the public 交易公告 pages.
CATEGORIES = [
    ("002001001", "房建及市政工程", "招标公告", "建设工程"),
    ("002002002", "交通工程", "招标公告", "建设工程"),
    ("002003001", "水利工程", "招标公告", "建设工程"),
    ("002004001", "重点工程", "招标公告", "建设工程"),
    ("002005001", "外资工程", "招标公告", "建设工程"),
    ("002006001", "政府采购", "采购公告", "政府采购"),
    ("002010001", "医药采购", "采购公告", "政府采购"),
    ("002013001", "其他工程", "招标公告", "建设工程"),
    ("002015001", "疫苗采购", "采购公告", "政府采购"),
    ("002016001", "农田工程", "招标公告", "建设工程"),
    ("002018001", "林业工程", "招标公告", "建设工程"),
    ("002019001", "自然资源工程", "招标公告", "建设工程"),
    ("002020001", "铁路工程", "招标公告", "建设工程"),
    ("002021001", "小额工程", "招标公告", "建设工程"),
    ("002022002", "生态环境保护工程项目", "招标公告", "建设工程"),
    ("002023002", "广播电视工程项目", "招标公告", "建设工程"),
    ("002024002", "人防工程项目", "招标公告", "建设工程"),
    ("002025002", "能源工程项目", "招标公告", "建设工程"),
    ("002026002", "工业工程项目", "招标公告", "建设工程"),
]

DROP_RE = re.compile(
    r"中标|成交|结果公示|结果公告|变更|更正|废标|流标|终止|答疑|澄清|合同公示|候选人|单一来源|招标计划|招标文件$|征集公告|意见征集|需求方案征集|合理化建议|（征集）|\(征集\)|征集意见"
)
KEEP_HINT_RE = re.compile(
    r"招标|采购|磋商|谈判|询价|资格预审|竞争性|公开招标|邀请招标"
)
WORK_RE = re.compile(
    r"采购需求|招标范围|建设内容|工程内容|采购内容|服务内容|工作内容|项目概况|"
    r"建设规模|招标内容|采购条目|项目名称|标段划分|工程概况|采购范围|招标需求|"
    r"服务需求|采购项目简介|项目简介"
)
BLOCK_RE = re.compile(r"验证码|请登录|登录后|签名无效|无权访问|访问过于频繁|Too Many Requests", re.I)
CTX = ssl.create_default_context()
LAST_TS = 0.0
STOP_REASON = ""


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def throttle() -> None:
    global LAST_TS
    now = time.time()
    wait = INTERVAL - (now - LAST_TS)
    if wait > 0:
        time.sleep(wait)
    LAST_TS = time.time()


def save_state(data: dict) -> None:
    STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def request(url: str, data: bytes | None = None, referer: str | None = None) -> tuple[int, bytes, str]:
    throttle()
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/json,application/xhtml+xml,*/*",
        "Referer": referer or (BASE + "/jyxx/trade.html"),
    }
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        headers["X-Requested-With"] = "XMLHttpRequest"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=40) as resp:
            body = resp.read()
            return resp.status, body, ""
    except urllib.error.HTTPError as e:
        body = e.read() if e.fp else b""
        return e.code, body, str(e)
    except Exception as e:
        return 0, b"", str(e)


def stop_if_blocked(status: int, body: bytes, where: str) -> None:
    global STOP_REASON
    text = body.decode("utf-8", "ignore")[:2000]
    if status in {403, 405, 429}:
        STOP_REASON = f"{where} 返回 HTTP {status}，按约束停止"
        raise SystemExit(STOP_REASON)
    if status in {401}:
        STOP_REASON = f"{where} 返回 HTTP 401 登录墙，按约束停止"
        raise SystemExit(STOP_REASON)
    if "验证码" in text and ("请输入" in text or "captcha" in text.lower() or status != 200):
        STOP_REASON = f"{where} 出现验证码，按约束停止"
        raise SystemExit(STOP_REASON)
    if status == 200 and BLOCK_RE.search(text) and ("请登录" in text or "登录后" in text) and "项目概况" not in text and "招标" not in text:
        STOP_REASON = f"{where} 出现登录墙，按约束停止"
        raise SystemExit(STOP_REASON)
    if status == 0:
        STOP_REASON = f"{where} 请求失败: {text or 'network error'}"
        raise SystemExit(STOP_REASON)
    if status != 200:
        STOP_REASON = f"{where} 返回 HTTP {status}，按约束停止"
        raise SystemExit(STOP_REASON)


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    raw = soup.get_text("\n", strip=True)
    raw = raw.replace("\xa0", " ")
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n{2,}", "\n", raw)
    return raw.strip()


def clean_title(title: str) -> str:
    title = re.sub(r"<[^>]+>", "", title or "")
    title = title.replace("&nbsp;", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", title).strip()


def drop_title(title: str) -> bool:
    t = clean_title(title)
    if DROP_RE.search(t):
        return True
    return False


def list_payload(category: str, pn: int, rn: int) -> bytes:
    payload = {
        "token": "",
        "pn": pn,
        "rn": rn,
        "sdt": "",
        "edt": "",
        "wd": "",
        "inc_wd": "",
        "exc_wd": "",
        "fields": "",
        "cnum": "",
        "sort": '{"webdate":"0","id":"0"}',
        "ssort": "",
        "cl": 500,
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
                "startTime": START,
                "endTime": END,
            }
        ],
        "highlights": "",
        "statistics": None,
        "unionCondition": [],
        "accuracy": "",
        "noParticiple": "1",
        "searchRange": None,
        "noWd": True,
    }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def parse_list_body(body: bytes) -> dict:
    data = json.loads(body.decode("utf-8"))
    result = data.get("result", data)
    if isinstance(result, str):
        result = json.loads(result) if result else {}
    return result


def fetch_lists() -> list[dict]:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    seen = set()
    for cat, label, info_type, business in CATEGORIES:
        first_path = LIST_DIR / f"{cat}_0000.json"
        if first_path.exists():
            result = json.loads(first_path.read_text(encoding="utf-8"))
        else:
            status, body, err = request(
                LIST_URL,
                data=list_payload(cat, 0, PAGE_SIZE),
                referer=f"{BASE}/jyxx/{cat[:6]}/{cat}/trade.html",
            )
            stop_if_blocked(status, body, f"列表 {cat} p0")
            result = parse_list_body(body)
            first_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        total = int(result.get("totalcount") or 0)
        log(f"list {cat} {label} total={total}")
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE) if total else 0
        page_results = [result] if total else []
        for page in range(1, pages):
            path = LIST_DIR / f"{cat}_{page:04d}.json"
            if path.exists():
                page_results.append(json.loads(path.read_text(encoding="utf-8")))
                continue
            status, body, err = request(
                LIST_URL,
                data=list_payload(cat, page * PAGE_SIZE, PAGE_SIZE),
                referer=f"{BASE}/jyxx/{cat[:6]}/{cat}/trade.html",
            )
            stop_if_blocked(status, body, f"列表 {cat} p{page}")
            page_result = parse_list_body(body)
            path.write_text(json.dumps(page_result, ensure_ascii=False), encoding="utf-8")
            page_results.append(page_result)
        for page_result in page_results:
            for rec in page_result.get("records") or []:
                infoid = rec.get("infoid") or rec.get("id")
                if not infoid or infoid in seen:
                    continue
                seen.add(infoid)
                title = clean_title(rec.get("title") or rec.get("titlenew") or "")
                rec["_title"] = title
                rec["_label"] = label
                rec["_info_type"] = info_type
                rec["_business"] = business
                rec["_cat"] = cat
                items.append(rec)
    (CACHE / "list_all.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    log(f"list collected unique={len(items)}")
    return items


def extract_detail_html(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one("div.text")
    if node:
        return str(node)
    node = soup.select_one("div.content")
    if node:
        return str(node)
    return html


def pick(text: str, patterns: list[str], maxlen: int = 80) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,。；;|")
            if val and val not in {"/", "-", "无", "详见招标文件", "详见公告附件", "（单位章）", "(单位章)", "单位章"}:
                if "单位章" in val:
                    continue
                return val[:maxlen]
    return ""


def has_work(text: str) -> bool:
    if len(text) < 80:
        return False
    if "招标计划公告" in text[:400] or "招标计划中所列信息均为暂定" in text:
        return False
    if not WORK_RE.search(text):
        return False
    # Attachment-only notices with no project description are not enough.
    compact = re.sub(r"\s+", "", text)
    if "详见公告附件" in compact and not re.search(r"采购项目名称|项目名称|采购条目名称|招标范围|建设内容|工程内容", text):
        return False
    if re.search(r"项目内容[:：]\s*详见|项目采购内容[:：]\s*详见|需求清单\s*详见附件", text) and not re.search(
        r"招标范围|建设内容|工程概况|服务需求|采购范围|建设规模", text
    ):
        return False
    if re.search(r"采购需求征集|征集意见|不产生项目中标供应商|仅作为招标人后期正式招标的价格参考", text):
        return False
    return True


def parse_item(rec: dict, html: str) -> dict | None:
    title = rec["_title"]
    if drop_title(title):
        return None
    if re.search(r"登录|验证码", html[:1500]) and "项目概况" not in html and "招标条件" not in html and "采购" not in html:
        return None
    detail_html = extract_detail_html(html)
    text = html_to_text(detail_html)
    if "招标计划公告" in text[:400] or "招标计划中所列信息均为暂定" in text:
        return None
    if not has_work(text):
        if len(text) >= 80:
            return None
        text = html_to_text(html)
        if "招标计划公告" in text:
            return None
        if not has_work(text):
            return None
    published = (rec.get("webdate") or rec.get("infodate") or "")[:10]
    if not (RANGE_START <= published <= RANGE_END):
        return None
    url = rec.get("linkurl") or ""
    if url.startswith("/"):
        url = BASE + url
    buyer = pick(
        text,
        [
            r"采购人信息[\s\S]{0,40}?名\s*称[:：]\s*([^\n]{2,80})",
            r"招标人信息[\s\S]{0,40}?名\s*称[:：]\s*([^\n]{2,80})",
            r"采购人[:：]\s*([^\n]{2,80})",
            r"招标人[:：]\s*([^\n]{2,80})",
            r"采购单位[:：]\s*([^\n]{2,80})",
            r"项目业主[:：为]\s*([^\n]{2,80})",
            r"招标人\s+([^\n]{2,80})",
            r"采购人\s+([^\n]{2,80})",
            r"项目招标人为\s*([^\n]{2,80})",
            r"招标人为\s*([^\n]{2,80})",
            r"采购人为\s*([^\n]{2,80})",
            r"采购人\s*为\s*([^\n]{2,80})",
            r"招标人\s*为\s*([^\n]{2,80})",
            r"项目建设单位[:：]\s*([^\n]{2,80})",
            r"建设单位[:：]\s*([^\n]{2,80})",
            r"(?:^|\n)\s*(?:\d+[\.、．]\s*)?名\s*称[:：]\s*([^\n]{2,80})",
        ],
    )
    if buyer:
        buyer = re.split(r"[，,。；;]", buyer)[0].strip()
    place = pick(
        text,
        [
            r"建设地点[:：]\s*([^\n]{2,80})",
            r"工程地点[:：]\s*([^\n]{2,80})",
            r"项目地点[:：]\s*([^\n]{2,80})",
            r"工程地点\s+([^\n]{2,80})",
            r"建设地点\s+([^\n]{2,80})",
            r"采购人信息[\s\S]{0,80}?地址[:：]\s*([^\n]{2,80})",
            r"地\s*址[:：]\s*([^\n]{2,80})",
        ],
    ) or (rec.get("xiaquname") or "")
    budget = pick(
        text,
        [
            r"预算金额[:：]\s*([^\n]{1,40})",
            r"合同估算价[:：]\s*([^\n]{1,40})",
            r"招标金额[:：]\s*([^\n]{1,40})",
            r"最高限价[:：]\s*([^\n]{1,40})",
            r"工程总投资[:：]\s*([^\n]{1,40})",
            r"项目总投资[:：]\s*([^\n]{1,40})",
            r"项目总投资\s+([^\n]{1,40})",
            r"本工程投资\s+([^\n]{1,40})",
        ],
        maxlen=40,
    )
    summary_src = pick(
        text,
        [
            r"采购需求[:：]\s*([\s\S]{20,400})",
            r"招标范围(?:及内容)?[:：]\s*([\s\S]{20,400})",
            r"建设内容[:：]\s*([\s\S]{20,400})",
            r"工程内容[:：]\s*([\s\S]{20,400})",
            r"项目概况[:：]?\s*([\s\S]{20,400})",
        ],
        maxlen=360,
    ) or text[:360]
    summary = re.sub(r"\s+", " ", summary_src).strip()[:360]
    detail = re.sub(r"\s+", " ", text).strip()[:1800]
    info_type = rec["_info_type"]
    if info_type not in {"招标公告", "采购公告"}:
        info_type = "采购公告" if rec["_business"] == "政府采购" else "招标公告"
    return {
        "site": SITE,
        "source_label": rec["_label"],
        "region": "江西省",
        "business": rec["_business"],
        "info_type": info_type,
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": summary,
        "detail": detail,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": rec.get("laiyuan") or SITE,
        "published_at": published,
    }


def fetch_details(records: list[dict]) -> list[dict]:
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    kept: list[dict] = []
    skipped_type = 0
    skipped_detail = 0
    for i, rec in enumerate(records, 1):
        title = rec.get("_title") or clean_title(rec.get("title") or "")
        rec["_title"] = title
        if drop_title(title):
            skipped_type += 1
            continue
        published = (rec.get("webdate") or "")[:10]
        if published and not (RANGE_START <= published <= RANGE_END):
            continue
        url = rec.get("linkurl") or ""
        if url.startswith("/"):
            full = BASE + url
        else:
            full = url
        infoid = rec.get("infoid") or "unknown"
        path = DETAIL_DIR / f"{infoid}.html"
        if path.exists() and path.stat().st_size > 200:
            html = path.read_text(encoding="utf-8", errors="ignore")
        else:
            status, body, err = request(full, referer=BASE + "/jyxx/trade.html")
            if status in {404, 410}:
                skipped_detail += 1
                log(f"skip missing detail {infoid} HTTP {status}")
                continue
            stop_if_blocked(status, body, f"详情 {infoid}")
            html = body.decode("utf-8", "ignore")
            path.write_text(html, encoding="utf-8")
        item = parse_item(rec, html)
        if item is None:
            skipped_detail += 1
        else:
            kept.append(item)
        if i % 50 == 0:
            log(f"details {i}/{len(records)} kept={len(kept)} skip_type={skipped_type} skip_detail={skipped_detail}")
    log(f"details done kept={len(kept)} skip_type={skipped_type} skip_detail={skipped_detail}")
    return kept


def write_output(items: list[dict], stop_reason: str) -> dict:
    items = sorted(items, key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    week = [x for x in items if (x.get("published_at") or "") >= WEEK_START]
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": SITE,
        "official_url": BASE + "/",
        "date_from": RANGE_START,
        "date_to": RANGE_END,
        "total": len(items),
        "week_total": len(week),
        "stop_reason": stop_reason,
        "items": items,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    stop_reason = "完成：江西省公共资源交易平台公开列表与详情均可读，未遇到 403/405/429/验证码/登录墙/签名接口"
    try:
        records = fetch_lists()
        items = fetch_details(records)
        payload = write_output(items, stop_reason)
        log(f"wrote {OUT} total={payload['total']} week={payload['week_total']}")
        samples = [x["title"] for x in payload["items"][:3]]
        print(json.dumps({"total": payload["total"], "week_total": payload["week_total"], "samples": samples, "stop_reason": stop_reason}, ensure_ascii=False))
    except SystemExit as e:
        reason = str(e) or STOP_REASON or "stopped"
        log("STOP " + reason)
        existing = []
        if (CACHE / "list_all.json").exists() and DETAIL_DIR.exists():
            records = json.loads((CACHE / "list_all.json").read_text(encoding="utf-8"))
            for rec in records:
                infoid = rec.get("infoid") or ""
                path = DETAIL_DIR / f"{infoid}.html"
                if not path.exists():
                    continue
                rec["_title"] = rec.get("_title") or clean_title(rec.get("title") or "")
                rec["_label"] = rec.get("_label") or ""
                rec["_info_type"] = rec.get("_info_type") or "招标公告"
                rec["_business"] = rec.get("_business") or ""
                item = parse_item(rec, path.read_text(encoding="utf-8", errors="ignore"))
                if item:
                    existing.append(item)
        write_output(existing, reason)
        raise


if __name__ == "__main__":
    main()
