# -*- coding: utf-8 -*-
"""Collect public Hubei demand notices from hbggzyfwpt.cn. Cache only."""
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
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "cache" / "hubei"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_hubei.json"
HOST = "https://www.hbggzyfwpt.cn"
GAP = 1.2
DATE_START = SCAN_START
DATE_END = SCAN_END
WEEK_START = SCAN_WEEK_START
PAGE_SIZE = 10

HEADERS_HTML = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/json,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
HEADERS_AJAX = {
    **HEADERS_HTML,
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "X-Requested-With": "XMLHttpRequest",
    "Origin": HOST,
    "Referer": HOST + "/jyxx/jsgcXmxx",
}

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
    "单一来源",
)
DROP_EXTRA = ("终止", "变更公告", "变更通知", "更正", "结果")
CONTENT_MARKS = (
    "采购需求",
    "招标内容",
    "招标范围",
    "项目概况",
    "建设规模",
    "采购内容",
    "项目名称",
    "建设地点",
    "标段划分",
    "预算金额",
    "合同估算价",
)

_last = 0.0
STOP_REASON = ""


class StopScan(Exception):
    pass


def wait_gap() -> None:
    global _last
    now = time.time()
    delta = now - _last
    if _last and delta < GAP:
        time.sleep(GAP - delta)
    _last = time.time()


def looks_blocked(status: int, body: str) -> str:
    if status in (403, 405, 429):
        return f"HTTP {status}"
    low = body.lower()
    if "验证码" in body or "captcha" in low:
        return "验证码"
    if "请登录" in body or "登录后" in body:
        return "登录墙"
    if "sign" in low and "signature" in low and "bulletin" not in low:
        return "签名接口"
    return ""


def request(url: str, data: dict | None = None, ajax: bool = False) -> tuple[int, bytes]:
    wait_gap()
    headers = HEADERS_AJAX if ajax or data is not None else HEADERS_HTML
    body = None
    method = "GET"
    if data is not None:
        body = urllib.parse.urlencode(data).encode("utf-8")
        method = "POST"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            raw = resp.read()
            status = resp.status
            text = raw.decode("utf-8", "replace")
            reason = looks_blocked(status, text[:4000])
            if reason:
                raise StopScan(f"{reason} {url}")
            return status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read() if hasattr(exc, "read") else b""
        text = raw.decode("utf-8", "replace")
        reason = looks_blocked(exc.code, text[:4000]) or f"HTTP {exc.code}"
        if exc.code in (403, 405, 429) or reason in ("验证码", "登录墙", "签名接口"):
            raise StopScan(f"{reason} {url}")
        raise StopScan(f"HTTP {exc.code} {url}")


