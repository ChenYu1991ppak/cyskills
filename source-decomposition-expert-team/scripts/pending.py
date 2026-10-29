#!/usr/bin/env python3
"""待办计算：只读，按章状态算出本批该跑哪些章。

用法: python3 pending.py <tour-root> [--batch N]

输出 JSON: {"batch": [1,2,3], "failed": [...], "done": N, "total": M}

规则（按优先级）：
1. 已被别的批次写了一半的章节（writing/written/checked/reviewed）先补完
2. pending / failed(可重试) 的章节，按章号升序
3. 单章尝试次数达到 MAX_ATTEMPTS 后不再进入待办
"""

from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

STATE_DIR = ".state"
# 失败 3 次 = 首次 + 2 次重试，之后不再进入待办
MAX_ATTEMPTS = 3
ORDER = ["pending", "failed", "writing", "written", "checked", "reviewed", "verified"]


def read_state(tour_root: Path) -> dict[int, dict]:
    states: dict[int, dict] = {}
    state_dir = tour_root / STATE_DIR
    if not state_dir.is_dir():
        return states
    for path in sorted(state_dir.glob("s*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            states[int(data["chapter"])] = data
        except (OSError, ValueError, KeyError):
            continue
    return states


def chapter_exists(tour_root: Path, number: int) -> bool:
    return any(tour_root.glob(f"s{number:02d}.md")) or any(
        tour_root.glob(f"s{number:02d}-*.md")
    )


def plan(states: dict[int, dict], batch: int, tour_root: Path) -> dict:
    in_flight = []
    retryable = []
    exhausted = []
    verified = []
    inconsistent = []
    for number in sorted(states):
        data = states[number]
        status = data.get("status", "pending")
        attempts = int(data.get("attempts", 0))
        if status == "verified":
            if chapter_exists(tour_root, number):
                verified.append(number)
            else:
                # 状态说完成、磁盘上没有章节：不能算数，回到待办
                inconsistent.append(number)
                in_flight.append(number)
        elif status in ("writing", "written", "checked", "reviewed"):
            in_flight.append(number)
        elif status == "failed" and attempts > MAX_ATTEMPTS:
            exhausted.append(number)
        else:
            retryable.append(number)

    for number in retryable:
        if len(in_flight) >= batch:
            break
        in_flight.append(number)

    return {
        "batch": sorted(in_flight)[:batch],
        "exhausted": exhausted,
        "inconsistent": sorted(inconsistent),
        "done": len(verified),
        "total": len(states),
        # 批次边界信号：调度方做完 batch 里这些章就必须停手，
        # 不许在同一轮里再算一次待办继续推进。
        "stop_after_batch": True,
        "remaining_after_this_batch": max(0, len(retryable) - min(len(retryable), batch)),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("tour_root")
    parser.add_argument("--batch", type=int, default=5)
    args = parser.parse_args()

    tour_root = Path(args.tour_root)
    if not tour_root.is_dir():
        print(json.dumps({"error": f"no such directory: {tour_root}"}))
        return 2

    states = read_state(tour_root)
    if not states:
        print(json.dumps({"error": "no chapter state; run survey first", "batch": []}))
        return 0

    result = plan(states, max(1, args.batch), tour_root)
    result["order"] = ORDER
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
