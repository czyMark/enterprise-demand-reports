# -*- coding: utf-8 -*-
"""Publish daily enterprise demand results and Sunday weekly boards by ISO week."""
from __future__ import annotations

import html
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT
SRC = ROOT / "data" / "notices.json"
MAX_AGE_DAYS = 14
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
WEEKDAYS = "一二三四五六日"
CATEGORIES = (
    ("信息化与软件", ("信息化", "软件", "信息系统", "数字化", "智慧城市", "信创", "大数据", "网络安全", "小程序", "运维服务")),
    ("医疗与康养", ("医院", "医疗", "卫生院", "药品", "耗材", "康养", "疾控", "诊所", "中医", "护理")),
    ("教育与培训", ("学校", "教育", "教学", "大学", "学院", "幼儿园", "培训", "教材")),
    ("市政与交通", ("道路", "公路", "桥梁", "隧道", "轨道", "交通", "市政", "管网", "排水", "供水", "燃气")),
    ("房建与园区", ("住宅", "小区", "厂房", "园区", "装修", "修缮", "建筑工程", "施工总承包", "EPC", "公租房", "保障房", "安置房", "办公楼", "综合楼")),
    ("水利与环保", ("水利", "河道", "堤防", "水库", "环保", "污水", "垃圾", "生态", "大气", "土壤", "农田", "耕地", "灌溉")),
    ("能源与电力", ("电力", "电网", "光伏", "风电", "能源", "充电", "变电", "锅炉", "供热")),
    ("设备与货物", ("设备采购", "货物", "采购及安装", "仪器", "车辆", "家具", "物资")),
    ("物业后勤与服务", ("物业", "保洁", "食堂", "安保", "后勤", "运营服务", "劳务", "配送")),
    ("勘察设计与咨询", ("勘察", "设计", "监理", "咨询", "造价", "测绘", "检测", "评估", "可研")),
)


def parse_date(value: str):
    text = (value or "").strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def iso_week(day: date) -> tuple[int, int]:
    info = day.isocalendar()
    return info.year, info.week


def week_range(year: int, week: int) -> tuple[date, date]:
    start = date.fromisocalendar(year, week, 1)
    return start, start + timedelta(days=6)


def week_dir(year: int, week: int) -> Path:
    return BOARD / str(year) / f"第{week:02d}周"


CLASSIFY_NOISE = (
    "成交通知书",
    "中标通知书",
    "市政务",
    "房屋建筑和市政基础设施",
    "市政公用工程施工总承包",
    "市政基础设施工程施工",
    "工程设计市政行业",
    "市政行业",
    "市政公用工程专业",
)


def _match_category(text: str) -> str:
    for name, words in CATEGORIES:
        if any(word in text for word in words):
            return name
    return ""