def html_to_text(html: str) -> str:
    text = html or ""
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</p>", "\n", text)
    text = re.sub(r"(?i)</tr>", "\n", text)
    text = re.sub(r"(?i)</div>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def keep_title(title: str) -> bool:
    blob = title or ""
    if any(word in blob for word in DROP_WORDS):
        return False
    if any(word in blob for word in DROP_EXTRA):
        return False
    return True


def ymd_from_any(value: str) -> str:
    raw = (value or "").strip()
    if re.match(r"\d{4}-\d{2}-\d{2}", raw):
        return raw[:10]
    digits = re.sub(r"\D", "", raw)
    if len(digits) >= 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return ""


def in_range(day: str) -> bool:
    return bool(day) and DATE_START <= day <= DATE_END


def first_match(text: str, patterns: tuple[str, ...], limit: int = 80) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:，,。.;；")
            if val and val not in ("/", "无", "详见", "-"):
                return val[:limit]
    return ""


def extract_buyer(text: str) -> str:
    return first_match(
        text,
        (
            r"招标人（盖章）[:：]\s*(.{2,60}?)(?=\s*招标人法定代表人|\s*招标代理|\s*招标人联系|$)",
            r"招标人为\s*([^，,。；;]{2,60})",
            r"招标人[:：]\s*([^，,。；;\n]{2,60})",
            r"采购人信息.{0,40}?名\s*称[:：]\s*(.{2,60}?)(?=\s*地\s*址|\s*联系|$)",
            r"采购人[:：]\s*([^，,。；;\n]{2,60})",
            r"采购单位[:：]\s*([^，,。；;\n]{2,60})",
            r"征集人[:：]\s*([^，,。；;\n]{2,60})",
            r"项目业主为\s*([^，,。；;]{2,60})",
        ),
        80,
    )


def extract_place(text: str) -> str:
    return first_match(
        text,
        (
            r"建设地点[:：]\s*([^。；;]{2,80})",
            r"工程地点[:：]\s*(.{2,80}?)(?=\s*招标类别|\s*招标内容|\s*招标方式|$)",
            r"项目\s*地点[:：]\s*([^。；;]{2,80})",
            r"项目监管地[:：]\s*([^|｜]{2,40})",
            r"项目地址[:：]\s*([^。；;]{2,80})",
            r"服务地点[:：]\s*([^。；;]{2,80})",
        ),
        80,
    )


def extract_budget(text: str) -> str:
    val = first_match(
        text,
        (
            r"预算金额[:：]\s*([0-9.,]+\s*[\(（]?万元[\)）]?)",
            r"预算金额[:：]\s*([0-9.,]+\s*万元)",
            r"合同估算价[:：]\s*([0-9.,]+\s*万元)",
            r"估算价[:：]\s*([0-9.,]+\s*元)",
            r"最高限价[:：]\s*([0-9.,]+\s*[\(（]?万元[\)）]?)",
            r"最高投标限价[:：]\s*([0-9.,]+\s*万元)",
            r"采购预算[:：]\s*([0-9.,]+\s*万元)",
            r"本次招标工程投资额[\(（]万元[\)）][:：]\s*([0-9.,]+)",
            r"投资总额[\(（]万元[\)）][:：]\s*([0-9.,]+)",
            r"限价\s*([0-9.,]+\s*万元)",
        ),
        40,
    )
    if val and re.fullmatch(r"[0-9.,]+", val):
        return val + " 万元"
    return val


def has_work(text: str) -> bool:
    if len(text) < 80:
        return False
    return any(mark in text for mark in CONTENT_MARKS)


def summary_of(text: str) -> str:
    for mark in ("采购需求", "招标范围", "招标内容", "项目概况", "建设规模"):
        idx = text.find(mark)
        if idx >= 0:
            return text[idx : idx + 220]
    return text[:220]


def fetch_lists(kind: str) -> list[dict]:
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    page = 1
    pages = 1
    while page <= pages:
        cache_path = LIST_DIR / f"{kind}_{page:03d}.json"
        if cache_path.exists():
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            print(f"cache {kind} p{page}")
        else:
            if kind == "jsgc":
                url = HOST + "/jyxxAjax/jsgcZbggNew"
                data = {
                    "currentPage": str(page),
                    "pageSize": str(PAGE_SIZE),
                    "currentArea": "",
                    "industriesTypeCode": "0",
                    "bulletinName": "",
                    "area": "000",
                    "publishTimeType": "4",
                    "publishTimeStart": DATE_START,
                    "publishTimeEnd": DATE_END,
                }
            else:
                url = HOST + "/jyxx/zfcg/cgggNew"
                data = {
                    "currentPage": str(page),
                    "pageSize": str(PAGE_SIZE),
                    "currentArea": "001",
                    "area": "000",
                    "publishTimeType": "4",
                    "publishTimeStart": DATE_START,
                    "publishTimeEnd": DATE_END,
                    "bulletinTitle": "",
                    "purchaserMode": "99",
                    "purchaserModeType": "0",
                }
            status, raw = request(url, data=data, ajax=True)
            cache_path.write_bytes(raw)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError as exc:
                raise StopScan(f"列表非JSON {kind} p{page}: {exc}") from exc
            print(f"fetch {kind} p{page}/{payload.get('pages')} status={status}")
        pages = int(payload.get("pages") or 1)
        rows = payload.get("data") or []
        if not rows:
            break
        items.extend(rows)
        # stop paging if the last item is already older than the window
        if kind == "jsgc":
            last_day = ymd_from_any(str(rows[-1].get("bulletinIssueTime") or ""))
        else:
            last_day = ymd_from_any(str(rows[-1].get("bulletinStartTime") or ""))
        if last_day and last_day < DATE_START:
            break
        page += 1
    return items


def fetch_detail_if_needed(kind: str, row: dict, html: str) -> str:
    if html and len(html_to_text(html)) >= 80:
        return html
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    if kind == "jsgc":
        guid = row.get("tenderBulletinGuid") or ""
        cache_path = DETAIL_DIR / f"jsgc_{guid}.json"
        if cache_path.exists():
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
        else:
            _, raw = request(HOST + "/jyxxAjax/jsgcZbggDetail", data={"guid": guid}, ajax=True)
            cache_path.write_bytes(raw)
            payload = json.loads(raw.decode("utf-8"))
        tender = payload.get("tender") or {}
        return tender.get("bulletinContent") or html
    code = row.get("purchaseProjectCode") or ""
    cache_path = DETAIL_DIR / f"zfcg_{row.get('guid')}.json"
    if cache_path.exists():
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    else:
        _, raw = request(
            HOST + "/jyxxAjax/zfcg/zfcgCgggLiDetail",
            data={"purchaseProjectCode": code},
            ajax=True,
        )
        cache_path.write_bytes(raw)
        payload = json.loads(raw.decode("utf-8"))
    rows = payload.get("list") or []
    if isinstance(rows, str):
        rows = json.loads(rows)
    guid = row.get("guid")
    for item in rows:
        if item.get("guid") == guid and item.get("bulletinContent"):
            return item.get("bulletinContent") or html
    if rows and rows[0].get("bulletinContent"):
        return rows[0].get("bulletinContent") or html
    return html


def platform_name(row: dict) -> str:
    plat = row.get("platform") or {}
    if isinstance(plat, dict):
        return (plat.get("platformName") or "").strip() or "湖北省公共资源交易电子服务系统"
    return "湖北省公共资源交易电子服务系统"


def build_item(kind: str, row: dict) -> dict | None:
    if kind == "jsgc":
        title = (row.get("bulletinName") or "").strip()
        if row.get("secondAreaName"):
            title = f"{row.get('secondAreaName')}{title}"
        guid = row.get("tenderBulletinGuid") or ""
        day = ymd_from_any(str(row.get("bulletinIssueTime") or ""))
        detail_url = f"{HOST}/jyxx/jsgcZbggDetail?guid={guid}&isOther=false"
        source_label = "工程建设"
        business = "工程建设"
        info_type = "招标公告"
        html = row.get("bulletinContent") or ""
    else:
        title = (row.get("bulletinTitle") or "").strip()
        if row.get("secondAreaName"):
            title = f"{row.get('secondAreaName')}{title}"
        guid = row.get("guid") or ""
        day = ymd_from_any(str(row.get("bulletinStartTime") or ""))
        detail_url = f"{HOST}/jyxx/zfcg/cgggDetail?guid={guid}&isOther=false"
        source_label = "政府采购"
        business = "政府采购"
        info_type = "采购公告"
        html = row.get("bulletinContent") or ""
        mode = str(row.get("purchaserMode") or "")
        if mode == "4":
            return None
    if not guid or not title or not in_range(day) or not keep_title(title):
        return None
    html = fetch_detail_if_needed(kind, row, html)
    text = html_to_text(html)
    if not has_work(text):
        return None
    detail = text[:1800]
    return {
        "site": "湖北省公共资源交易电子服务系统",
        "source_label": source_label,
        "region": "湖北省",
        "business": business,
        "info_type": info_type,
        "title": title,
        "url": detail_url,
        "detail_url": detail_url,
        "summary": summary_of(text),
        "detail": detail,
        "buyer": extract_buyer(text),
        "place": extract_place(text),
        "budget": extract_budget(text),
        "platform": platform_name(row),
        "published_at": day,
    }


def main() -> None:
    global STOP_REASON
    CACHE.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    seen: set[str] = set()
    try:
        jsgc_rows = fetch_lists("jsgc")
        zfcg_rows = fetch_lists("zfcg")
        print("raw jsgc", len(jsgc_rows), "zfcg", len(zfcg_rows))
        for kind, rows in (("jsgc", jsgc_rows), ("zfcg", zfcg_rows)):
            for row in rows:
                item = build_item(kind, row)
                if not item:
                    continue
                key = item["detail_url"]
                if key in seen:
                    continue
                seen.add(key)
                items.append(item)
    except StopScan as exc:
        STOP_REASON = str(exc)
        print("STOP", STOP_REASON)

    items.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "湖北省公共资源交易电子服务系统",
        "total": len(items),
        "items": items,
        "stop_reason": STOP_REASON,
        "week_total": sum(1 for x in items if x["published_at"] >= WEEK_START),
        "official_urls": {
            "site": "https://www.hbggzyfwpt.cn/",
            "jsgc_list": "https://www.hbggzyfwpt.cn/jyxx/jsgcXmxx",
            "zfcg_list": "https://www.hbggzyfwpt.cn/jyxx/zfcg/cggg",
            "ccgp_hubei": "http://www.ccgp-hubei.gov.cn/",
        },
    }
    # keep output schema strict
    out = {
        "scanned_at": payload["scanned_at"],
        "source": payload["source"],
        "total": payload["total"],
        "items": payload["items"],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    meta = CACHE / "scan_meta.json"
    meta.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", OUT, "total", len(items), "week", payload["week_total"], "stop", STOP_REASON or "none")


if __name__ == "__main__":
    main()
