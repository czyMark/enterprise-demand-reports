# -*- coding: utf-8 -*-
"""Publish only the current ISO week, leaving incomplete earlier weeks unpublished."""
from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publish_reports as pub


def main() -> None:
    data, items = pub.load_items()
    today = datetime.now().date()
    year, week = pub.iso_week(today)
    start, end = pub.week_range(year, week)
    week_items = [
        item
        for item in items
        if start <= item["published_date"] <= min(end, today)
    ]
    scanned_at = data.get("extra_scanned_at") or data.get("scanned_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    vocab = pub.load_vocab()
    pub.write_week_json(year, week, week_items, scanned_at, vocab)
    day = start
    last = min(end, today)
    while day <= last:
        pub.write_daily_json(day, week_items, scanned_at, vocab)
        pub.write_daily_page(day)
        day = date.fromordinal(day.toordinal() + 1)
    pub.write_week_index(year, week, today)
    pub.write_week_detail(year, week)
    pub.write_index_json(week_items, today, scanned_at)
    home = pub.write_home(today)
    print(home)
    print("published", len(week_items))


if __name__ == "__main__":
    main()
