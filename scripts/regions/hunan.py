# -*- coding: utf-8 -*-
"""Collect public Hunan tender/procurement notices into data/extra_hunan.json."""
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
import socket
import ssl
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "hunan"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_hunan.json"
STATE = CACHE / "collect_state.json"
LOG = CACHE / "collect.log"

SITE = "湖南省公共资源交易服务平台"
BASE = "https://www.hnsggzy.com"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
INTERVAL = 1.2
PAGE_SIZE = 50
RANGE_START = SCAN_START
RANGE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
START_TS = RANGE_START + " 00:00:00"
END_TS = RANGE_END + " 23:59:59"
CTX = ssl.create_default_context()
socket.setdefaulttimeout(25)
LAST_TS = 0.0
STOPS: list[str] = []
SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": UA,
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": BASE + "/#/jygk",
    }
)

CONSTRUCTION_TYPES = [
    ("CONSTRUCTION", "住建工程", False),
    ("TRANSPORATATION", "交通工程", False),
    ("WATER_CONSERVANCY", "水利工程", False),
    ("INDUSTRY", "工业工程", False),
    ("AGENCY_CONSTRUCTION", "代建工程", False),
    ("AGRICULTURAL_PROJECT", "农业项目", False),
    ("ENVIRONMENTAL_PROJECT", "环保项目", False),
    ("NATURAL_RESOURCES", "自然资源", False),
    ("OTHER", "其他工程", False),
    ("", "PPP新机制项目", True),
]
CONSTRUCTION_MODES = [("OPEN", "公开招标"), ("INVITATION", "邀请招标")]
GOV_MODES = [
    ("公开招标", "open"),
    ("邀请招标", "invite"),
    ("竞争性谈判", "negotiate"),
    ("询价", "inquiry"),
    ("询比", "compare"),
    ("竞争性磋商", "consult"),
    ("框架协议采购", "framework"),
]
GOV_KINDS = [(None, "政府采购"), ("1", "社会采购")]

DROP_RE = re.compile(
    r"中标|成交|结果公示|结果公告|变更|更正|废标|流标|终止|答疑|澄清|"
    r"征求意见|采购意向|单一来源|招标计划|征集公告|合同公示|候选人|资格预审结果"
)
WORK_RE = re.compile(
    r"采购需求|招标范围|建设内容|工程内容|采购内容|服务内容|工作内容|项目概况|"
    r"建设规模|招标内容|项目基本情况|标段划分|工程概况|采购范围|招标需求|"
    r"服务需求|项目简介|简要技术|标的名称|货物需求|项目名称"
)
BLOCK_RE = re.compile(r"验证码|滑动验证|请完成安全验证|登录令牌不能为空|请登录|访问过于频繁|Too Many Requests", re.I)