def classify(item: dict) -> str:
    title = str(item.get("title") or "")
    hit = _match_category(title)
    if hit:
        return hit
    text = " ".join(
        str(item.get(key) or "")
        for key in ("summary", "detail", "business", "info_type")
    )
    for noise in CLASSIFY_NOISE:
        text = text.replace(noise, " ")
    body_skip = {"施工总承包", "EPC", "建筑工程"}
    for name, words in CATEGORIES:
        if name == "勘察设计与咨询":
            continue
        if any(word in text for word in words if word not in body_skip):
            return name
    return "其他"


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
        seen.add(url)
        row = dict(item)
        row["published_date"] = published
        row["category"] = classify(row)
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
    main { max-width: 1120px; margin: 0 auto; padding: 22px 20px 40px; }
    body.board { min-height: 100vh; }
    body.board main { max-width: none; min-height: calc(100vh - 92px); padding: 20px 28px 28px; }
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
    .bars { display: grid; gap: 10px; }
    .bar-row { display: grid; grid-template-columns: 8.5em 1fr 6.5em; gap: 10px; align-items: center; }
    .bar { background: #ece7df; border-radius: 999px; height: 10px; overflow: hidden; }
    .bar i { display: block; height: 100%; background: var(--teal); border-radius: 999px; }
    .rank { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
    .rank span { display: block; margin-top: 6px; line-height: 1.45; }
    .rank div:first-child { background: #143f4c; color: #fff; }
    .rank div:first-child span { color: #d5e6ea; }
    .region-tags { display: grid; gap: 12px; }
    .region-tags .all-tag { display: grid; }
    .region-tags .sub-tags { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; }
    .china-map-block { display: grid; gap: 12px; }
    .china-map { width: 100%; height: 560px; background: #f7f4ef; border-radius: 16px; }
    .map-status { margin: 0; color: var(--muted); }
    .china-map-block .all-tag { display: flex; justify-content: flex-start; }
    .china-map-block .all-tag button.pick { flex-direction: row; gap: 8px; min-height: 40px; width: auto; padding: 0 16px; border-radius: 999px; font-size: 15px; }
    .china-map-block .all-tag button.pick b { font-size: 18px; }
    .china-map-block .sub-tags button.pick { min-height: 56px; font-size: 16px; padding: 10px 12px; }
    .china-map-block .sub-tags button.pick b { font-size: 22px; }
    button.pick { appearance: none; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; min-height: 88px; background: #fff; border: 1px solid var(--line); border-radius: 18px; padding: 16px 12px; cursor: pointer; color: inherit; font: inherit; font-size: 22px; }
    button.pick b { font-size: 32px; line-height: 1; }
    button.pick:hover { border-color: var(--teal-2); }
    button.pick.on { background: var(--teal); border-color: var(--teal); color: #fff; }
    .entry[hidden] { display: none; }
    table { width: 100%; border-collapse: collapse; table-layout: fixed; }
    th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--line); vertical-align: top; word-break: break-word; }
    th:nth-child(1), td:nth-child(1) { width: 62%; }
    th:nth-child(2), td:nth-child(2) { width: 16%; }
    th:nth-child(3), td:nth-child(3) { width: 12%; }
    th:nth-child(4), td:nth-child(4) { width: 10%; }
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
    .pending { color: #8a5a00; }
    .pill { display: inline-block; border-radius: 999px; padding: 2px 8px; background: #f3efe8; font-size: 12px; }
    @media (max-width: 860px) {
      header { flex-direction: column; align-items: flex-start; padding: 18px 16px; }
      body.board main, main { padding: 16px; }
      .kpis, .board-grid, .rank { grid-template-columns: 1fr 1fr; }
      .bar-row { grid-template-columns: 7em 1fr 5.5em; }
    }
    @media (max-width: 560px) {
      .kpis, .board-grid, .rank { grid-template-columns: 1fr; }
      .china-map { height: 380px; }
    }
    """


def asset_prefix(home_href: str) -> str:
    return "../../assets/" if home_href.startswith("../") else "assets/"


def page(
    title: str,
    subtitle: str,
    body: str,
    home_href: str,
    layout: str = "page",
    extra_nav: str = "",
    with_map: bool = False,
) -> str:
    board = " board" if layout == "board" else ""
    prefix = asset_prefix(home_href)
    map_scripts = ""
    if with_map:
        map_scripts = (
            f'<script src="{html.escape(prefix)}echarts.min.js"></script>\n'
            f'  <script src="{html.escape(prefix)}china-map.js"></script>'
        )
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
      {f"<p>{subtitle}</p>" if subtitle else ""}
    </div>
    <nav>
      <a href="{NAV_HREF}">导航</a>
      <a href="{html.escape(home_href)}">全部周次</a>
      {extra_nav}
    </nav>
  </header>
  <main>{body}</main>
  <script>
    (function () {{
      var full = document.querySelector("[data-fullscreen]");
      if (full) {{
        full.addEventListener("click", function () {{
          var node = document.documentElement;
          if (!document.fullscreenElement) {{
            if (node.requestFullscreen) node.requestFullscreen();
          }} else if (document.exitFullscreen) {{
            document.exitFullscreen();
          }}
        }});
      }}
      var root = document.querySelector("[data-filters]");
      if (!root) return;
      var selected = "all";
      function match(el) {{
        if (selected === "all") return true;
        return el.dataset.region === selected;
      }}
      function paint() {{
        root.querySelectorAll("button.pick").forEach(function (node) {{
          node.classList.toggle("on", node.dataset.value === selected);
        }});
        if (window.paintChinaMap) window.paintChinaMap(selected);
      }}
      function apply() {{
        document.querySelectorAll(".entry").forEach(function (el) {{
          el.hidden = !match(el);
        }});
        document.querySelectorAll("[data-list]").forEach(function (box) {{
          var shown = box.querySelector(".entry:not([hidden])");
          var note = box.querySelector(".empty-filter");
          if (!shown && box.querySelector(".entry")) {{
            if (!note) {{
              note = document.createElement("p");
              note.className = "note empty-filter";
              note.textContent = "这个条件下没有条目。";
              box.appendChild(note);
            }}
            note.hidden = false;
          }} else if (note) {{
            note.hidden = true;
          }}
        }});
        paint();
      }}
      window.selectDemandRegion = function (value) {{
        selected = value || "all";
        apply();
      }};
      root.addEventListener("click", function (event) {{
        var button = event.target.closest("button.pick");
        if (!button) return;
        if (root.hasAttribute("data-china-map")) return;
        selected = button.dataset.value || "all";
        apply();
      }});
      apply();
    }})();
  </script>
  {map_scripts}
</body>
</html>
"""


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


def work_html(item: dict, limit: int = 420) -> str:
    text = plain_text(item.get("detail") or item.get("summary") or "")
    if not text:
        return "公告没有写出具体采购或工作内容。"
    if len(text) > limit:
        text = text[:limit].rstrip() + "……"
    return html.escape(text).replace("\n", "<br>")


def entry_attrs(item: dict) -> str:
    return (
        f'data-region="{html.escape(item.get("region") or "", quote=True)}" '
        f'data-category="{html.escape(item.get("category") or "", quote=True)}" '
        f'data-business="{html.escape(item.get("business") or "", quote=True)}"'
    )


def compact_table(items: list[dict]) -> str:
    lines = ["<table><tr><th>标题与采购或工作内容</th><th>地区</th><th>方向</th><th>日期</th></tr>"]
    for item in items:
        title = html.escape(item.get("title") or "")
        url = html.escape(item.get("url") or "#")
        region = html.escape(item.get("region") or "")
        category = html.escape(item.get("category") or "")
        published = html.escape(item.get("published_at") or "")
        lines.append(
            f'<tr class="entry" {entry_attrs(item)}>'
            f'<td><a href="{url}" target="_blank" rel="noreferrer">{title}</a>'
            f'<p class="work">{work_html(item)}</p></td>'
            f"<td>{region}</td><td>{category}</td><td>{published}</td></tr>"
        )
    lines.append("</table>")
    return "".join(lines)


def item_card(item: dict) -> str:
    title = html.escape(item.get("title") or "")
    url = html.escape(item.get("url") or "#")
    meta = "　".join(
        part
        for part in (
            item.get("region") or "",
            item.get("business") or "",
            item.get("category") or "",
            f"发布 {item.get('published_at') or ''}",
        )
        if part
    )
    return f"""
    <a class="card entry" {entry_attrs(item)} href="{url}" target="_blank" rel="noreferrer">
      <h3>{title}</h3>
      <p class="meta">{html.escape(meta)}</p>
      <p class="label">采购或工作内容</p>
      <p>{work_html(item)}</p>
      <span class="go">打开原公告</span>
    </a>
    """


def pick_button(value: str, count: int, label: str, selected: bool = False) -> str:
    state = " on" if selected else ""
    return (
        f'<button type="button" class="pick{state}" data-value="{html.escape(value, quote=True)}">'
        f"<b>{count}</b><span>{html.escape(label)}</span></button>"
    )


def region_tags(items: list[dict]) -> list[tuple[str, int]]:
    counts = Counter(item.get("region") or "未写地区" for item in items)
    return [(name, count) for name, count in counts.most_common() if name]


def map_region_name(region: str) -> str:
    return MAP_NAMES.get(region or "", "")


def stats_block(
    items: list[dict],
    geo_href: str,
    mode: str = "filter",
    detail_href: str = "",
) -> str:
    counts = Counter(item.get("region") or "未写地区" for item in items)
    extras = [(name, count) for name, count in counts.most_common() if name and not map_region_name(name)]
    extra_html = ""
    if extras:
        buttons = "".join(pick_button(name, count, name) for name, count in extras)
        extra_html = f'<div class="sub-tags">{buttons}</div>'
    payload = json.dumps(dict(counts), ensure_ascii=False)
    detail_attr = f' data-detail-href="{html.escape(detail_href, quote=True)}"' if detail_href else ""
    return f"""
    <div class="china-map-block region-tags" data-filters data-china-map data-map-mode="{html.escape(mode, quote=True)}" data-geo="{html.escape(geo_href, quote=True)}"{detail_attr}>
      <div class="all-tag">{pick_button("all", len(items), "全部", True)}</div>
      <div class="china-map" role="img" aria-label="中国地图，颜色表示各地区需求个数"></div>
      <p class="map-status" data-map-status>当前：全部 {len(items)}</p>
      {extra_html}
      <script type="application/json" id="region-counts">{payload}</script>
    </div>
    """


def pct(count: int, total: int) -> str:
    if not total:
        return "0%"
    return f"{count / total * 100:.1f}%"


def category_counts(items: list[dict]) -> Counter:
    return Counter(item.get("category") or "其他" for item in items)


def daily_summary(day_items: list[dict], prev_items: list[dict]) -> str:
    if not day_items:
        return "今天没有收到带日期、并且能看到正文的公开需求公告。"
    tops = category_counts(day_items).most_common(3)
    lead = "、".join(f"{name} {count} 条" for name, count in tops)
    regions = Counter(item.get("region") or "" for item in day_items).most_common(3)
    region_text = "、".join(name for name, _ in regions if name)
    text = f"今天收到 {len(day_items)} 条公开需求。方向上比较集中的是：{lead}。"
    if region_text:
        text += f"地区上比较多的是：{region_text}。"
    if prev_items:
        prev_top = [name for name, _ in category_counts(prev_items).most_common(3)]
        curr_top = [name for name, _ in tops]
        kept = [name for name in prev_top if name in curr_top]
        new = [name for name in curr_top if name not in prev_top]
        if kept:
            text += "和上一天相比，仍在前排的方向有：" + "、".join(kept) + "。"
        if new:
            text += "今天新进入前排的方向有：" + "、".join(new) + "。"
        if not kept and not new:
            text += "今天的前排方向和上一天接近。"
    else:
        text += "上一天还没有可对比的存档，这里只记今天已经看到的方向。"
    text += "把每天的方向连着看，可以看出需求可能往哪些方向走。"
    return text


def featured(items: list[dict], limit: int = 12) -> list[dict]:
    ranked = sorted(items, key=lambda item: item.get("published_at") or "", reverse=True)
    return ranked[:limit]


def write_daily(day: date, items: list[dict], scanned_at: str) -> Path:
    year, week = iso_week(day)
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    day_items = [item for item in items if item["published_date"] == day]
    prev_items = [item for item in items if item["published_date"] == day - timedelta(days=1)]
    start, end = week_range(year, week)
    title = f"{year}年第{week}周 · {day.month}月{day.day}日需求日报"
    subtitle = (
        f"星期{WEEKDAYS[day.weekday()]}　本周 {start.isoformat()} 至 {end.isoformat()}　"
        f"扫描时间 {html.escape(scanned_at)}"
    )
    picks = featured(day_items)
    body = f"""
    <section>
      <p class="kicker">{year}年第{week}周 · {day.month}月{day.day}日</p>
      <h2>今日总结</h2>
      <p>{html.escape(daily_summary(day_items, prev_items))}</p>
      {stats_block(day_items, "../../assets/china.json")}
    </section>
    <section data-list>
      <h2>今日值得看的需求</h2>
      {''.join(item_card(item) for item in picks) if picks else '<p>今天没有可单列的需求。</p>'}
    </section>
    <section data-list>
      <h2>今日全部条目</h2>
      {compact_table(day_items) if day_items else '<p>今天没有收到带日期的公开需求。</p>'}
    </section>
    """
    path = folder / f"{day.isoformat()}.html"
    path.write_text(
        page(title, subtitle, body, "../../index.html", extra_nav='<a href="index.html">本周看板</a>', with_map=True),
        encoding="utf-8",
    )
    (BOARD / "data" / "daily").mkdir(parents=True, exist_ok=True)
    payload = {
        "date": day.isoformat(),
        "year": year,
        "week": week,
        "scanned_at": scanned_at,
        "total": len(day_items),
        "categories": dict(Counter(item["category"] for item in day_items)),
        "regions": dict(Counter(item.get("region") or "" for item in day_items)),
        "business": dict(Counter(item.get("business") or "" for item in day_items)),
    }
    (BOARD / "data" / "daily" / f"{day.isoformat()}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def previous_week(items: list[dict], start: date, today: date) -> tuple[date, date, list[dict], bool]:
    prev_start, prev_end = week_range(*iso_week(start - timedelta(days=1)))
    prev_items = [item for item in items if prev_start <= item["published_date"] <= prev_end]
    cutoff = today - timedelta(days=MAX_AGE_DAYS - 1)
    have_days = {item["published_date"] for item in prev_items}
    needed = [prev_start + timedelta(days=offset) for offset in range(7)]
    complete = (
        bool(prev_items)
        and prev_end < start
        and all(day >= cutoff for day in needed)
        and all(day in have_days for day in needed)
    )
    return prev_start, prev_end, prev_items, complete


def direction_bars(items: list[dict]) -> str:
    total = len(items)
    if not total:
        return "<p>这一周还没有带日期的公开需求。</p>"
    rows = []
    top = max(count for _, count in category_counts(items).most_common()) or 1
    for name, count in category_counts(items).most_common():
        width = max(4, round(count / top * 100))
        rows.append(
            "<div class=\"bar-row\">"
            f"<span>{html.escape(name)}</span>"
            f"<div class=\"bar\"><i style=\"width:{width}%\"></i></div>"
            f"<span>{count}　{pct(count, total)}</span>"
            "</div>"
        )
    return f'<div class="bars">{"".join(rows)}</div>'


def hot_cards(items: list[dict]) -> str:
    total = len(items)
    tops = category_counts(items).most_common(3)
    if not tops:
        return "<p>还没有可判断的热门方向。</p>"
    cards = []
    for index, (name, count) in enumerate(tops, start=1):
        cards.append(
            f"<div><b>{count}</b><span>第{index}　{html.escape(name)}</span><span>{pct(count, total)}</span></div>"
        )
    return f'<div class="rank">{"".join(cards)}</div>'


def heat_status(prev_count: int, curr_count: int, prev_share: float, curr_share: float, prev_rank: int, curr_rank: int) -> str:
    if prev_count and not curr_count:
        return "本周未见"
    if curr_count and not prev_count:
        return "本周新出现"
    if prev_rank <= 3 and curr_rank <= 3:
        if curr_share - prev_share > 0.03:
            return "继续，占比上升"
        if prev_share - curr_share > 0.03:
            return "继续，占比下降"
        return "继续"
    if curr_share - prev_share > 0.03:
        return "占比上升"
    if prev_share - curr_share > 0.03:
        return "占比下降"
    return "占比接近"


def continuity_table(curr_items: list[dict], prev_items: list[dict]) -> str:
    curr = category_counts(curr_items)
    prev = category_counts(prev_items)
    curr_total = len(curr_items)
    prev_total = len(prev_items)
    curr_rank = {name: index for index, (name, _) in enumerate(curr.most_common(), start=1)}
    prev_rank = {name: index for index, (name, _) in enumerate(prev.most_common(), start=1)}
    names = [name for name, _ in prev.most_common()]
    for name, _ in curr.most_common():
        if name not in names:
            names.append(name)
    rows = ["<table><tr><th>方向</th><th>上周</th><th>本周</th><th>热度</th></tr>"]
    for name in names:
        prev_count = prev.get(name, 0)
        curr_count = curr.get(name, 0)
        prev_share = prev_count / prev_total if prev_total else 0
        curr_share = curr_count / curr_total if curr_total else 0
        status = heat_status(
            prev_count,
            curr_count,
            prev_share,
            curr_share,
            prev_rank.get(name, 99),
            curr_rank.get(name, 99),
        )
        rows.append(
            "<tr>"
            f"<td>{html.escape(name)}</td>"
            f"<td>{prev_count}　{pct(prev_count, prev_total)}</td>"
            f"<td>{curr_count}　{pct(curr_count, curr_total)}</td>"
            f'<td><span class="pill">{html.escape(status)}</span></td>'
            "</tr>"
        )
    rows.append("</table>")
    return "".join(rows)


def heat_conclusion(curr_items: list[dict], prev_items: list[dict], complete: bool) -> str:
    if not complete:
        return "上周还没有完整存档，这里只看已经采到的方向，不判断上周热度是否继续。"
    prev_top = [name for name, _ in category_counts(prev_items).most_common(3)]
    curr_top = [name for name, _ in category_counts(curr_items).most_common(3)]
    if not prev_top or not curr_top:
        return "这一周还没有足够的方向可以和上周对比。"
    kept = [name for name in prev_top if name in curr_top]
    if prev_top[0] == curr_top[0]:
        lead = f"上周最热的是「{prev_top[0]}」，本周仍是第一，这个方向的热度在继续。"
    elif prev_top[0] in curr_top:
        lead = f"上周最热的是「{prev_top[0]}」，本周仍在前三，热度还在，但第一已经换成「{curr_top[0]}」。"
    else:
        lead = f"上周最热的是「{prev_top[0]}」，本周已不在前三，热门方向换成了「{curr_top[0]}」。"
    if kept:
        lead += "上周前三里，本周仍在前三的有：" + "、".join(kept) + "。"
    else:
        lead += "上周前三和本周前三没有重合。"
    return lead


def dashboard_block(curr_items: list[dict], all_items: list[dict], start: date, today: date, finished: bool) -> str:
    prev_start, prev_end, prev_items, complete = previous_week(all_items, start, today)
    span_end = min(week_range(*iso_week(start))[1], today)
    construction = sum(1 for item in curr_items if "工程" in (item.get("business") or "") or "工程建设" in (item.get("source_label") or ""))
    procurement = sum(1 for item in curr_items if "采购" in (item.get("business") or "") or "政府采购" in (item.get("source_label") or ""))
    if complete:
        compare = (
            f"上周 {prev_start.isoformat()} 至 {prev_end.isoformat()} 共 {len(prev_items)} 条。"
            f"本周 {start.isoformat()} 至 {span_end.isoformat()} 已采到 {len(curr_items)} 条。"
        )
        if not finished:
            compare += "本周还没结束，热度看方向占比，不拿未结束的本周条数直接和上周整周比多少。"
        continuity = continuity_table(curr_items, prev_items)
    else:
        compare = "上周还没有完整存档，本周先记已经采到的总量和方向，不编造涨跌。"
        continuity = ""
    conclusion = heat_conclusion(curr_items, prev_items, complete)
    return f"""
    <div class="kpis">
      <div><b>{len(curr_items)}</b><span>本周已采集</span></div>
      <div><b>{construction}</b><span>工程建设</span></div>
      <div><b>{procurement}</b><span>政府采购</span></div>
      <div><b>{len(prev_items) if complete else "-"}</b><span>上周</span></div>
    </div>
    <p>{html.escape(compare)}</p>
    <div class="board-grid">
      <section>
        <h2>当前采集到的需求方向</h2>
        {direction_bars(curr_items)}
      </section>
      <section>
        <h2>热门方向</h2>
        {hot_cards(curr_items)}
        <h2>是否继续上一周的需求热度</h2>
        <p>{html.escape(conclusion)}</p>
      </section>
    </div>
    <section>
      <h2>方向热度对照</h2>
      {continuity or '<p class="note">上周没有完整存档，暂不对比各方向热度。</p>'}
    </section>
    """


def week_board_html(year: int, week: int, items: list[dict], today: date, scanned_at: str) -> str:
    start, end = week_range(year, week)
    week_items = [item for item in items if start <= item["published_date"] <= end]
    finished = today >= end
    status = "本周总结" if finished else "本周进行中"
    status_note = "" if finished else f"本周总结将在周日 {end.isoformat()} 发布。"
    subtitle = f"{year}年第{week}周　{start.isoformat()} 至 {end.isoformat()}　{status}　扫描 {html.escape(scanned_at)}"
    body = f"""
    <p class="kicker">{status}</p>
    <div class="board-actions">
      <a class="primary" href="详情.html">看详情</a>
      <button type="button" class="ghost" data-fullscreen>全屏看板</button>
    </div>
    {dashboard_block(week_items, items, start, today, finished)}
    <section>
      <h2>各地区需求个数</h2>
      {stats_block(week_items, "../../assets/china.json")}
    </section>
    {f'<p class="note">{html.escape(status_note)}</p>' if status_note else ""}
    """
    return page(f"{year}年第{week}周数据看板", subtitle, body, "../../index.html", layout="board", with_map=True)


def write_week_index(year: int, week: int, items: list[dict], today: date, scanned_at: str) -> Path:
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "index.html"
    path.write_text(week_board_html(year, week, items, today, scanned_at), encoding="utf-8")
    return path


def write_week_detail(year: int, week: int, items: list[dict], today: date) -> Path:
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    start, end = week_range(year, week)
    week_items = [item for item in items if start <= item["published_date"] <= min(end, today)]
    subtitle = ""
    body = f"""
    <section>
      <p class="kicker">{year}年第{week}周</p>
      {stats_block(week_items, "../../assets/china.json")}
    </section>
    <section data-list>
      <h2>本周条目</h2>
      {compact_table(week_items) if week_items else '<p>本周还没有带日期的公开需求。</p>'}
    </section>
    """
    path = folder / "详情.html"
    path.write_text(
        page(
            f"{year}年第{week}周需求详情",
            subtitle,
            body,
            "../../index.html",
            extra_nav='<a href="index.html">本周看板</a>',
            with_map=True,
        ),
        encoding="utf-8",
    )
    return path


def write_week_summary(year: int, week: int, items: list[dict], scanned_at: str, today: date) -> Path | None:
    start, end = week_range(year, week)
    if today < end:
        return None
    folder = week_dir(year, week)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "周总结.html"
    path.write_text(week_board_html(year, week, items, today, scanned_at), encoding="utf-8")
    return path


def write_home(items: list[dict], today: date, scanned_at: str) -> Path:
    weeks = sorted({iso_week(today)}, reverse=True)
    for folder in BOARD.glob("*/第*周"):
        try:
            year_i = int(folder.parent.name)
            week_i = int(folder.name.replace("第", "").replace("周", ""))
        except ValueError:
            continue
        weeks.append((year_i, week_i))
    weeks = sorted(set(weeks), reverse=True)
    year, week = iso_week(today)
    latest_daily = week_dir(year, week) / f"{today.isoformat()}.html"
    latest_link = f"{year}/第{week:02d}周/{today.isoformat()}.html"
    rows = []
    for year_i, week_i in weeks:
        start, end = week_range(year_i, week_i)
        count = sum(1 for item in items if start <= item["published_date"] <= end)
        summary = week_dir(year_i, week_i) / "周总结.html"
        status = "已出周总结" if summary.exists() else ("本周进行中" if start <= today <= end else "待出周总结")
        rows.append(
            "<tr>"
            f'<td><a href="{year_i}/第{week_i:02d}周/index.html">{year_i}年第{week_i}周</a></td>'
            f"<td>{start.isoformat()} 至 {end.isoformat()}</td>"
            f"<td>{count}</td>"
            f"<td>{html.escape(status)}</td>"
            "</tr>"
        )
    title = "国内企业热门需求"
    subtitle = ""
    latest = (
        f'<a class="primary" href="{latest_link}">今日日报 {today.isoformat()}</a>'
        if latest_daily.exists()
        else "<p>今日日报尚未生成。</p>"
    )
    body = f"""
    <section>
      <p class="kicker">本周</p>
      <h2>{year}年第{week}周</h2>
      <div class="board-actions">
        <a class="primary" href="{year}/第{week:02d}周/index.html">打开本周看板</a>
        {latest}
      </div>
    </section>
    <section>
      <h2>历史看板</h2>
      <table class="history">
        <tr><th>年周</th><th>日期</th><th>需求条数</th><th>状态</th></tr>
        {''.join(rows)}
      </table>
    </section>
    """
    path = BOARD / "index.html"
    path.write_text(page(title, subtitle, body, "index.html"), encoding="utf-8")
    return path


def main() -> None:
    data, items = load_items()
    today = datetime.now().date()
    scanned_at = data.get("scanned_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cutoff = today - timedelta(days=MAX_AGE_DAYS - 1)
    weeks = sorted(
        week
        for week in ({iso_week(item["published_date"]) for item in items} | {iso_week(today)})
        if week_range(*week)[1] >= cutoff
    )
    published = []
    summaries = []
    indexes = []
    details = []
    BOARD.mkdir(parents=True, exist_ok=True)
    for year, week in weeks:
        start, end = week_range(year, week)
        day = max(start, cutoff)
        last = min(end, today)
        while day <= last:
            published.append(write_daily(day, items, scanned_at))
            day += timedelta(days=1)
        summary = write_week_summary(year, week, items, scanned_at, today)
        if summary:
            summaries.append(summary)
        indexes.append(write_week_index(year, week, items, today, scanned_at))
        details.append(write_week_detail(year, week, items, today))
    home = write_home(items, today, scanned_at)
    (BOARD / ".nojekyll").write_text("", encoding="utf-8")
    print(home)
    for path in indexes + details + published + summaries:
        print(path)
    if iso_week(today) and today.isocalendar().weekday != 7:
        print("current weekly summary waits until Sunday")
    print("published", len(items))


if __name__ == "__main__":
    main()
