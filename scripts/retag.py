# -*- coding: utf-8 -*-
"""Reapply data/tags.json onto weekly JSON files without rebuilding pages."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAGS = ROOT / "data" / "tags.json"
WEEKS = ROOT / "data" / "weeks"
sys.path.insert(0, str(ROOT / "scripts"))
import publish_reports as pub


def load_vocab() -> dict:
    return json.loads(TAGS.read_text(encoding="utf-8"))


def extract_tags(item: dict, vocab: dict) -> list[str]:
    return pub.extract_tags(item, vocab)


def retag_file(path: Path, vocab: dict) -> int:
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload.get("items") or []
    for item in items:
        item["tags"] = extract_tags(item, vocab)
    payload["items"] = items
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(items)


def main() -> None:
    vocab = load_vocab()
    files = sorted(WEEKS.glob("*-W*.json"))
    if not files:
        raise SystemExit("没有每周 JSON")
    for path in files:
        count = retag_file(path, vocab)
        print(path.name, count)


if __name__ == "__main__":
    main()