class StopSource(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class SkipItem(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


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


def request_json(url: str, where: str, allow_skip: bool = False) -> dict:
    last_err = ""
    for attempt in range(5):
        throttle()
        try:
            resp = SESSION.get(url, timeout=(8, 20))
            raw = resp.content
            status = resp.status_code
        except requests.HTTPError as e:
            resp = e.response
            raw = resp.content if resp is not None else b""
            status = resp.status_code if resp is not None else 0
            text = raw.decode("utf-8", "ignore")
            if status in {401, 403, 405, 429}:
                raise StopSource(f"{where} HTTP {status} {text[:120]}")
            if status >= 500 and attempt < 4:
                time.sleep(INTERVAL * (attempt + 1))
                continue
            raise StopSource(f"{where} HTTP {status} {text[:120]}")
        except Exception as e:
            last_err = str(e)
            if attempt < 4:
                time.sleep(min(6.0, INTERVAL * (attempt + 1)))
                continue
            if allow_skip:
                raise SkipItem(f"{where} 请求失败: {last_err}")
            raise StopSource(f"{where} 请求失败: {last_err}")
        text = raw.decode("utf-8", "ignore")
        if status in {401, 403, 405, 429}:
            raise StopSource(f"{where} HTTP {status} {text[:120]}")
        if status >= 500 and attempt < 4:
            time.sleep(INTERVAL * (attempt + 1))
            continue
        if status != 200:
            raise StopSource(f"{where} HTTP {status} {text[:120]}")
        if BLOCK_RE.search(text[:2000]) and "noticeContent" not in text and "bidSectionId" not in text:
            raise StopSource(f"{where} 出现验证码/登录墙/限流")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise StopSource(f"{where} 非 JSON 响应")
        if isinstance(data, dict) and data.get("code") not in (None, 200, "200"):
            msg = str(data.get("msg") or data.get("message") or "")
            if any(x in msg for x in ("验证码", "登录", "签名", "频繁")):
                raise StopSource(f"{where} {msg}")
        return data
    raise StopSource(f"{where} 请求失败: {last_err}")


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
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def drop_title(title: str) -> bool:
    return bool(DROP_RE.search(title or ""))


def has_work(text: str) -> bool:
    if not text or len(text) < 80:
        return False
    if "招标计划中所列信息均为暂定" in text:
        return False
    return bool(WORK_RE.search(text))


def pick(text: str, patterns: list[str], maxlen: int = 80) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,。；;|")
            if val and val not in {"/", "-", "无", "详见招标文件", "详见公告附件"}:
                return val[:maxlen]
    return ""


def extract_fields(text: str) -> tuple[str, str, str]:
    buyer = pick(
        text,
        [
            r"采购人信息.{0,40}?名\s*称[:：]\s*([^\s，,。；;]{2,60})",
            r"招标人信息.{0,40}?名\s*称[:：]\s*([^\s，,。；;]{2,60})",
            r"采购人[:：]\s*([^\s，,。；;]{2,60})",
            r"招标人[:：]\s*([^\s，,。；;]{2,60})",
            r"招标人为\s*([^\s，,。；;]{2,60})",
            r"采购人为\s*([^\s，,。；;]{2,60})",
            r"项目业主为\s*([^\s，,。；;]{2,60})",
            r"采购单位[:：]\s*([^\s，,。；;]{2,60})",
        ],
    )
    place = pick(
        text,
        [
            r"建设地点[:：]\s*(.{2,60}?)(?:\s+\d+[\.、．]|项目规模|招标范围|采购需求|$)",
            r"工程地点[:：]\s*(.{2,60}?)(?:\s+\d+[\.、．]|$)",
            r"供货地点[:：]\s*(.{2,60}?)(?:\s+\d+[\.、．]|$)",
            r"交货地点[:：]\s*(.{2,60}?)(?:\s+\d+[\.、．]|$)",
            r"项目地点[:：]\s*(.{2,60}?)(?:\s+\d+[\.、．]|$)",
            r"实施地点[:：]\s*(.{2,60}?)(?:\s+\d+[\.、．]|$)",
        ],
    )
    budget = pick(
        text,
        [
            r"预算金额[:：]\s*([0-9,.]+(?:万元|元)?)",
            r"总预算金额[:：]\s*([0-9,.]+(?:万元|元)?)",
            r"采购预算[:：]?\s*[￥¥]?\s*([0-9,.]+(?:万元|元)?)",
            r"合同估算价[:：]\s*([^\s，,。；;]{1,30})",
            r"最高限价[:：]\s*([0-9,.]+(?:万元|元)?)",
            r"采购项目预算[:：]\s*([0-9,.]+(?:万元|元)?)",
            r"招标金额为\s*([0-9,.]+(?:万元|元)?)",
            r"监理招标金额为\s*([0-9,.]+(?:万元|元)?)",
        ],
        maxlen=40,
    )
    return buyer, place, budget


def summary_of(text: str) -> str:
    for pat in [
        r"采购需求[:：]\s*(.{20,360})",
        r"招标范围(?:及内容)?[:：]\s*(.{20,360})",
        r"建设内容[:：]\s*(.{20,360})",
        r"项目概况[:：]?\s*(.{20,360})",
        r"项目基本情况[:：]?\s*(.{20,360})",
        r"采购内容[:：]\s*(.{20,360})",
    ]:
        m = re.search(pat, text)
        if m:
            return clip(re.sub(r"\s+", " ", m.group(1)).strip(), 360)
    return clip(text, 360)


def detail_excerpt(text: str) -> str:
    if len(text) <= 1800:
        return text
    m = WORK_RE.search(text)
    if not m:
        return text[:1800]
    start = max(0, m.start() - 80)
    return text[start : start + 1800]


def list_cache_path(key: str, page: int) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", key).strip("_")
    return LIST_DIR / f"{safe}_{page:04d}.json"


def fetch_list_page(url: str, key: str, page: int) -> dict:
    path = list_cache_path(key, page)
    if path.exists() and path.stat().st_size > 20:
        return json.loads(path.read_text(encoding="utf-8"))
    data = request_json(url, f"列表 {key} p{page}")
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def construction_url(project_type: str, mode: str, page: int, ppp: bool) -> str:
    params = {
        "current": str(page),
        "size": str(PAGE_SIZE),
        "tenderMode": mode,
        "notice": "0",
        "tenderProjectType": project_type,
        "noticeSendTimeStart": START_TS,
        "noticeSendTimeEnd": END_TS,
        "descs": "noticeSendTime",
    }
    if ppp:
        params["isppp"] = "1"
        params["tenderProjectType"] = ""
    return BASE + "/tradeApi/constructionTender/listByFile?" + urllib.parse.urlencode(params)


def gov_url(mode: str, page: int, government_type: str | None) -> str:
    params = {
        "current": str(page),
        "size": str(PAGE_SIZE),
        "tenderMode": mode,
        "notice": "1",
        "descs": "noticeSendTime",
        "noticeSendTimeStart": START_TS,
        "noticeSendTimeEnd": END_TS,
    }
    if government_type:
        params["governmentType"] = government_type
    return BASE + "/tradeApi/governmentPurchase/projectInformation/selectAll?" + urllib.parse.urlencode(params)


def collect_lists() -> list[dict]:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    seen: set[str] = set()

    def add_records(records: list[dict], meta: dict) -> None:
        for rec in records or []:
            sid = rec.get("bidSectionId") or rec.get("projectId") or ""
            if not sid:
                continue
            key = meta["kind"] + ":" + sid
            if key in seen:
                continue
            title = (
                rec.get("noticeName")
                or rec.get("bidSectionName")
                or rec.get("tenderProjectName")
                or rec.get("purchaseProjectName")
                or rec.get("purchaseSectionName")
                or ""
            )
            title = re.sub(r"\s+", " ", str(title)).strip()
            published = norm_date(str(rec.get("noticeSendTime") or ""))
            rec = dict(rec)
            rec["_title"] = title
            rec["_published"] = published
            rec["_meta"] = meta
            rec["_sid"] = sid
            seen.add(key)
            items.append(rec)

    for project_type, label, ppp in CONSTRUCTION_TYPES:
        for mode, mode_label in CONSTRUCTION_MODES:
            key = f"gc_{project_type or 'PPP'}_{mode}"
            first = fetch_list_page(construction_url(project_type, mode, 1, ppp), key, 1)
            data = first.get("data") or {}
            total = int(data.get("total") or 0)
            pages = int(data.get("pages") or 0) or ((total + PAGE_SIZE - 1) // PAGE_SIZE if total else 0)
            log(f"list {key} {label} {mode_label} total={total} pages={pages}")
            add_records(
                data.get("records") or [],
                {
                    "kind": "gc",
                    "source_label": label,
                    "business": "工程建设",
                    "info_type": "招标公告",
                    "platform": SITE,
                },
            )
            for page in range(2, pages + 1):
                more = fetch_list_page(construction_url(project_type, mode, page, ppp), key, page)
                log(f"list {key} page {page}/{pages}")
                add_records(
                    (more.get("data") or {}).get("records") or [],
                    {
                        "kind": "gc",
                        "source_label": label,
                        "business": "工程建设",
                        "info_type": "招标公告",
                        "platform": SITE,
                    },
                )

    for government_type, kind_label in GOV_KINDS:
        for mode, mode_key in GOV_MODES:
            key = f"zfcg_{government_type or 'gov'}_{mode_key}"
            first = fetch_list_page(gov_url(mode, 1, government_type), key, 1)
            data = first.get("data") or {}
            total = int(data.get("total") or 0)
            pages = int(data.get("pages") or 0) or ((total + PAGE_SIZE - 1) // PAGE_SIZE if total else 0)
            log(f"list {key} {kind_label} {mode} total={total} pages={pages}")
            add_records(
                data.get("records") or [],
                {
                    "kind": "zfcg",
                    "source_label": kind_label,
                    "business": "政府采购",
                    "info_type": "采购公告",
                    "platform": SITE,
                },
            )
            for page in range(2, pages + 1):
                more = fetch_list_page(gov_url(mode, page, government_type), key, page)
                log(f"list {key} page {page}/{pages}")
                add_records(
                    (more.get("data") or {}).get("records") or [],
                    {
                        "kind": "zfcg",
                        "source_label": kind_label,
                        "business": "政府采购",
                        "info_type": "采购公告",
                        "platform": SITE,
                    },
                )

    (CACHE / "list_all.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    log(f"list collected unique={len(items)}")
    return items


def detail_url_for(rec: dict) -> str:
    sid = rec["_sid"]
    if rec["_meta"]["kind"] == "gc":
        return f"{BASE}/#/resources/transactionDetail/construction?bidSectionId={sid}&t=GC"
    return f"{BASE}/#/resources/projectDetail/governmentPurchase?bidSectionId={sid}&t=ZFCG"


def fetch_detail(rec: dict) -> dict | None:
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    kind = rec["_meta"]["kind"]
    sid = rec["_sid"]
    path = DETAIL_DIR / f"{kind}_{sid}.json"
    if path.exists() and path.stat().st_size > 20:
        return json.loads(path.read_text(encoding="utf-8"))
    if kind == "gc":
        url = BASE + "/tradeApi/constructionNotice/getBySectionId?sectionId=" + urllib.parse.quote(sid)
    else:
        url = (
            BASE
            + "/tradeApi/governmentPurchase/projectInformation/getAnnouncementBySectionId?sectionId="
            + urllib.parse.quote(sid)
        )
    data = request_json(url, f"详情 {kind} {sid}", allow_skip=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def notice_payload(rec: dict, data: dict) -> tuple[str, str, str]:
    payload = data.get("data") if isinstance(data, dict) else None
    title = rec.get("_title") or ""
    published = rec.get("_published") or ""
    content = ""
    if rec["_meta"]["kind"] == "gc":
        notices = (payload or {}).get("noticeList") if isinstance(payload, dict) else None
        if notices:
            n0 = notices[0] or {}
            title = n0.get("noticeName") or title
            published = published or norm_date(str(n0.get("noticeStartTime") or n0.get("noticeSendTime") or ""))
            content = n0.get("noticeContent") or ""
            bulletin = str(n0.get("bulletinName") or n0.get("bulletinType") or "")
            if bulletin and "招标公告" not in bulletin and bulletin not in {"ZHAOBIAO_NOTICE", "招标公告"}:
                if "资审" in bulletin or "资格预审" in bulletin:
                    return "", "", ""
    else:
        notices = (payload or {}).get("governmentProcureAnnouncementInformation") if isinstance(payload, dict) else None
        if notices:
            n0 = notices[0] or {}
            title = n0.get("noticeName") or title
            published = published or norm_date(str(n0.get("noticeSendTime") or ""))
            content = n0.get("noticeContent") or ""
            bulletin = str(n0.get("bulletinType") or "")
            if bulletin and bulletin not in {"招标公告", "采购公告", "竞争性磋商公告", "竞争性谈判公告", "询价公告", "询比公告"}:
                if any(x in bulletin for x in ("中标", "成交", "更正", "终止", "澄清", "合同")):
                    return "", "", ""
    return title, published, content


def parse_item(rec: dict, data: dict) -> dict | None:
    title, published, content = notice_payload(rec, data)
    title = re.sub(r"\s+", " ", title or rec.get("_title") or "").strip()
    if not title or drop_title(title):
        return None
    if not published or not (RANGE_START <= published <= RANGE_END):
        return None
    text = strip_html(content)
    if not has_work(text):
        return None
    buyer, place, budget = extract_fields(text)
    if not place:
        place = rec.get("name") or rec.get("regionName") or "湖南省"
    url = detail_url_for(rec)
    meta = rec["_meta"]
    info_type = meta["info_type"]
    if info_type not in {"招标公告", "采购公告"}:
        info_type = "采购公告" if meta["business"] == "政府采购" else "招标公告"
    return {
        "site": SITE,
        "source_label": meta["source_label"],
        "region": "湖南省",
        "business": meta["business"],
        "info_type": info_type,
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": summary_of(text),
        "detail": detail_excerpt(text),
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": rec.get("name") and (str(rec.get("name")) + "公共资源交易中心") or meta["platform"],
        "published_at": published,
    }


def write_output(items: list[dict], source_note: str) -> dict:
    items = sorted(items, key=lambda x: (x.get("published_at") or "", x.get("title") or ""), reverse=True)
    week = [x for x in items if (x.get("published_at") or "") >= WEEK_START]
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": source_note,
        "total": len(items),
        "week_count": len(week),
        "items": items,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def collect_details(records: list[dict]) -> list[dict]:
    kept: list[dict] = []
    skipped_type = 0
    skipped_detail = 0
    for i, rec in enumerate(records, 1):
        title = rec.get("_title") or ""
        published = rec.get("_published") or ""
        if drop_title(title):
            skipped_type += 1
            continue
        if published and not (RANGE_START <= published <= RANGE_END):
            continue
        if not published:
            # still fetch; date may be on detail
            pass
        try:
            data = fetch_detail(rec)
        except SkipItem as e:
            log("SKIP " + e.reason)
            skipped_detail += 1
            continue
        except StopSource:
            raise
        item = parse_item(rec, data or {})
        if item is None:
            skipped_detail += 1
        else:
            kept.append(item)
        if i % 10 == 0 or i == 1:
            log(
                f"details {i}/{len(records)} kept={len(kept)} skip_type={skipped_type} skip_detail={skipped_detail}"
            )
            save_state(
                {
                    "progress": i,
                    "total_list": len(records),
                    "kept": len(kept),
                    "stops": STOPS,
                }
            )
            if i % 40 == 0:
                write_output(kept, SITE)
    log(f"details done kept={len(kept)} skip_type={skipped_type} skip_detail={skipped_detail}")
    return kept


def rebuild_from_cache(records: list[dict]) -> list[dict]:
    kept: list[dict] = []
    for rec in records:
        kind = rec["_meta"]["kind"]
        path = DETAIL_DIR / f"{kind}_{rec['_sid']}.json"
        if not path.exists():
            continue
        item = parse_item(rec, json.loads(path.read_text(encoding="utf-8")))
        if item:
            kept.append(item)
    return kept


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    source_note = SITE
    records: list[dict] = []
    kept: list[dict] = []
    try:
        records = collect_lists()
        kept = collect_details(records)
        payload = write_output(kept, source_note)
        log(f"wrote {OUT} total={payload['total']} week={payload['week_count']}")
        print(
            json.dumps(
                {
                    "path": str(OUT),
                    "total": payload["total"],
                    "week_count": payload["week_count"],
                    "stops": STOPS,
                },
                ensure_ascii=False,
            )
        )
    except StopSource as e:
        reason = e.reason
        STOPS.append(reason)
        log("STOP " + reason)
        if not records and (CACHE / "list_all.json").exists():
            records = json.loads((CACHE / "list_all.json").read_text(encoding="utf-8"))
        kept = rebuild_from_cache(records)
        payload = write_output(kept, source_note + "（部分来源中止）")
        save_state({"stop": reason, "kept": payload["total"], "stops": STOPS})
        print(json.dumps({"path": str(OUT), "total": payload["total"], "week_count": payload["week_count"], "stop": reason}, ensure_ascii=False))
        raise SystemExit(reason)


if __name__ == "__main__":
    main()
