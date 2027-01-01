# -*- coding: utf-8 -*-
"""Collect public Gansu tender/procurement notices from rendered official pages."""
from __future__ import annotations


import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
import hashlib
import io
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import TimeoutError as PwTimeout
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

ROOT = Path(r"D:\Works\16-中船航海\国内企业热门需求")
CACHE = ROOT / "cache" / "gansu"
LIST_DIR = CACHE / "lists"
DETAIL_DIR = CACHE / "details"
PDF_DIR = CACHE / "pdfs"
OUT = ROOT / "data" / "extra_gansu.json"
REPORT = CACHE / "report.json"
LOG = CACHE / "crawl.log"

EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
LIST_URL = "https://sjfz.ggzyjy.gansu.gov.cn:19002/#/list-search?pop=true"
OFFICIAL = "https://ggzyjy.gansu.gov.cn/"
SITE = "甘肃省公共资源交易网"
REGION = "甘肃省"
START = SCAN_START
END = SCAN_END
WEEK_START = SCAN_WEEK_START
DELAY = 1.15
STOP_CODES = {403, 405, 429}

TRADES = [
    ("工程建设", "招标公告", "招标公告"),
    ("政府采购", "采购公告", "采购公告"),
    ("国企采购", "采购公告", "采购公告"),
]

DROP_WORDS = [
    "中标", "成交", "结果公示", "结果公告", "变更公告", "更正公告", "更正", "澄清",
    "废标", "流标", "终止", "中止", "答疑", "合同公告", "合同公示", "候选人", "交易见证书",
]
WORK_HINTS = [
    "招标范围", "采购需求", "项目概况", "建设内容", "招标内容", "采购内容",
    "服务内容", "工程概况", "项目基本情况", "标段", "工期", "服务期",
    "建设规模", "建设地点", "合同履行期限", "招标条件", "资格条件",
]
REAL_WORK = [
    "招标条件", "采购需求", "项目概况", "工程概况", "招标内容", "采购内容",
    "建设内容", "资格条件", "申请人的资格", "招标内容与范围",
]


def is_good_notice(text: str) -> bool:
    t = text or ""
    if "办理流程公开" in t or t.strip().startswith("20") and "招标计划" in t[:60]:
        return False
    if "免费下载招标文件" in t and "我要投标" in t and "招标条件" not in t and "采购需求" not in t:
        return False
    return len(t) >= 120 and any(h in t for h in REAL_WORK)


class StopCrawl(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def sleep():
    time.sleep(DELAY)


def item_key(trade: str, center: str, title: str, date: str) -> str:
    raw = f"{trade}|{center}|{title}|{date}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def norm_text(text: str) -> str:
    text = (text or "").replace("\xa0", " ").replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def clip(text: str, n: int) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:n]


def extract_field(text: str, patterns: list[str]) -> str:
    blob = text or ""
    for p in patterns:
        m = re.search(p, blob)
        if m:
            val = re.sub(r"\s+", " ", m.group(1)).strip(" ：:　,，;；")
            if 1 < len(val) < 120:
                return val
    return ""


def should_drop(title: str, extra: str = "") -> bool:
    blob = f"{title} {extra}"
    return any(w in blob for w in DROP_WORDS)


def looks_blocked(text: str) -> str | None:
    t = text or ""
    low = t.lower()
    if "验证码" in t and ("请输入" in t or "captcha" in low or "验证码查询" in t):
        return "页面出现验证码"
    if ("请登录" in t or "用户登录" in t) and "招标公告" not in t and "采购公告" not in t and "项目信息" not in t:
        return "页面出现登录墙"
    return None


def pdf_to_text(data: bytes) -> str:
    text = ""
    try:
        import pymupdf
        doc = pymupdf.open(stream=data, filetype="pdf")
        text = "\n".join(page.get_text() or "" for page in doc)
    except Exception:
        text = ""
    if len(text.strip()) < 80:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "".join(lines)


def parse_list_item(text: str) -> dict | None:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if len(lines) < 2:
        return None
    date = ""
    for ln in reversed(lines):
        if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", ln):
            date = ln
            break
    if not date:
        return None
    center = lines[0].strip("【】")
    title = lines[1]
    extra = " ".join(lines[2:])
    return {"center": center, "title": title, "date": date, "extra": extra, "raw": text}


