# -*- coding: utf-8 -*-
"""Copy one-off provincial collectors into scripts/regions and point dates at the daily window."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache"
OUT = ROOT / "scripts" / "regions"

COPIES = (
    ("tianjin.py", CACHE / "tianjin" / "crawl_tianjin.py"),
    ("hebei.py", CACHE / "hebei" / "collect_hebei.py"),
    ("shanxi.py", CACHE / "shanxi" / "collect_shanxi.py"),
    ("neimenggu.py", CACHE / "neimenggu" / "crawl.py"),
    ("liaoning.py", CACHE / "liaoning" / "collect_liaoning.py"),
    ("jilin.py", CACHE / "jilin" / "_collect.py"),
    ("heilongjiang.py", CACHE / "heilongjiang" / "collect_heilongjiang.py"),
    ("shanghai_zfcg.py", CACHE / "shanghai_zfcg" / "_collect.py"),
    ("jiangsu.py", CACHE / "jiangsu" / "crawl_jiangsu.py"),
    ("anhui.py", CACHE / "anhui" / "collect_anhui.py"),
    ("jiangxi.py", CACHE / "jiangxi" / "collect_jiangxi.py"),
    ("shandong.py", CACHE / "shandong" / "collect.py"),
    ("henan.py", CACHE / "henan" / "collect_henan.py"),
    ("hubei.py", CACHE / "hubei" / "collect_hubei.py"),
    ("hunan.py", CACHE / "hunan" / "collect_hunan.py"),
    ("guangdong.py", CACHE / "guangdong" / "collect_tender.py"),
    ("guangxi.py", CACHE / "guangxi" / "crawl_guangxi.py"),
    ("hainan.py", CACHE / "hainan" / "crawl_hainan.py"),
    ("chongqing.py", CACHE / "chongqing" / "collect_chongqing.py"),
    ("sichuan.py", CACHE / "sichuan" / "collect_sichuan.py"),
    ("guizhou.py", CACHE / "guizhou" / "crawl.py"),
    ("yunnan.py", CACHE / "yunnan" / "crawl_yunnan.py"),
    ("xizang.py", CACHE / "_crawl_xizang.py"),
    ("shaanxi.py", CACHE / "shaanxi" / "crawl.py"),
    ("gansu.py", CACHE / "gansu" / "crawl_gansu.py"),
    ("qinghai.py", CACHE / "qinghai" / "crawl_qinghai.py"),
    ("ningxia.py", CACHE / "ningxia" / "crawl_ningxia.py"),
    ("xinjiang.py", CACHE / "_crawl_xinjiang.py"),
    ("bingtuan.py", CACHE / "_crawl_bingtuan.py"),
    ("_crawl_common.py", CACHE / "_crawl_common.py"),
)

HEADER = """
import sys as _scan_sys
from pathlib import Path as _ScanPath
_scan_sys.path.insert(0, str(_ScanPath(__file__).resolve().parents[1]))
from scan_window import scan_end, scan_start, scan_week_start
SCAN_START = scan_start()
SCAN_END = scan_end()
SCAN_WEEK_START = scan_week_start()
"""

ASSIGN = (
    (r'^(DATE_START|START|RANGE_START|DATE_FROM|DATE_BEGIN)\s*=\s*date\(2026,\s*12,\s*19\)', r"\1 = __import__('datetime').date.fromisoformat(SCAN_START)"),
    (r'^(DATE_END|END|RANGE_END|DATE_TO)\s*=\s*date\(2027,\s*1,\s*1\)', r"\1 = __import__('datetime').date.fromisoformat(SCAN_END)"),
    (r'^(WEEK_START|WEEK_BEGIN|WEEK_FROM)\s*=\s*date\(2026,\s*12,\s*2[68]\)', r"\1 = __import__('datetime').date.fromisoformat(SCAN_WEEK_START)"),
    (r'^(DATE_START|START|RANGE_START|DATE_FROM|DATE_BEGIN)\s*=\s*datetime\.date\(2026,\s*12,\s*19\)', r"\1 = __import__('datetime').date.fromisoformat(SCAN_START)"),
    (r'^(DATE_END|END|RANGE_END|DATE_TO)\s*=\s*datetime\.date\(2027,\s*1,\s*1\)', r"\1 = __import__('datetime').date.fromisoformat(SCAN_END)"),
    (r'^(WEEK_START|WEEK_BEGIN|WEEK_FROM)\s*=\s*datetime\.date\(2026,\s*12,\s*2[68]\)', r"\1 = __import__('datetime').date.fromisoformat(SCAN_WEEK_START)"),
    (r'^(DATE_START|START|RANGE_START|DATE_FROM|DATE_BEGIN)\s*=\s*"2026-12-19 00:00:00"', r'\1 = SCAN_START + " 00:00:00"'),
    (r'^(DATE_END|END|RANGE_END|DATE_TO)\s*=\s*"2027-01-01 23:59:59"', r'\1 = SCAN_END + " 23:59:59"'),
    (r'^(DATE_START|START|RANGE_START|DATE_FROM|DATE_BEGIN)\s*=\s*"2026-12-19"', r"\1 = SCAN_START"),
    (r'^(DATE_END|END|RANGE_END|DATE_TO)\s*=\s*"2027-01-01"', r"\1 = SCAN_END"),
    (r'^(WEEK_START|WEEK_BEGIN|WEEK_FROM)\s*=\s*"2026-12-2[68]"', r"\1 = SCAN_WEEK_START"),
    (r'^START_TS\s*=\s*"20261219000000"', 'START_TS = SCAN_START.replace("-", "") + "000000"'),
    (r'^END_TS\s*=\s*"20270101235959"', 'END_TS = SCAN_END.replace("-", "") + "235959"'),
)


def insert_header(text: str) -> str:
    lines = text.splitlines(keepends=True)
    idx = 0
    if lines and lines[0].startswith("#!"):
        idx = 1
    while idx < len(lines):
        line = lines[idx]
        if line.strip() == "" or line.startswith("#") or line.startswith("from __future__"):
            idx += 1
            continue
        if line.startswith('"""') or line.startswith("'''"):
            quote = line[:3]
            if line.count(quote) >= 2 and len(line.strip()) > 3:
                idx += 1
                continue
            idx += 1
            while idx < len(lines) and quote not in lines[idx]:
                idx += 1
            idx += 1
            continue
        break
    return "".join(lines[:idx]) + HEADER + "".join(lines[idx:])


