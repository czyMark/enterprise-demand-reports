# -*- coding: utf-8 -*-
"""Collect Liaoning public demand notices from ggzy.ln.gov.cn only.

Uses the public TRS WAS list the official jyxx page itself calls, with no
signature and no login. Stops on 403/405/429, captcha, login walls, or signed APIs.
"""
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

from bs4 import BeautifulSoup

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "liaoning"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
OUT = ROOT / "data" / "extra_liaoning.json"
LOG = CACHE / "crawl.log"

START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START
DELAY = 1.2
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

CHANNELS = [
    {
        "docchannel": "149565",
        "source_label": "政府采购",
        "business": "政府采购",
        "info_type": "采购公告",
        "kind": "zfcg",
    },
    {
        "docchannel": "149559",
        "source_label": "工程建设",
        "business": "工程建设",
        "info_type": "招标公告",
        "kind": "gcjs",
    },
    {
        "docchannel": "154004",
        "source_label": "工程建设",
        "business": "工程建设",
        "info_type": "招标公告",
        "kind": "gcjs",
    },
    {
        "docchannel": "164686",
        "source_label": "工程建设",
        "business": "工程建设",
        "info_type": "招标公告",
        "kind": "gcjs_other",
    },
]

DROP_TITLE = re.compile(
    r"(中标|成交|结果公告|结果公示|变更|更正|废标|流标|终止|答疑|澄清|"
    r"候选人|合同|履约|失败|异常|暂停|取消公告|补遗|验收|通知书)"
)
KEEP_TITLE = re.compile(
    r"(招标公告|采购公告|竞争性磋商|竞争性谈判|询价公告|磋商公告|谈判公告|"
    r"询价|资格预审|公开招标|邀请招标|比选公告|采购项目)"
)
WORK_HINT = re.compile(
    r"(招标范围|采购需求|项目概况|建设内容|服务内容|采购内容|工程概况|"
    r"项目名称|招标内容|建设规模|采购方式|工作内容|项目基本情况|"
    r"简要规格|用途|供货|施工|监理|设计)"
)
CAPTCHA_HINT = re.compile(r"(验证码|请登录|用户登录|访问过于频繁|forbidden)", re.I)

_last_req = 0.0
STOP_REASON = ""


class StopCollect(Exception):
    pass


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def wait_slot() -> None:
    global _last_req
    now = time.time()
    gap = DELAY - (now - _last_req)
    if gap > 0:
        time.sleep(gap)
    _last_req = time.time()


def fetch(url: str, dest: Path | None = None, referer: str = "https://ggzy.ln.gov.cn/jyxx/") -> str:
    if dest is not None and dest.exists() and dest.stat().st_size > 40:
        return dest.read_text(encoding="utf-8", errors="replace")
    wait_slot()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "*/*",
            "Referer": referer,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            code = getattr(resp, "status", 200)
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            text = raw.decode(charset, errors="replace")
    except urllib.error.HTTPError as e:
        code = e.code
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        if code in (403, 405, 429):
            raise StopCollect(f"HTTP {code} {url}")
        raise StopCollect(f"HTTP {code} {url} {body[:200]}")
    except urllib.error.URLError as e:
        raise StopCollect(f"网络错误 {url} {e}")

    if code in (403, 405, 429):
        raise StopCollect(f"HTTP {code} {url}")
    if CAPTCHA_HINT.search(text[:3000]) and ("验证码" in text[:3000] or "请登录" in text[:1500]):
        # detail pages may mention 登录 in boilerplate; only stop if it looks like a wall
        if "验证码" in text[:2000] or re.search(r"<title>[^<]*(登录|验证码)", text[:2000]):
            raise StopCollect(f"验证码或登录墙 {url}")
    if dest is not None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    return text


def list_url(docchannel: str, page: int) -> str:
    expr = "DOCRELTIME = between['2026.12.19', '2027.01.01']"
    q = {
        "page": str(page),
        "perpage": "10",
        "docchannel": docchannel,
        "channelid": "211892",
        "timescope": "custom",
        "orderby": "-DOCRELTIME",
        "timescopecolumn": "docreltime",
        "was_custom_expr": expr,
    }
    return "https://ggzy.ln.gov.cn/was5/web/search?" + urllib.parse.urlencode(q)


