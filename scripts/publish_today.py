# -*- coding: utf-8 -*-
"""Scan public enterprise notices and publish result pages."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def run(name: str) -> None:
    script = SCRIPTS / name
    print("==", name)
    completed = subprocess.run([sys.executable, str(script)], cwd=str(ROOT))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def main() -> None:
    run("scan_notices.py")
    run("publish_reports.py")


if __name__ == "__main__":
    main()