def patch(text: str) -> str:
    text = insert_header(text)
    out = []
    for line in text.splitlines(keepends=True):
        raw = line.rstrip("\r\n")
        ending = line[len(raw):]
        for pattern, repl in ASSIGN:
            new, n = re.subn(pattern, repl, raw)
            if n:
                raw = new
                break
        raw = raw.replace('"2026-12-19 00:00:00"', 'SCAN_START + " 00:00:00"')
        raw = raw.replace('"2027-01-01 23:59:59"', 'SCAN_END + " 23:59:59"')
        raw = raw.replace('"20261219000000"', 'SCAN_START.replace("-", "") + "000000"')
        raw = raw.replace('"20270101235959"', 'SCAN_END.replace("-", "") + "235959"')
        raw = raw.replace('"2026-12-19"', "SCAN_START")
        raw = raw.replace('"2027-01-01"', "SCAN_END")
        out.append(raw + ending)
    return "".join(out)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "__init__.py").write_text("", encoding="utf-8")
    for name, src in COPIES:
        if not src.exists():
            raise SystemExit("缺少采集程序: " + str(src))
        dest = OUT / name
        text = src.read_text(encoding="utf-8")
        if name == "_crawl_common.py":
            dest.write_text(patch(text), encoding="utf-8")
        else:
            dest.write_text(patch(text), encoding="utf-8")
        print("写出", dest.name)
    hubei = OUT / "hubei.py"
    hubei.write_text(
        hubei.read_text(encoding="utf-8").replace(
            "CACHE = Path(__file__).resolve().parent",
            'CACHE = ROOT / "cache" / "hubei"',
            1,
        ),
        encoding="utf-8",
    )
    shanghai = OUT / "shanghai_zfcg.py"
    shanghai.write_text(
        shanghai.read_text(encoding="utf-8").replace(
            "CACHE = Path(__file__).resolve().parent",
            'CACHE = ROOT / "cache" / "shanghai_zfcg"',
            1,
        ),
        encoding="utf-8",
    )
    leftover = []
    for path in OUT.glob("*.py"):
        body = path.read_text(encoding="utf-8")
        if "2026-12-19" in body or "2027-01-01" in body or "20261219" in body:
            leftover.append(path.name)
    if leftover:
        print("仍含固定日期", ", ".join(leftover))
    else:
        print("日期已改为按天读取")


if __name__ == "__main__":
    main()
