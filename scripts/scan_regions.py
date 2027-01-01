# -*- coding: utf-8 -*-
"""Run every reusable provincial collector for the daily window."""
from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGIONS = ROOT / "scripts" / "regions"
WORKERS = 4

JOBS = (
    "tianjin.py",
    "hebei.py",
    "shanxi.py",
    "neimenggu.py",
    "liaoning.py",
    "jilin.py",
    "heilongjiang.py",
    "shanghai_zfcg.py",
    "jiangsu.py",
    "anhui.py",
    "jiangxi.py",
    "shandong.py",
    "henan.py",
    "hubei.py",
    "hunan.py",
    "guangdong.py",
    "guangxi.py",
    "hainan.py",
    "chongqing.py",
    "sichuan.py",
    "guizhou.py",
    "yunnan.py",
    "xizang.py",
    "shaanxi.py",
    "gansu.py",
    "qinghai.py",
    "ningxia.py",
    "xinjiang.py",
    "bingtuan.py",
)


def run_one(name: str) -> tuple[str, int]:
    script = REGIONS / name
    env = os.environ.copy()
    print("开始", name, flush=True)
    completed = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(ROOT),
        env=env,
    )
    print("结束", name, "code", completed.returncode, flush=True)
    return name, completed.returncode


def main() -> None:
    missing = [name for name in JOBS if not (REGIONS / name).exists()]
    if missing:
        raise SystemExit("缺少采集程序: " + ", ".join(missing))
    failed = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(run_one, name) for name in JOBS]
        for fut in as_completed(futures):
            name, code = fut.result()
            if code != 0:
                failed.append(f"{name}:{code}")
    print("福建未纳入：公开列表接口要验签，按约定不采。")
    if failed:
        print("部分来源未完成", ", ".join(failed))
        raise SystemExit(1)
    print("各省采集结束", len(JOBS))


if __name__ == "__main__":
    main()