def parse_list(text: str) -> tuple[list[dict], int]:
    data = json.loads(text)
    if isinstance(data, dict) and data.get("message") == "请求错误":
        raise StopCollect("列表接口返回请求错误")
    datas = data.get("datas") or []
    recordnum = int(data.get("recordnum") or 0)
    return datas, recordnum


def title_keep(title: str, kind: str) -> bool:
    t = title or ""
    if DROP_TITLE.search(t):
        return False
    if kind == "gcjs_other":
        # municipal mixed column: keep demand-like titles only
        if KEEP_TITLE.search(t):
            return True
        # many city notices omit the words 招标公告
        if re.search(r"(工程|项目|采购|施工|监理|设计|服务)", t) and not DROP_TITLE.search(t):
            return True
        return False
    return True


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text("\n", strip=True)
    text = unescape(text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def extract_detail(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = ""
    meta_title = soup.find("meta", attrs={"name": "ArticleTitle"})
    if meta_title and meta_title.get("content"):
        title = meta_title["content"].strip()
    if not title:
        h = soup.select_one(".dlist_title")
        title = h.get_text(strip=True) if h else ""
    pub = ""
    meta_pub = soup.find("meta", attrs={"name": "PubDate"})
    if meta_pub and meta_pub.get("content"):
        pub = meta_pub["content"].strip()[:10]
    source = ""
    meta_src = soup.find("meta", attrs={"name": "ContentSource"})
    if meta_src and meta_src.get("content"):
        source = meta_src["content"].strip()
    column = ""
    meta_col = soup.find("meta", attrs={"name": "ColumnName"})
    if meta_col and meta_col.get("content"):
        column = meta_col["content"].strip()

    zoom = soup.select_one("#Zoom") or soup.select_one(".dlist_con")
    zoom_html = str(zoom) if zoom else ""
    imgs = zoom.find_all("img") if zoom else []
    text = html_to_text(zoom_html) if zoom_html else ""
    # drop leftover editor chrome
    text = re.sub(r"var ConTent_zrbj[\s\S]*", "", text).strip()
    return {
        "title": title,
        "published_at": pub,
        "source": source,
        "column": column,
        "text": text,
        "img_count": len(imgs),
        "html_len": len(html),
    }


def pick_field(text: str, patterns: list[str]) -> str:
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:　")
            if val and val not in ("/", "无", "-", "详见招标文件"):
                return val[:200]
    return ""


def has_work_content(text: str, title: str) -> bool:
    if not text or len(text) < 80:
        return False
    if WORK_HINT.search(text) or WORK_HINT.search(title):
        return True
    return len(text) >= 200


def notice_head(text: str) -> str:
    cleaned = re.sub(
        r"资格预审\s*/\s*招标公告\s*中标候选人公示\s*中标结果公告\s*书面报告\s*特殊事项公告",
        " ",
        text or "",
    )
    cleaned = re.sub(r"交易公开\s*\(?\s*招标公告\s*\)?\s*>?\s*详情", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:280]


def classify_info_type(kind: str, title: str, text: str, column: str) -> str | None:
    if DROP_TITLE.search(title):
        return None
    if column and DROP_TITLE.search(column) and column not in ("其它", "招标公告", "采购公告"):
        return None
    head = notice_head(text)
    if re.search(r"(中标结果公告|中标结果公示|中标候选人公示|成交公告|流标公告|废标公告|终止公告)", head[:160]):
        return None
    demand = bool(
        re.search(
            r"(招标公告|采购公告|竞争性磋商|竞争性谈判|询价公告|磋商公告|谈判公告|公开招标|招标范围|项目概况)",
            title + " " + head + " " + text[:500],
        )
    )
    if kind == "gcjs_other" and not demand:
        return None
    if kind.startswith("gcjs"):
        if re.search(r"(采购公告|磋商|谈判|询价)", title):
            return "采购公告"
        return "招标公告"
    return "采购公告"


def build_item(meta: dict, detail: dict, url: str) -> dict | None:
    title = detail["title"] or meta.get("DOCTITLE") or ""
    published = detail["published_at"] or (meta.get("DOCRELTIME") or "")[:10]
    if published < START or published > END:
        return None
    text = detail["text"]
    kind = meta["_kind"]
    info_type = classify_info_type(kind, title, text, detail.get("column") or "")
    if not info_type:
        return None
    if DROP_TITLE.search(title):
        return None
    if not has_work_content(text, title):
        return None

    buyer = pick_field(
        text,
        [
            r"采购人信息[\s\S]{0,40}?名\s*称[:：]\s*([^\n]{2,80})",
            r"招标人名称[:：\s]+([^\n]{2,80})",
            r"招标人为\s*([^\s（(][^。；;\n]{1,60})",
            r"招标人[:：]\s*([^\n]{2,80})",
            r"招标人\s+([^\s][^\n]{1,80})",
            r"采购人[:：]\s*([^\n]{2,80})",
            r"名\s*称[:：]\s*([^\n]{2,80})",
        ],
    )
    place = pick_field(
        text,
        [
            r"建设地点[:：]\s*([^\n]{2,120})",
            r"项目地址[:：\s]+([^\n]{2,120})",
            r"项目地点[:：]\s*([^\n]{2,120})",
            r"交货地点[:：]\s*([^\n]{2,120})",
            r"地\s*址[:：]\s*([^\n]{2,120})",
        ],
    )
    budget = pick_field(
        text,
        [
            r"预算金额[:：]\s*([^\n]{1,40})",
            r"预算金额（元）[:：]\s*([^\n]{1,40})",
            r"标段\s*[（(]包[)）]\s*估算价[:：\s]*([^\n]{1,40})",
            r"合同估算价[:：]\s*([^\n]{1,40})",
            r"最高限价[:：]\s*([^\n]{1,40})",
            r"招标控制价[:：]\s*([^\n]{1,40})",
            r"项目总投资[:：\s]+([^\n]{1,40})",
            r"投资额[:：]\s*([^\n]{1,40})",
        ],
    )
    summary_src = text
    for key in ("采购需求", "招标范围", "建设内容", "项目概况", "服务内容", "采购内容"):
        idx = text.find(key)
        if idx >= 0:
            summary_src = text[idx : idx + 280]
            break
    summary = re.sub(r"\s+", " ", summary_src)[:280]
    detail_text = re.sub(r"\s+", " ", text)[:1800]
    platform = "辽宁省公共资源交易网"
    if detail.get("source") and detail["source"] not in ("采购文件编审部", "公共资源交易部"):
        platform = f"辽宁省公共资源交易网/{detail['source']}"

    source_label = meta["_source_label"]
    business = meta["_business"]
    if kind == "gcjs_other" and re.search(r"(采购|货物|服务)", title) and not re.search(r"(施工|监理)", title):
        source_label = "工程建设"
        business = "工程建设"
        if re.search(r"(采购公告|磋商|谈判|询价)", title):
            info_type = "采购公告"

    return {
        "site": "辽宁省公共资源交易网",
        "source_label": source_label,
        "region": "辽宁省",
        "business": business,
        "info_type": info_type,
        "title": title,
        "url": url,
        "detail_url": url,
        "summary": summary,
        "detail": detail_text,
        "buyer": buyer,
        "place": place,
        "budget": budget,
        "platform": platform,
        "published_at": published,
    }


def collect_channel(ch: dict) -> list[dict]:
    items: list[dict] = []
    page = 1
    recordnum = None
    while True:
        url = list_url(ch["docchannel"], page)
        dest = LIST_DIR / f"{ch['kind']}_{ch['docchannel']}_{page:03d}.json"
        text = fetch(url, dest)
        datas, rec = parse_list(text)
        if recordnum is None:
            recordnum = rec
            log(f"channel {ch['docchannel']} {ch['kind']} recordnum={recordnum}")
        if not datas:
            break
        for row in datas:
            row["_kind"] = ch["kind"]
            row["_source_label"] = ch["source_label"]
            row["_business"] = ch["business"]
            row["_info_type"] = ch["info_type"]
            items.append(row)
        if page * 10 >= recordnum:
            break
        page += 1
        if page > 80:
            break
    return items


def main() -> None:
    global STOP_REASON
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", encoding="utf-8")
    collectable = True
    stop_reason = (
        "完成采集。辽宁省公共资源交易网公开列表与详情可访问，未遇到 403/405/429、验证码或登录墙。"
        "辽宁政府采购网列表请求带 fn 签名头，按约束未调用该签名接口。"
        "图片型详情因无法提取工作内容已丢弃。"
    )
    raw_rows: list[dict] = []
    kept: list[dict] = []
    skipped = {"title": 0, "detail": 0, "date": 0, "nowork": 0}

    try:
        # confirm official list page is public
        fetch("https://ggzy.ln.gov.cn/jyxx/", CACHE / "jyxx.html")
        for ch in CHANNELS:
            raw_rows.extend(collect_channel(ch))

        # unique by url
        seen = set()
        uniq = []
        for row in raw_rows:
            u = row.get("DOCPUBURL") or ""
            if not u or u in seen:
                continue
            seen.add(u)
            uniq.append(row)
        log(f"list unique={len(uniq)}")

        candidates = []
        for row in uniq:
            title = row.get("DOCTITLE") or ""
            pub = (row.get("DOCRELTIME") or "")[:10]
            if pub < START or pub > END:
                skipped["date"] += 1
                continue
            if not title_keep(title, row["_kind"]):
                skipped["title"] += 1
                continue
            candidates.append(row)
        log(f"title candidates={len(candidates)}")

        for i, row in enumerate(candidates, 1):
            url = row["DOCPUBURL"]
            slug = re.sub(r"[^0-9A-Za-z]+", "_", url.split("/")[-1])[:80]
            dest = DETAIL_DIR / f"{slug}.html"
            html = fetch(url, dest, referer=url)
            detail = extract_detail(html)
            item = build_item(row, detail, url)
            if item is None:
                if not has_work_content(detail["text"], detail["title"] or row.get("DOCTITLE") or ""):
                    skipped["nowork"] += 1
                else:
                    skipped["detail"] += 1
                log(f"skip {i}/{len(candidates)} {row.get('DOCTITLE','')[:60]}")
                continue
            kept.append(item)
            log(f"keep {i}/{len(candidates)} {item['published_at']} {item['title'][:60]}")

    except StopCollect as e:
        collectable = False
        stop_reason = f"停止采集：{e}"
        STOP_REASON = stop_reason
        log(stop_reason)

    kept.sort(key=lambda x: (x["published_at"], x["title"]), reverse=True)
    week_total = sum(1 for x in kept if x["published_at"] >= WEEK_START)
    samples = [x["title"] for x in kept[:3]]
    payload = {
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "辽宁省公共资源交易网",
        "official_urls": [
            "https://ggzy.ln.gov.cn/",
            "https://ggzy.ln.gov.cn/jyxx/",
            "http://www.ccgp-liaoning.gov.cn/",
        ],
        "date_range": [START, END],
        "collectable": collectable and (len(kept) > 0 or stop_reason.startswith("完成")),
        "total": len(kept),
        "week_total": week_total,
        "sample_titles": samples,
        "stop_reason": stop_reason
        if collectable
        else stop_reason,
        "ccgp_note": "辽宁政府采购网公开列表请求带 fn 签名头，按约束未调用该签名接口。",
        "skipped": skipped,
        "items": kept,
    }
    # if we stopped mid-way, still write what we have, but collectable depends
    if not collectable:
        payload["collectable"] = False
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (CACHE / "stop_reason.json").write_text(
        json.dumps(
            {
                "scanned_at": payload["scanned_at"],
                "official_urls": payload["official_urls"],
                "collectable": payload["collectable"],
                "total": payload["total"],
                "week_total": payload["week_total"],
                "sample_titles": samples,
                "stop_reason": payload["stop_reason"],
                "ccgp_note": payload["ccgp_note"],
                "skipped": skipped,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    log(f"wrote {OUT} total={len(kept)} week={week_total}")


if __name__ == "__main__":
    main()
