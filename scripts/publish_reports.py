# -*- coding: utf-8 -*-
"""Publish weekly JSON and thin HTML shells for enterprise demand boards."""
from __future__ import annotations

import html
import json
import re
import shutil
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT
SRC = ROOT / "data" / "notices.json"
TAGS_FILE = ROOT / "data" / "tags.json"
WEEKS_DIR = ROOT / "data" / "weeks"
DAILY_DIR = ROOT / "data" / "daily"
INDEX_FILE = ROOT / "data" / "index.json"
MAX_AGE_DAYS = 14
PAGE_SIZE = 15
NAV_HREF = "https://czymark.github.io/demand-nav/"
MAP_NAMES = {
    "北京": "北京市",
    "上海": "上海市",
    "天津": "天津市",
    "重庆": "重庆市",
    "北京市": "北京市",
    "天津市": "天津市",
    "河北省": "河北省",
    "山西省": "山西省",
    "内蒙古自治区": "内蒙古自治区",
    "辽宁省": "辽宁省",
    "吉林省": "吉林省",
    "黑龙江省": "黑龙江省",
    "上海市": "上海市",
    "江苏省": "江苏省",
    "浙江省": "浙江省",
    "安徽省": "安徽省",
    "福建省": "福建省",
    "江西省": "江西省",
    "山东省": "山东省",
    "河南省": "河南省",
    "湖北省": "湖北省",
    "湖南省": "湖南省",
    "广东省": "广东省",
    "广西壮族自治区": "广西壮族自治区",
    "海南省": "海南省",
    "重庆市": "重庆市",
    "四川省": "四川省",
    "贵州省": "贵州省",
    "云南省": "云南省",
    "西藏自治区": "西藏自治区",
    "陕西省": "陕西省",
    "甘肃省": "甘肃省",
    "青海省": "青海省",
    "宁夏回族自治区": "宁夏回族自治区",
    "新疆维吾尔自治区": "新疆维吾尔自治区",
    "台湾省": "台湾省",
    "香港特别行政区": "香港特别行政区",
    "澳门特别行政区": "澳门特别行政区",
}


def parse_date(value: str):
    text = (value or "").strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def item_day(item: dict):
    value = item.get("published_date")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return parse_date(str(value or item.get("published_at") or ""))


def with_published_date(items: list[dict]) -> list[dict]:
    rows = []
    for item in items:
        day = item_day(item)
        if day is None:
            continue
        row = dict(item)
        row["published_date"] = day
        rows.append(row)
    return rows


def iso_week(day: date) -> tuple[int, int]:
    info = day.isocalendar()
    return info.year, info.week


def week_range(year: int, week: int) -> tuple[date, date]:
    start = date.fromisocalendar(year, week, 1)
    return start, start + timedelta(days=6)


def week_dir(year: int, week: int) -> Path:
    return BOARD / str(year) / f"第{week:02d}周"


def week_json_name(year: int, week: int) -> str:
    return f"{year}-W{week:02d}.json"


def week_json_path(year: int, week: int) -> Path:
    return WEEKS_DIR / week_json_name(year, week)


def week_stats_name(year: int, week: int) -> str:
    return f"{year}-W{week:02d}-stats.json"


def week_stats_path(year: int, week: int) -> Path:
    return WEEKS_DIR / week_stats_name(year, week)


def week_parts_dir(year: int, week: int) -> Path:
    return WEEKS_DIR / f"{year}-W{week:02d}"


def daily_parts_dir(day: date) -> Path:
    return DAILY_DIR / day.isoformat()


