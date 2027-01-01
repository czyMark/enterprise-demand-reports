# -*- coding: utf-8 -*-
"""Merge extra public notices into notices.json and drop title duplicates."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "notices.json"
DATA = ROOT / "data"


def extra_files() -> list[Path]:
    files = sorted(DATA.glob("extra_*.json"))
    preferred = [DATA / "extra_notices.json", DATA / "extra_more.json"]
    ordered = [path for path in preferred if path in files]
    ordered.extend(path for path in files if path not in ordered)
    return ordered


def norm_title(title: str) -> str:
    text = re.sub(r"\s+", "", title or "")
    return re.sub(r"[【】\[\]（）()《》\"'“”‘’、，,。．·:：;；]", "", text)


def main() -> None:
    data = json.loads(SRC.read_text(encoding="utf-8"))
    items = list(data.get("items") or [])
    seen_url = {item.get("url") or "" for item in items}
    seen_title = {norm_title(item.get("title") or "") for item in items}
    added = 0
    skipped = 0
    scanned_at = data.get("extra_scanned_at")
    for path in extra_files():
        extra = json.loads(path.read_text(encoding="utf-8"))
        scanned_at = extra.get("scanned_at") or scanned_at
        file_added = 0
        file_skipped = 0
        for item in extra.get("items") or []:
            url = item.get("url") or ""
            title = norm_title(item.get("title") or "")
            if not url or url in seen_url or (title and title in seen_title):
                skipped += 1
                file_skipped += 1
                continue
            items.append(item)
            seen_url.add(url)
            if title:
                seen_title.add(title)
            added += 1
            file_added += 1
        print(path.name, "新增", file_added, "跳过", file_skipped, "来源", len(extra.get("items") or []))
    data["items"] = items
    data["total"] = len(items)
    data["extra_scanned_at"] = scanned_at
    SRC.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("合并新增", added, "跳过重复", skipped, "合计", len(items))


if __name__ == "__main__":
    main()
