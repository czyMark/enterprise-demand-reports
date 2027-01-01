"""Find recurring demand phrases in collected notices and report ones not yet tagged."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

import jieba

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_reports as pub

MIN_DF = 8
STOP = {
    "招标",
    "公告",
    "采购",
    "项目",
    "工程",
    "服务",
    "建设",
    "施工",
    "公开",
    "选取",
    "机构",
    "关于",
    "有限",
    "公司",
    "集团",
    "股份",
    "责任",
    "人民",
    "政府",
    "年度",
    "标段",
    "批次",
    "二次",
    "框架",
    "协议",
    "询价",
    "询比",
    "磋商",
    "谈判",
    "邀请",
    "竞争性",
    "资格",
    "预审",
    "文件",
    "编号",
    "医院",
    "学校",
    "大学",
    "学院",
    "中心",
    "管理",
    "管理局",
    "委员会",
    "办事处",
    "附属",
    "中国",
    "国家",
    "全国",
    "自治区",
    "自治州",
    "自治县",
    "开发区",
    "高新区",
    "新区",
    "街道",
    "社区",
    "乡镇",
    "农村",
    "城市",
    "城区",
    "县区",
    "市区",
    "本部",
    "本级",
    "本单位",
    "单位",
    "部门",
    "系统",
    "设备",
    "物资",
    "材料",
    "设施",
    "能力",
    "提升",
    "改造",
    "更新",
    "维修",
    "维护",
    "安装",
    "购置",
    "配套",
    "综合",
    "相关",
    "部分",
    "工作",
    "内容",
    "需求",
    "范围",
    "概况",
    "其他",
    "电子化",
    "政府采购",
    "公开选取",
    "选取机构",
    "项目采购",
    "采购项目",
    "服务项目",
    "工程项目",
    "建设项目",
    "招标项目",
    "服务采购",
    "设备采购",
    "项目施工",
    "项目设计",
    "工程施工",
    "工程设计",
    "基础设施",
    "提升改造",
    "能力提升",
    "设施建设",
    "配套设施",
    "项目管理",
    "管理服务",
    "技术服务",
    "工程管理",
    "工程咨询",
    "咨询",
    "设计",
    "监理",
    "检测",
    "监测",
    "运维",
    "租赁",
    "维修服务",
}
DEMAND_TAIL = (
    "服务",
    "工程",
    "采购",
    "系统",
    "设备",
    "平台",
    "运维",
    "检测",
    "监测",
    "监理",
    "设计",
    "勘察",
    "改造",
    "建设",
    "治理",
    "整治",
    "养护",
    "配送",
    "租赁",
    "维修",
    "维保",
    "培训",
    "保险",
    "印刷",
    "绿化",
    "保洁",
    "保安",
    "物业",
    "食堂",
    "食材",
    "软件",
    "硬件",
    "网络",
    "数据",
    "智能",
    "数字化",
    "信息化",
)
NOISE_TITLE = (
    "关于为公开选取机构的公告",
    "公开选取机构的公告",
)


def load_titles() -> list[dict]:
    items = []
    seen = set()
    paths = [DATA / "notices.json", *sorted(DATA.glob("extra_*.json"))]
    for path in paths:
        if not path.exists():
            continue
        print(f"load {path.name}", flush=True)
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = raw if isinstance(raw, list) else raw.get("items") or raw.get("notices") or []
        for item in rows:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title or not pub.is_demand_notice(item):
                continue
            key = str(item.get("url") or "") or title
            if key in seen:
                continue
            seen.add(key)
            items.append(
                {
                    "title": title,
                    "summary": str(item.get("summary") or "")[:240],
                    "info_type": item.get("info_type") or item.get("informationTypeText") or "",
                }
            )
        del raw
    return items


def clean_title(text: str, vocab: dict) -> str:
    text = str(text or "")
    for noise in list(vocab.get("noise") or []) + list(NOISE_TITLE):
        noise = str(noise)
        if noise:
            text = text.replace(noise, "")
    text = re.sub(r"20\d{2}年?", "", text)
    text = re.sub(r"第[0-9一二三四五六七八九十百]+[批次期标段包]?", "", text)
    text = re.sub(r"[（(【\[][^）)】\]]{0,40}[）)】\]]", "", text)
    text = re.sub(r"(招标公告|采购公告|公开招标|公告)$", "", text)
    return text.strip()


def match_text(item: dict, vocab: dict) -> str:
    title = str(item.get("title") or "")
    summary = str(item.get("summary") or "")
    text = title if not summary or summary == title else f"{title} {summary}"
    for noise in vocab.get("noise") or []:
        noise = str(noise)
        if noise:
            text = text.replace(noise, " ")
    return text


def covered(phrase: str, vocab: dict) -> bool:
    words = []
    for tag in vocab.get("tags") or []:
        words.extend(str(word) for word in (tag.get("match") or []) if word)
        name = str(tag.get("name") or "")
        if name:
            words.append(name)
    for word in words:
        if not word or (word.isascii() and len(word) < 2):
            continue
        if word.isascii():
            if pub.word_hit(word, phrase):
                return True
            continue
        if word in phrase or phrase in word:
            return True
    return False


def keep_word(word: str) -> bool:
    word = word.strip()
    if len(word) < 2 or word in STOP:
        return False
    if re.fullmatch(r"[\dA-Za-z_\-./]+", word):
        return False
    if word.endswith(("省", "市", "县", "区", "旗", "盟", "州", "乡", "镇", "村", "局", "院", "校")):
        return False
    if word.endswith(("公司", "医院", "学校", "大学", "学院", "中心", "集团")):
        return False
    return True


def demand_phrases(title: str) -> set[str]:
    found = set()
    text = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", title)
    for tail in DEMAND_TAIL:
        start = 0
        while True:
            pos = text.find(tail, start)
            if pos < 0:
                break
            left = max(0, pos - 8)
            phrase = text[left : pos + len(tail)]
            phrase = phrase.lstrip("的了和与及或等第为关于")
            if 4 <= len(phrase) <= 12 and keep_word(phrase):
                found.add(phrase)
            start = pos + len(tail)
    return found


def main() -> None:
    vocab = pub.load_vocab()
    items = load_titles()
    print(f"titles {len(items)}", flush=True)
    jieba.initialize()
    word_df = Counter()
    pair_df = Counter()
    phrase_df = Counter()
    tagged = 0
    fallback = 0
    fallback_titles = []
    for index, item in enumerate(items, 1):
        title = clean_title(item.get("title") or "", vocab)
        words = [w for w in jieba.lcut(title) if keep_word(w)]
        word_df.update(set(words))
        pairs = {words[i] + words[i + 1] for i in range(len(words) - 1) if keep_word(words[i] + words[i + 1])}
        pair_df.update(pairs)
        phrase_df.update(demand_phrases(title))
        if pub.match_vocab(match_text(item, vocab), vocab):
            tagged += 1
        else:
            fallback += 1
            if len(fallback_titles) < 40:
                fallback_titles.append(item["title"])
        if index % 5000 == 0:
            print(f"scanned {index}/{len(items)}", flush=True)

    uncovered_words = [(w, c) for w, c in word_df.most_common() if c >= MIN_DF and not covered(w, vocab)]
    uncovered_pairs = [(w, c) for w, c in pair_df.most_common() if c >= MIN_DF and not covered(w, vocab)]
    uncovered_phrases = [(w, c) for w, c in phrase_df.most_common() if c >= MIN_DF and not covered(w, vocab)]

    out = DATA.parent / "cache" / "keyword_candidates.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "items": len(items),
        "tagged": tagged,
        "fallback": fallback,
        "uncovered_words": [{"phrase": p, "count": c} for p, c in uncovered_words[:250]],
        "uncovered_pairs": [{"phrase": p, "count": c} for p, c in uncovered_pairs[:250]],
        "uncovered_phrases": [{"phrase": p, "count": c} for p, c in uncovered_phrases[:250]],
        "fallback_titles": fallback_titles,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"items {len(items)} tagged {tagged} fallback {fallback}")
    print("--- uncovered words ---")
    for phrase, count in uncovered_words[:80]:
        print(f"{count}\t{phrase}")
    print("--- uncovered pairs ---")
    for phrase, count in uncovered_pairs[:60]:
        print(f"{count}\t{phrase}")
    print("--- uncovered demand phrases ---")
    for phrase, count in uncovered_phrases[:80]:
        print(f"{count}\t{phrase}")
    print("--- sample fallback titles ---")
    for title in fallback_titles[:20]:
        print(title)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