def write_compact(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def clear_json_dir(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.json"):
        old.unlink()


def part_key(name: str) -> str:
    return (name or "未写地区").encode("utf-8").hex()


def clear_part_tree(folder: Path) -> None:
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)


def write_parts(folder: Path, items: list[dict]) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.json"):
        old.unlink()
    pages = 0
    for start in range(0, len(items), PAGE_SIZE):
        pages += 1
        write_compact(folder / f"{pages:04d}.json", {"page": pages, "items": items[start : start + PAGE_SIZE]})
    manifest = {"page_size": PAGE_SIZE, "pages": pages, "total": len(items)}
    write_compact(folder / "index.json", manifest)
    return manifest


def write_grouped_parts(folder: Path, items: list[dict], allowed: set[str] | None = None) -> None:
    clear_part_tree(folder)
    write_parts(folder, items)
    by_tag: dict[str, list[dict]] = {}
    by_region: dict[str, list[dict]] = {}
    for item in items:
        region = item.get("region") or "未写地区"
        by_region.setdefault(region, []).append(item)
        for tag in item.get("tags") or []:
            if allowed is not None and tag not in allowed:
                continue
            by_tag.setdefault(tag, []).append(item)
    for name, rows in by_tag.items():
        write_parts(folder / "by-tag" / part_key(name), rows)
    for name, rows in by_region.items():
        write_parts(folder / "by-region" / part_key(name), rows)


def allowed_tags(vocab: dict) -> set[str]:
    return {str(tag.get("name")) for tag in vocab.get("tags") or [] if tag.get("name")}


def tag_rows(items: list[dict], allowed: set[str]) -> list[list]:
    counts: Counter[str] = Counter()
    for item in items:
        for tag in item.get("tags") or []:
            if tag in allowed:
                counts[tag] += 1
    return [[name, count] for name, count in sorted(counts.items(), key=lambda row: (-row[1], row[0]))]


def region_groups(items: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for item in items:
        name = item.get("region") or "未写地区"
        groups.setdefault(name, []).append(item)
    return groups


def load_vocab() -> dict:
    if not TAGS_FILE.exists():
        return {"noise": [], "tags": []}
    return json.loads(TAGS_FILE.read_text(encoding="utf-8"))


WORK_MARKS = (
    "采购需求",
    "采购内容",
    "招标内容",
    "招标范围",
    "项目概况",
    "建设内容",
    "服务内容",
    "工作内容",
    "标段划分",
)


def work_excerpt(text: str, limit: int = 420) -> str:
    blob = plain_text(text)
    if not blob:
        return ""
    start = 0
    for mark in WORK_MARKS:
        pos = blob.find(mark)
        if pos >= 0:
            start = pos
            break
    return blob[start : start + limit]


def article_text(item: dict) -> str:
    title = str(item.get("title") or "")
    summary = plain_text(item.get("summary") or "")
    excerpt = work_excerpt(item.get("detail") or "")
    parts = [title]
    if summary and summary != title:
        parts.append(summary[:240])
    if excerpt and excerpt not in parts:
        parts.append(excerpt)
    return " ".join(parts).strip()


def clean_title(title: str, vocab: dict) -> str:
    text = str(title or "")
    for noise in vocab.get("noise") or []:
        noise = str(noise)
        if noise:
            text = text.replace(noise, "")
    text = re.sub(r"20\d{2}年度?", "", text)
    text = re.sub(r"[（(【\[][^）)】\]]{0,24}[）)】\]]", "", text)
    text = re.sub(r"(招标公告|采购公告|公开招标|公告|项目)$", "", text)
    return re.sub(r"\s+", "", text).strip(" -_/")


def skip_tag(name: str, tag: dict, text: str) -> bool:
    unless = [str(word) for word in (tag.get("unless") or []) if word]
    if unless and any(word in text for word in unless):
        return True
    if "食堂" in text and "餐饮" in name:
        return True
    return False


def word_hit(word: str, text: str) -> bool:
    if word.isascii() and any(ch.isalnum() for ch in word):
        return re.search(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", text, re.I) is not None
    return word in text


def match_vocab(text: str, vocab: dict, min_word_len: int = 0) -> list[str]:
    found = []
    for tag in vocab.get("tags") or []:
        name = str(tag.get("name") or "").strip()
        if not name or skip_tag(name, tag, text):
            continue
        words = [str(word) for word in (tag.get("match") or []) if word]
        if min_word_len:
            words = [word for word in words if word.isascii() or len(word) >= min_word_len]
        if any(word_hit(word, text) for word in words):
            found.append(name)
    specific = []
    for name in found:
        if any(other != name and name in other for other in found):
            continue
        specific.append(name)
    return specific


def strip_noise(text: str, vocab: dict) -> str:
    for noise in vocab.get("noise") or []:
        noise = str(noise)
        if noise:
            text = text.replace(noise, " ")
    return text


def extract_tags(item: dict, vocab: dict | None = None) -> list[str]:
    vocab = vocab or load_vocab()
    title = str(item.get("title") or "")
    summary = plain_text(item.get("summary") or "")
    head = title if not summary or summary == title else f"{title} {summary[:240]}"
    excerpt = work_excerpt(item.get("detail") or "")
    head = strip_noise(head, vocab)
    excerpt = strip_noise(excerpt, vocab)
    found = match_vocab(head, vocab)
    for name in match_vocab(excerpt, vocab, min_word_len=3):
        if name not in found:
            found.append(name)
    specific = []
    for name in found:
        if any(other != name and name in other for other in found):
            continue
        specific.append(name)
    if specific:
        return specific
    phrase = clean_title(item.get("title") or "", vocab)
    if len(phrase) >= 4:
        return [phrase[:24]]
    return []


def classify(item: dict) -> str:
    return "、".join(extract_tags(item))


def is_demand_notice(item: dict) -> bool:
    title = str(item.get("title") or "")
    info = str(item.get("info_type") or item.get("informationTypeText") or "")
    blob = f"{title} {info}"
    drop = (
        "中标",
        "废标",
        "流标",
        "成交公告",
        "成交公示",
        "结果公示",
        "结果公告",
        "终止公告",
        "更正",
        "变更公告",
        "变更文件",
        "【已变更】",
        "答疑",
        "澄清",
    )
    if any(word in blob for word in drop):
        return False
    if info in ("招标/资审公告", "采购/资审公告", "招标公告", "采购公告"):
        return True
    if "招标公告" in title or "采购公告" in title:
        return True
    return False


def plain_text(value: str) -> str:
    text = value or ""
    for _ in range(4):
        text = html.unescape(text)
        if "<" not in text:
            break
        soup = BeautifulSoup(text, "html.parser")
        for node in soup(["script", "style"]):
            node.decompose()
        text = soup.get_text(" ", strip=True)
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def public_item(item: dict, vocab: dict) -> dict:
    detail = plain_text(item.get("detail") or "")
    summary = plain_text(item.get("summary") or "")
    if not detail:
        detail = summary or "公告没有写出具体采购或工作内容。"
    published = item_day(item)
    tagged = {
        "title": item.get("title") or "",
        "summary": summary,
        "detail": detail,
    }
    excerpt = work_excerpt(detail, 420) or detail[:420]
    row = {
        "title": tagged["title"],
        "url": item.get("url") or "",
        "region": item.get("region") or "",
        "business": item.get("business") or "",
        "published_at": published.isoformat() if published else str(item.get("published_at") or "")[:10],
        "detail": excerpt,
    }
    row["tags"] = extract_tags(tagged, vocab)
    return row


def load_items() -> tuple[dict, list[dict]]:
    data = json.loads(SRC.read_text(encoding="utf-8"))
    items = []
    seen = set()
    cutoff = datetime.now().date() - timedelta(days=MAX_AGE_DAYS - 1)
    for item in data.get("items") or []:
        url = item.get("url") or ""
        published = parse_date(item.get("published_at") or "")
        detail = (item.get("detail") or "").strip()
        if not url or url in seen or published is None or published < cutoff or not detail:
            continue
        if not is_demand_notice(item):
            continue
        seen.add(url)
        row = dict(item)
        row["published_date"] = published
        items.append(row)
    items.sort(key=lambda row: (row["published_date"], row.get("url") or ""), reverse=True)
    return data, items


def css() -> str:
    return """
    :root { --ink: #1b2430; --muted: #5d6b78; --line: #e4e0d8; --paper: #f6f3ee; --card: #fffdf9; --teal: #143f4c; --teal-2: #1f6a78; --hot: #c45c26; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: "Segoe UI", "Microsoft YaHei", sans-serif; background: var(--paper); color: var(--ink); }
    header { display: flex; justify-content: space-between; gap: 16px; align-items: flex-end; padding: 22px 28px 18px; border-bottom: 1px solid var(--line); background: rgba(255,253,249,.92); }
    header h1 { margin: 0; font-size: 28px; letter-spacing: .04em; }
    header p { margin: 6px 0 0; color: var(--muted); line-height: 1.6; }
    nav { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    nav a, .ghost, .primary { display: inline-flex; align-items: center; justify-content: center; min-height: 40px; padding: 0 14px; border-radius: 999px; text-decoration: none; font: inherit; cursor: pointer; }
    nav a, .ghost { color: var(--teal); background: #fff; border: 1px solid var(--line); }
    .primary { color: #fff; background: var(--teal); border: 1px solid var(--teal); }
    main { max-width: none; margin: 0; padding: 18px 24px 32px; }
    body.board { min-height: 100vh; }
    body.board main { max-width: none; min-height: calc(100vh - 92px); padding: 18px 24px 28px; }
    body.board:fullscreen, body.board:-webkit-full-screen { background: var(--paper); overflow: auto; }
    section { background: var(--card); border: 1px solid var(--line); border-radius: 18px; padding: 18px 20px; margin-bottom: 16px; }
    h2 { margin: 0 0 14px; font-size: 20px; }
    h3 { margin: 0 0 10px; font-size: 15px; }
    .kicker { margin: 0 0 6px; color: var(--teal-2); font-size: 13px; letter-spacing: .08em; }
    .kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }
    .kpis div, .rank div { background: #f3efe8; border-radius: 16px; padding: 14px 16px; }
    .kpis b, .rank b { display: block; font-size: 34px; line-height: 1.1; letter-spacing: -.03em; }
    .kpis span, .rank span { color: var(--muted); font-size: 13px; }
    .board-grid { display: grid; grid-template-columns: 1.15fr .85fr; gap: 16px; }
    .board-actions { display: flex; flex-wrap: wrap; gap: 10px; margin: 4px 0 16px; }
    .cloud { position: relative; min-height: 520px; overflow: hidden; }
    .cloud-word { position: absolute; left: 0; top: 0; line-height: 1; font-weight: 700; letter-spacing: .01em; white-space: nowrap; cursor: default; }
    .cloud-tip { display: none; position: fixed; z-index: 40; padding: 6px 10px; border-radius: 8px; background: #143f4c; color: #fff; font-size: 13px; line-height: 1.4; pointer-events: none; box-shadow: 0 8px 20px rgba(20,63,76,.18); white-space: nowrap; }
    .rank { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
    .rank span { display: block; margin-top: 6px; line-height: 1.45; }
    .rank div:first-child { background: #143f4c; color: #fff; }
    .rank div:first-child span { color: #d5e6ea; }
    .region-tags { display: grid; gap: 10px; }
    .china-map-block { display: grid; gap: 10px; }
    .china-map-wrap { position: relative; }
    .china-map { width: 100%; height: min(78vh, 860px); min-height: 680px; background: #f7f4ef; border-radius: 16px; }
    .map-zoom { position: absolute; right: 12px; top: 12px; display: grid; gap: 6px; z-index: 2; }
    .map-zoom button { width: 36px; height: 36px; border: 1px solid var(--line); border-radius: 10px; background: var(--card); color: var(--teal); font: inherit; font-size: 22px; line-height: 1; cursor: pointer; }
    .map-status { margin: 0; color: var(--muted); font-size: 13px; }
    .region-picks { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .china-map-block .region-picks button.pick { flex-direction: row; gap: 6px; min-height: 32px; width: auto; padding: 0 12px; border-radius: 999px; font-size: 13px; }
    .china-map-block .region-picks button.pick b { font-size: 14px; }
    button.pick { appearance: none; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; min-height: 88px; background: #fff; border: 1px solid var(--line); border-radius: 18px; padding: 16px 12px; cursor: pointer; color: inherit; font: inherit; font-size: 22px; }
    button.pick b { font-size: 32px; line-height: 1; }
    button.pick:hover { border-color: var(--teal-2); }
    button.pick.on { background: var(--teal); border-color: var(--teal); color: #fff; }
    .entry[hidden] { display: none !important; }
    table { width: 100%; border-collapse: collapse; table-layout: fixed; }
    th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--line); vertical-align: top; word-break: break-word; }
    th:nth-child(1), td:nth-child(1) { width: 54%; }
    th:nth-child(2), td:nth-child(2) { width: 14%; }
    th:nth-child(3), td:nth-child(3) { width: 22%; }
    th:nth-child(4), td:nth-child(4) { width: 10%; }
    table.notice-list { width: 100%; }
    table.notice-list th:nth-child(1), table.notice-list td.title-cell { width: 46%; }
    table.notice-list th:nth-child(2), table.notice-list tr.entry:not(.work-row) td:nth-child(2) { width: 12%; }
    table.notice-list th:nth-child(3), table.notice-list tr.entry:not(.work-row) td:nth-child(3) { width: 32%; }
    table.notice-list th:nth-child(4), table.notice-list tr.entry:not(.work-row) td:nth-child(4) { width: 10%; white-space: nowrap; }
    table.notice-list a { color: var(--teal); text-decoration: none; }
    table.notice-list a:hover { text-decoration: underline; }
    table.notice-list tr.entry td { border-bottom: 0; padding-bottom: 4px; }
    table.notice-list tr.work-row td { width: 100%; padding-top: 0; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
    table.notice-list tr.work-row .work { width: 100%; margin: 0; }
    table.history th:nth-child(1), table.history td:nth-child(1) { width: 24%; }
    table.history th:nth-child(2), table.history td:nth-child(2) { width: 36%; }
    table.history th:nth-child(3), table.history td:nth-child(3) { width: 16%; }
    table.history th:nth-child(4), table.history td:nth-child(4) { width: 24%; }
    table.history a { color: var(--teal); }
    a.card { display: block; background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 14px 16px; margin-bottom: 10px; color: inherit; text-decoration: none; }
    a.card:hover { border-color: var(--teal); }
    a.card h3 { margin: 0 0 6px; color: var(--teal); }
    .meta, .orig, .note { color: var(--muted); font-size: 13px; }
    .label { color: var(--teal); font-size: 13px; font-weight: bold; }
    section p { margin: 0 0 10px; line-height: 1.75; }
    a.card p { margin: 0 0 8px; line-height: 1.7; }
    td .work, .work { margin: 8px 0 0; line-height: 1.75; color: var(--ink); }
    .go { color: var(--teal-2); font-size: 13px; }
    .pill { display: inline-block; border-radius: 999px; padding: 2px 8px; background: #f3efe8; font-size: 12px; }
    .item-tags { display: flex; flex-wrap: wrap; gap: 6px; }
    .item-tags span { display: inline-block; border-radius: 999px; padding: 2px 8px; background: #f3efe8; color: var(--teal); font-size: 12px; }
    .lazy-sentinel { height: 1px; }
    @media (max-width: 860px) {
      header { flex-direction: column; align-items: flex-start; padding: 18px 16px; }
      body.board main, main { padding: 16px; }
      .kpis, .board-grid, .rank { grid-template-columns: 1fr 1fr; }
      .cloud { min-height: 420px; }
    }
    @media (max-width: 860px) {
      table.notice-list, table.notice-list thead, table.notice-list tbody, table.notice-list tr, table.notice-list td { display: block; width: 100%; }
      table.notice-list thead { display: none; }
      table.notice-list tr.entry:not(.work-row) { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 6px 12px; padding-top: 12px; align-items: start; }
      table.notice-list tr.entry:not(.work-row) td, table.notice-list tr.entry:not(.work-row) td:nth-child(2), table.notice-list tr.entry:not(.work-row) td:nth-child(3), table.notice-list tr.entry:not(.work-row) td:nth-child(4), table.notice-list td.title-cell { width: auto; padding: 0; border: 0; }
      table.notice-list td.title-cell { grid-column: 1 / -1; width: 100%; }
      table.notice-list tr.entry:not(.work-row) td:nth-child(2), table.notice-list tr.entry:not(.work-row) td:nth-child(4) { white-space: nowrap; word-break: keep-all; }
      table.notice-list tr.entry:not(.work-row) td:nth-child(3) { word-break: normal; }
      table.notice-list tr.entry:not(.work-row) td:nth-child(4) { text-align: right; }
      table.notice-list tr.work-row td { padding: 6px 0 12px; }
    }
    @media (max-width: 560px) {
      .kpis, .board-grid, .rank { grid-template-columns: 1fr; }
      .china-map { height: 460px; min-height: 460px; }
    }
    """


def asset_prefix(home_href: str) -> str:
    return "../../assets/" if home_href.startswith("../") else "assets/"


def data_prefix(home_href: str) -> str:
    return "../../data/" if home_href.startswith("../") else "data/"


def page(
    title: str,
    body_attrs: str,
    home_href: str,
    layout: str = "page",
    extra_nav: str = "",
) -> str:
    board = " board" if layout == "board" else ""
    prefix = asset_prefix(home_href)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <style>{css()}</style>
</head>
<body class="{board.strip()}">
  <header>
    <div>
      <h1>国内企业热门需求</h1>
    </div>
    <nav>
      <a href="{NAV_HREF}">导航</a>
      <a href="{html.escape(home_href)}">全部周次</a>
      {extra_nav}
    </nav>
  </header>
  <main {body_attrs}></main>
  <script src="{html.escape(prefix)}demand-board.js?v=20270102d"></script>
</body>
</html>
"""


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_week_json(year: int, week: int, items: list[dict], scanned_at: str, vocab: dict) -> Path:
    start, end = week_range(year, week)
    items = with_published_date(items)
    week_items = [item for item in items if start <= item["published_date"] <= end]
    payload = {
        "year": year,
        "week": week,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "scanned_at": scanned_at,
        "total": len(week_items),
        "items": [public_item(item, vocab) for item in week_items],
    }
    path = week_json_path(year, week)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    write_week_stats(year, week, payload["items"], scanned_at, vocab, start, end)
    write_grouped_parts(week_parts_dir(year, week), payload["items"], allowed_tags(vocab))
    return path


def write_week_stats(
    year: int,
    week: int,
    items: list[dict],
    scanned_at: str,
    vocab: dict,
    start: date,
    end: date,
) -> Path:
    allowed = allowed_tags(vocab)
    regions = Counter(item.get("region") or "未写地区" for item in items)
    by_region = {}
    for name, rows in region_groups(items).items():
        by_region[name] = {"total": len(rows), "tags": tag_rows(rows, allowed)}
    payload = {
        "year": year,
        "week": week,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "scanned_at": scanned_at,
        "total": len(items),
        "construction": sum(1 for item in items if "工程" in (item.get("business") or "")),
        "procurement": sum(1 for item in items if "采购" in (item.get("business") or "")),
        "tags": tag_rows(items, allowed),
        "regions": dict(regions),
        "by_region": by_region,
    }
    path = week_stats_path(year, week)
    write_compact(path, payload)
    return path


def write_daily_json(day: date, items: list[dict], scanned_at: str, vocab: dict) -> Path:
    year, week = iso_week(day)
    items = with_published_date(items)
    day_items = [public_item(item, vocab) for item in items if item["published_date"] == day]
    allowed = allowed_tags(vocab)
    tags = Counter()
    regions = Counter()
    business = Counter()
    for item in day_items:
        for tag in item.get("tags") or []:
            if tag in allowed:
                tags[tag] += 1
        regions[item.get("region") or "未写地区"] += 1
        business[item.get("business") or ""] += 1
    by_region = {}
    for name, rows in region_groups(day_items).items():
        by_region[name] = {"total": len(rows), "tags": tag_rows(rows, allowed)}
    payload = {
        "date": day.isoformat(),
        "year": year,
        "week": week,
        "scanned_at": scanned_at,
        "total": len(day_items),
        "tags": dict(tags),
        "tag_rows": tag_rows(day_items, allowed),
        "regions": dict(regions),
        "by_region": by_region,
        "business": dict(business),
        "week_file": f"../weeks/{week_json_name(year, week)}",
        "parts": f"{day.isoformat()}/",
    }
    path = DAILY_DIR / f"{day.isoformat()}.json"
    write_json(path, payload)
    write_grouped_parts(daily_parts_dir(day), day_items, allowed)
    return path


def write_daily_page(day: date) -> Path:
    year, week = iso_week(day)
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day.isoformat()}.html"
    prev = day - timedelta(days=1)
    prev_attr = ""
    if (DAILY_DIR / f"{prev.isoformat()}.json").exists():
        prev_attr = f' data-prev-daily="{data_prefix("../../index.html")}daily/{prev.isoformat()}.json"'
    attrs = (
        f'data-page="daily" data-date="{day.isoformat()}" '
        f'data-daily="{data_prefix("../../index.html")}daily/{day.isoformat()}.json"'
        f"{prev_attr} "
        f'data-parts="{data_prefix("../../index.html")}daily/{day.isoformat()}/" '
        f'data-geo="{asset_prefix("../../index.html")}china.json" '
        f'data-assets="{asset_prefix("../../index.html")}"'
    )
    path.write_text(
        page(
            f"{year}年第{week}周 · {day.month}月{day.day}日需求日报",
            attrs,
            "../../index.html",
            extra_nav='<a href="index.html">本周看板</a>',
        ),
        encoding="utf-8",
    )
    return path


def write_week_index(year: int, week: int, today: date) -> Path:
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    start, end = week_range(year, week)
    finished = today >= end
    prev_year, prev_week = iso_week(start - timedelta(days=1))
    prev_attr = ""
    if week_stats_path(prev_year, prev_week).exists():
        prev_attr = f' data-prev-stats="{data_prefix("../../index.html")}weeks/{week_stats_name(prev_year, prev_week)}"'
    attrs = (
        f'data-page="board" data-finished="{str(finished).lower()}" '
        f'data-stats="{data_prefix("../../index.html")}weeks/{week_stats_name(year, week)}"'
        f"{prev_attr} "
        f'data-geo="{asset_prefix("../../index.html")}china.json" '
        f'data-assets="{asset_prefix("../../index.html")}"'
    )
    path = folder / "index.html"
    path.write_text(
        page(f"{year}年第{week}周数据看板", attrs, "../../index.html", layout="board"),
        encoding="utf-8",
    )
    return path


def write_week_detail(year: int, week: int) -> Path:
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    attrs = (
        f'data-page="detail" '
        f'data-stats="{data_prefix("../../index.html")}weeks/{week_stats_name(year, week)}" '
        f'data-parts="{data_prefix("../../index.html")}weeks/{year}-W{week:02d}/" '
        f'data-geo="{asset_prefix("../../index.html")}china.json" '
        f'data-assets="{asset_prefix("../../index.html")}"'
    )
    path = folder / "详情.html"
    path.write_text(
        page(
            f"{year}年第{week}周需求详情",
            attrs,
            "../../index.html",
            extra_nav='<a href="index.html">本周看板</a>',
        ),
        encoding="utf-8",
    )
    return path


def write_week_summary(year: int, week: int, today: date) -> Path | None:
    start, end = week_range(year, week)
    if today < end:
        return None
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "周总结.html"
    path.write_text(write_week_index_html(year, week, today, summary=True), encoding="utf-8")
    return path


def write_week_index_html(year: int, week: int, today: date, summary: bool = False) -> str:
    start, end = week_range(year, week)
    finished = today >= end or summary
    prev_year, prev_week = iso_week(start - timedelta(days=1))
    prev_attr = ""
    if week_stats_path(prev_year, prev_week).exists():
        prev_attr = f' data-prev-stats="{data_prefix("../../index.html")}weeks/{week_stats_name(prev_year, prev_week)}"'
    attrs = (
        f'data-page="board" data-finished="{str(finished).lower()}" '
        f'data-stats="{data_prefix("../../index.html")}weeks/{week_stats_name(year, week)}"'
        f"{prev_attr} "
        f'data-geo="{asset_prefix("../../index.html")}china.json" '
        f'data-assets="{asset_prefix("../../index.html")}"'
    )
    title = f"{year}年第{week}周周总结" if summary else f"{year}年第{week}周数据看板"
    return page(title, attrs, "../../index.html", layout="board")


def write_home(today: date) -> Path:
    attrs = (
        f'data-page="home" data-index="{data_prefix("index.html")}index.json" '
        f'data-today="{today.isoformat()}"'
    )
    path = BOARD / "index.html"
    path.write_text(page("国内企业热门需求", attrs, "index.html"), encoding="utf-8")
    return path


def write_index_json(items: list[dict], today: date, scanned_at: str) -> Path:
    items = with_published_date(items)
    weeks = sorted({iso_week(item["published_date"]) for item in items} | {iso_week(today)}, reverse=True)
    rows = []
    for year, week in weeks:
        start, end = week_range(year, week)
        count = sum(1 for item in items if start <= item["published_date"] <= end)
        summary = week_dir(year, week) / "周总结.html"
        status = "已出周总结" if summary.exists() else ("本周进行中" if start <= today <= end else "待出周总结")
        rows.append(
            {
                "year": year,
                "week": week,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "count": count,
                "status": status,
                "href": f"{year}/第{week:02d}周/index.html",
                "file": f"data/weeks/{week_json_name(year, week)}",
            }
        )
    year, week = iso_week(today)
    payload = {
        "title": "国内企业热门需求",
        "today": today.isoformat(),
        "scanned_at": scanned_at,
        "latest_daily": f"{year}/第{week:02d}周/{today.isoformat()}.html",
        "latest_board": f"{year}/第{week:02d}周/index.html",
        "weeks": rows,
    }
    write_json(INDEX_FILE, payload)
    return INDEX_FILE


def publish_board(items: list[dict], today: date, scanned_at: str) -> Path:
    vocab = load_vocab()
    items = with_published_date(items)
    cutoff = today - timedelta(days=MAX_AGE_DAYS - 1)
    weeks = sorted(
        week
        for week in ({iso_week(item["published_date"]) for item in items} | {iso_week(today)})
        if week_range(*week)[1] >= cutoff
    )
    BOARD.mkdir(parents=True, exist_ok=True)
    WEEKS_DIR.mkdir(parents=True, exist_ok=True)
    for year, week in weeks:
        write_week_json(year, week, items, scanned_at, vocab)
        start, end = week_range(year, week)
        day = max(start, cutoff)
        last = min(end, today)
        while day <= last:
            write_daily_json(day, items, scanned_at, vocab)
            write_daily_page(day)
            day += timedelta(days=1)
        write_week_summary(year, week, today)
        write_week_index(year, week, today)
        write_week_detail(year, week)
    write_index_json(items, today, scanned_at)
    home = write_home(today)
    (BOARD / ".nojekyll").write_text("", encoding="utf-8")
    return home


def main() -> None:
    data, items = load_items()
    today = datetime.now().date()
    scanned_at = data.get("scanned_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    home = publish_board(items, today, scanned_at)
    print(home)
    if today.isocalendar().weekday != 7:
        print("current weekly summary waits until Sunday")
    print("published", len(items))


if __name__ == "__main__":
    main()
