# -*- coding: utf-8 -*-
"""Scan one day of public enterprise notices and publish the current week."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def run(name: str, *extra: str) -> None:
    script = SCRIPTS / name
    print("==", name, " ".join(extra))
    completed = subprocess.run([sys.executable, str(script), *extra], cwd=str(ROOT))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def main() -> None:
    day = os.environ.get("SCAN_START") or date.today().isoformat()
    os.environ["SCAN_START"] = day
    os.environ["SCAN_END"] = os.environ.get("SCAN_END") or day
    os.environ["SCAN_DAYS"] = "1"
    run("scan_notices.py", "--days", "1")
    run("scan_extra_sources.py")
    run("scan_more_sources.py")
    region = subprocess.run([sys.executable, str(SCRIPTS / "scan_regions.py")], cwd=str(ROOT))
    if region.returncode not in (0, 1):
        raise SystemExit(region.returncode)
    run("merge_extra_notices.py")
    run("publish_current_week.py")


if __name__ == "__main__":
    main()
