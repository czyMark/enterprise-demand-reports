# -*- coding: utf-8 -*-
"""Daily scan window. Defaults to today; override with SCAN_START / SCAN_END."""
from __future__ import annotations

import os
from datetime import date, timedelta


def scan_start() -> str:
    return os.environ.get("SCAN_START") or date.today().isoformat()


def scan_end() -> str:
    return os.environ.get("SCAN_END") or scan_start()


def scan_week_start() -> str:
    day = date.fromisoformat(scan_start())
    return (day - timedelta(days=day.weekday())).isoformat()


def scan_days() -> int:
    raw = os.environ.get("SCAN_DAYS") or "1"
    try:
        days = int(raw)
    except ValueError:
        days = 1
    return max(1, days)