class Crawler:
    def __init__(self, limit: int = 0):
        self.limit = limit
        self.stop_http = None
        self.pdf_bytes = None
        self.pdf_status = None
        self.pdf_url = ""

    def on_response(self, resp):
        try:
            status = resp.status
            url = resp.url or ""
        except Exception:
            return
        if status in STOP_CODES and "sjfz.ggzyjy.gansu.gov.cn" in url:
            self.stop_http = f"HTTP {status} {url[:180]}"
        ct = ""
        try:
            ct = (resp.headers or {}).get("content-type", "")
        except Exception:
            ct = ""
        if status == 200 and ("pdf" in ct.lower() or url.lower().endswith(".pdf") or "TENDER_ANNOUNCEMENT" in url or "/pdf/" in url.lower()):
            self.pdf_url = url
            self.pdf_status = status
        if status in STOP_CODES and ("pdf" in (url.lower()) or "xb-cloud.com" in url):
            self.stop_http = f"HTTP {status} {url[:180]}"

    def check_stop(self, page=None):
        if self.stop_http:
            raise StopCrawl(self.stop_http)
        if page is not None:
            try:
                txt = page.inner_text("body")
            except Exception:
                txt = ""
            blocked = looks_blocked(txt)
            if blocked:
                raise StopCrawl(blocked)

    def open_list(self, page, trade: str):
        page.goto(LIST_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2800)
        sleep()
        self.check_stop(page)
        page.get_by_role("radio", name=trade, exact=True).click()
        page.wait_for_timeout(1200)
        sleep()
        page.get_by_role("radio", name="项目公告", exact=True).click()
        page.wait_for_timeout(1800)
        sleep()
        self.check_stop(page)
        page.locator(".el-pagination .el-select").click()
        page.wait_for_timeout(400)
        page.get_by_text("100条/页", exact=True).click()
        page.wait_for_timeout(2000)
        sleep()
        self.check_stop(page)

    def current_items(self, page) -> list[dict]:
        raws = page.evaluate(
            """() => [...document.querySelectorAll('ul li')]
                .filter(e => /20\\d{2}-\\d{2}-\\d{2}/.test(e.innerText||''))
                .map((e,i) => ({i, text: e.innerText||''}))"""
        )
        out = []
        for rec in raws:
            parsed = parse_list_item(rec["text"])
            if not parsed:
                continue
            parsed["index"] = rec["i"]
            out.append(parsed)
        return out

    def collect_lists(self, page) -> list[dict]:
        all_items = []
        for trade, source_label, info_type in TRADES:
            self.open_list(page, trade)
            total_txt = ""
            try:
                total_txt = page.locator(".el-pagination__total").inner_text()
            except Exception:
                pass
            log(f"list {trade} {total_txt}")
            page_no = 1
            empty_old = 0
            trade_items = []
            while page_no <= 20:
                items = self.current_items(page)
                (LIST_DIR / f"{trade}_p{page_no:02d}.json").write_text(
                    json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                dates = [x["date"] for x in items]
                log(f"{trade} page {page_no} n={len(items)} dates={min(dates) if dates else '-'}..{max(dates) if dates else '-'}")
                in_range = 0
                for it in items:
                    if it["date"] < START or it["date"] > END:
                        continue
                    in_range += 1
                    if should_drop(it["title"], it["extra"]):
                        continue
                    trade_items.append({
                        "trade": trade,
                        "source_label": source_label,
                        "info_type": info_type,
                        "business": trade,
                        "center": it["center"],
                        "title": it["title"],
                        "published_at": it["date"],
                        "extra": it["extra"],
                        "page": page_no,
                        "index": it["index"],
                    })
                if dates and max(dates) < START:
                    empty_old += 1
                else:
                    empty_old = 0
                if empty_old >= 1 and in_range == 0:
                    break
                nxt = page.locator(".btn-next")
                disabled = nxt.get_attribute("disabled")
                cls = nxt.get_attribute("class") or ""
                if disabled is not None or "disabled" in cls:
                    break
                nxt.click()
                page.wait_for_timeout(1800)
                sleep()
                self.check_stop(page)
                page_no += 1
            log(f"{trade} in-range candidates {len(trade_items)}")
            all_items.extend(trade_items)
        # dedupe
        seen = set()
        uniq = []
        for it in all_items:
            k = item_key(it["trade"], it["center"], it["title"], it["published_at"])
            if k in seen:
                continue
            seen.add(k)
            it["key"] = k
            uniq.append(it)
        (CACHE / "candidates.json").write_text(json.dumps(uniq, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"candidates {len(uniq)}")
        return uniq

    def goto_candidate_page(self, page, trade: str, page_no: int, current_trade: str | None, current_page: int) -> tuple[str, int]:
        if current_trade != trade:
            self.open_list(page, trade)
            current_trade = trade
            current_page = 1
        while current_page < page_no:
            nxt = page.locator(".btn-next")
            nxt.click()
            page.wait_for_timeout(1600)
            sleep()
            self.check_stop(page)
            current_page += 1
        return current_trade, current_page

    def find_li(self, page, cand: dict):
        items = self.current_items(page)
        for it in items:
            if it["title"] == cand["title"] and it["date"] == cand["published_at"] and it["center"] == cand["center"]:
                return page.locator("ul li").filter(has_text=cand["title"]).nth(0), it["index"]
        # fallback by title
        loc = page.locator("ul li").filter(has_text=cand["title"])
        if loc.count():
            return loc.first, -1
        return None, -1

    def extract_notice_html(self, pop) -> str:
        text = pop.inner_text("body")
        # slice announcement body
        m = re.search(r"【正常公告】.*", text)
        body = text
        if m:
            body = text[m.start():]
        for stop in ["办理流程公开", "相关附件：", "相关文件"]:
            if stop in body:
                # keep 相关附件 names but drop process
                if stop == "办理流程公开":
                    body = body.split(stop)[0]
        body = norm_text(body)
        return body

    def extract_project_info(self, pop) -> str:
        pop.get_by_text("项目信息", exact=True).first.click()
        pop.wait_for_timeout(1600)
        sleep()
        self.check_stop(pop)
        return norm_text(pop.inner_text("body"))

    def click_notice_tab(self, pop) -> None:
        for lab in ["公告信息", "预审公告信息"]:
            loc = pop.get_by_text(lab, exact=True)
            if loc.count():
                loc.first.click()
                pop.wait_for_timeout(1400)
                sleep()
                self.check_stop(pop)
                return
        log("no notice tab")

    def fetch_pdf_via_page(self, context, pop) -> str:
        self.pdf_bytes = None
        self.pdf_url = ""
        self.click_notice_tab(pop)
        self.check_stop(pop)
        html_notice = self.extract_notice_html(pop)
        if is_good_notice(html_notice):
            return html_notice
        dl = pop.get_by_text("下载", exact=True)
        if not dl.count():
            return html_notice
        pdf_page = None
        try:
            with context.expect_page(timeout=10000) as pinfo:
                dl.first.click()
            pdf_page = pinfo.value
            pdf_page.wait_for_timeout(1800)
            sleep()
            self.check_stop()
            if self.pdf_bytes:
                pdf_text = pdf_to_text(self.pdf_bytes)
                if is_good_notice(pdf_text):
                    return pdf_text
                if len(pdf_text) > len(html_notice):
                    html_notice = pdf_text
            # fallback: if browser opened pdf url, read via page request of public url
            url = pdf_page.url
            if url and url.startswith("http"):
                resp = context.request.get(url, timeout=30000)
                if resp.status in STOP_CODES:
                    raise StopCrawl(f"HTTP {resp.status} {url[:180]}")
                data = resp.body()
                if data[:4] == b"%PDF":
                    self.pdf_bytes = data
                    self.pdf_url = url
                    pdf_text = pdf_to_text(data)
                    if is_good_notice(pdf_text):
                        return pdf_text
                    if len(pdf_text) > len(html_notice):
                        html_notice = pdf_text
        except StopCrawl:
            raise
        except PwTimeout:
            pass
        except Exception as e:
            log(f"pdf fail {e}")
        finally:
            if pdf_page is not None:
                try:
                    pdf_page.close()
                except Exception:
                    pass
        return html_notice

    def fill_one(self, context, page, cand: dict) -> dict | None:
        cache_path = DETAIL_DIR / f"{cand['key']}.json"
        if cache_path.exists():
            rec = json.loads(cache_path.read_text(encoding="utf-8"))
            return rec if rec.get("keep") else None
        li, _ = self.find_li(page, cand)
        if li is None:
            log(f"missing li {cand['title'][:40]}")
            cache_path.write_text(json.dumps({"keep": False, "reason": "list item missing"}, ensure_ascii=False), encoding="utf-8")
            return None
        pop = None
        try:
            with context.expect_page(timeout=12000) as pinfo:
                li.click()
            pop = pinfo.value
            pop.wait_for_timeout(2000)
            sleep()
            try:
                pop.get_by_text("项目信息", exact=True).first.wait_for(timeout=15000)
            except Exception:
                log(f"detail not ready {pop.url} text={(pop.inner_text('body') or '')[:180]!r}")
                raise
            self.check_stop(pop)
            detail_url = pop.url
            project = ""
            try:
                project = self.extract_project_info(pop)
            except StopCrawl:
                raise
            except Exception as e:
                log(f"project info fail {e}")
            notice = ""
            try:
                notice = self.fetch_pdf_via_page(context, pop)
            except StopCrawl:
                raise
            except Exception as e:
                log(f"notice fail {e}")
            project_body = project or ""
            if "招标项目" in project_body:
                project_body = project_body[project_body.find("招标项目"):]
            if "办理流程公开" in project_body:
                project_body = project_body.split("办理流程公开")[0]
            notice_has_work = any(h in (notice or "") for h in WORK_HINTS)
            project_has_work = any(h in project_body for h in WORK_HINTS + REAL_WORK)
            if is_good_notice(notice) and notice_has_work:
                blob = notice
            elif project_has_work:
                blob = project_body
            elif is_good_notice(notice):
                blob = notice
            else:
                blob = project_body
            if self.pdf_bytes:
                (PDF_DIR / f"{cand['key']}.pdf").write_bytes(self.pdf_bytes)
            merged = (project or "") + " " + (notice or "")
            buyer = extract_field(merged, [
                r"招标人\s+(.{2,40}?)\s+招标代理",
                r"招标人为\s*([^，,。；;]{2,40})",
                r"招标人[:：]\s*([^，,。；;\n]{2,40})",
                r"采购人信息\s*名称[:：]\s*([^地址\n]{2,40})",
                r"采购人[:：]\s*([^，,。；;\n]{2,40})",
                r"项目业主为\s*([^，,。；;]{2,40})",
                r"名称[:：]\s*([^地址\n]{2,40})",
            ])
            place = extract_field(merged, [
                r"项目建设地点[:：]\s*([^（(\d。；;]{2,60})",
                r"建设地点[:：]\s*([^（(\d。；;]{2,60})",
                r"建设地址[:：]\s*([^（(\d。；;]{2,60})",
                r"项目地点[:：]\s*([^（(\d。；;]{2,60})",
                r"本项目位于([^，,。；;]{2,60})",
                r"交货地点[:：]\s*([^（(\d。；;]{2,60})",
                r"地址[:：]\s*([^电话联系\n]{2,60})",
            ]) or cand["center"]
            budget = extract_field(merged, [
                r"预算金额[:：]\s*([0-9,.]+\s*元?)",
                r"项目概算（万元）\s*([0-9.]+)",
                r"项目概算总投资[:：]\s*([0-9,.]+\s*万元?)",
                r"项目概算[:：]\s*([0-9,.]+\s*万元?)",
                r"项目总投资为?\s*([0-9,.]+\s*万元?)",
                r"合同估算价[:：]?\s*([0-9,.]+\s*万元?)",
            ])
            if budget and re.fullmatch(r"[0-9.]+", budget):
                budget = budget + "万元"
            title = cand["title"]
            m = re.search(r"【正常公告】\s*(.+?(?:招标公告|预审公告|资格预审公告|采购公告|磋商公告|谈判公告|询价公告))", notice or "")
            if m:
                nt = m.group(1).strip()
                if "变更公告" not in nt and "更正公告" not in nt:
                    title = nt
            keep = True
            reason = ""
            header = ""
            hm = re.search(r"【正常公告】.{0,80}", notice or "")
            if hm:
                header = hm.group(0)
            if should_drop(title, header):
                keep = False
                reason = "drop type"
            elif len(blob) < 80 or not any(h in blob for h in WORK_HINTS):
                keep = False
                reason = "no work content"
            rec = {
                "keep": keep,
                "reason": reason,
                "item": {
                    "site": SITE,
                    "source_label": cand["source_label"],
                    "region": REGION,
                    "business": cand["business"],
                    "info_type": cand["info_type"],
                    "title": title,
                    "url": detail_url,
                    "detail_url": detail_url,
                    "summary": clip(blob, 280),
                    "detail": clip(blob, 1800) if len(blob) > 1800 else blob[:1800],
                    "buyer": buyer,
                    "place": place,
                    "budget": budget,
                    "platform": SITE,
                    "published_at": cand["published_at"],
                } if keep else None,
                "pdf_url": self.pdf_url,
                "notice_len": len(notice),
            }
            # clip detail to 1800 chars
            if rec["item"]:
                rec["item"]["detail"] = (rec["item"]["detail"] or "")[:1800]
            cache_path.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
            if not keep:
                log(f"skip {reason} {title[:40]}")
                return None
            return rec
        finally:
            if pop is not None:
                try:
                    pop.close()
                except Exception:
                    pass

    def run(self):
        LIST_DIR.mkdir(parents=True, exist_ok=True)
        DETAIL_DIR.mkdir(parents=True, exist_ok=True)
        PDF_DIR.mkdir(parents=True, exist_ok=True)
        CACHE.mkdir(parents=True, exist_ok=True)
        report = {
            "official_url": OFFICIAL,
            "list_url": LIST_URL,
            "can_collect": False,
            "total": 0,
            "week_count": 0,
            "sample_titles": [],
            "stop_reason": "无",
            "ccgp_url": "https://www.ccgp-gansu.gov.cn/",
            "ccgp_stop": "甘肃政府采购网信息公告查询页要求验证码查询，按约束停止该入口，未绕过。",
        }
        kept = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, executable_path=EXE)
                context = browser.new_context(accept_downloads=True)
                context.on("response", self.on_response)
                page = context.new_page()
                cand_path = CACHE / "candidates.json"
                if cand_path.exists() and cand_path.stat().st_size > 20:
                    candidates = json.loads(cand_path.read_text(encoding="utf-8"))
                    log(f"reuse candidates {len(candidates)}")
                else:
                    candidates = self.collect_lists(page)
                if self.limit:
                    candidates = candidates[: self.limit]
                current_trade = None
                current_page = 0
                for i, cand in enumerate(candidates, 1):
                    current_trade, current_page = self.goto_candidate_page(
                        page, cand["trade"], cand["page"], current_trade, current_page
                    )
                    try:
                        rec = self.fill_one(context, page, cand)
                    except StopCrawl:
                        raise
                    except Exception as e:
                        log(f"detail error {cand['title'][:40]} {e}")
                        rec = None
                    if rec and rec.get("item"):
                        kept.append(rec["item"])
                    if i % 10 == 0:
                        log(f"details {i}/{len(candidates)} kept={len(kept)}")
                        self.write_out(kept, report, partial=True)
                browser.close()
            kept.sort(key=lambda x: x.get("published_at") or "", reverse=True)
            self.write_out(kept, report, partial=False)
            report.update({
                "can_collect": True,
                "total": len(kept),
                "week_count": sum(1 for x in kept if (x.get("published_at") or "") >= WEEK_START),
                "sample_titles": [x["title"] for x in kept[:5]],
                "stop_reason": "公共资源交易网可采集。甘肃政府采购网信息公告查询页要求验证码，该入口已停止。"
                if kept else "未采到符合条件的公开需求公告",
            })
        except StopCrawl as e:
            report["can_collect"] = bool(kept)
            report["total"] = len(kept)
            report["week_count"] = sum(1 for x in kept if (x.get("published_at") or "") >= WEEK_START)
            report["sample_titles"] = [x["title"] for x in kept[:5]]
            report["stop_reason"] = e.reason
            log("STOP " + e.reason)
            if kept:
                self.write_out(kept, report, partial=True)
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))

    def write_out(self, kept, report, partial: bool):
        payload = {
            "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": SITE,
            "total": len(kept),
            "items": kept,
        }
        OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if not partial:
            log(f"wrote {OUT} total={len(kept)}")


if __name__ == "__main__":
    limit = 0
    if len(sys.argv) > 1:
        limit = int(sys.argv[1])
    Crawler(limit=limit).run()
