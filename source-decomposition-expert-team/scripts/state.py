#!/usr/bin/env python3
"""章状态读写：调度方唯一允许直接操作 .state/ 的入口。

用法:
  python3 state.py <tour-root> init 1..60 [--outline PATH]
  python3 state.py <tour-root> set 7 writing
  python3 state.py <tour-root> get 7
  python3 state.py <tour-root> fail 7 --error "..."
  python3 state.py <tour-root> reset 7

状态机: pending -> writing -> written -> checked -> reviewed -> verified
        任一步失败 -> failed（retry 时 attempts+1，回到 pending）
"""

from __future__ import annotations
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

VALID = {"pending", "writing", "written", "checked", "reviewed", "verified", "failed"}
P0_FOOTER = re.compile(r"P0 条数：\s*\d+")
P1_FOOTER = re.compile(r"P1 条数：\s*\d+")
FACT_FOOTER = re.compile(r"已核\s*(\d+)\s*条")


def gate_report_problems(tour_root: Path, number: int) -> list[str]:
    """检查一章的两份把关报告是否存在且尾行合格。返回问题列表（空 = 合格）。"""
    problems = []
    review = tour_root / "_review" / f"review-s{number:02d}.md"
    fact = tour_root / "_review" / f"fact-s{number:02d}.md"
    if not review.is_file():
        problems.append(f"缺少 {review.name}")
    else:
        tail = review.read_text(encoding="utf-8", errors="replace")[-600:]
        if not P0_FOOTER.search(tail):
            problems.append(f"{review.name} 缺「P0 条数：N」尾行")
        if not P1_FOOTER.search(tail):
            problems.append(f"{review.name} 缺「P1 条数：M」尾行")
    if not fact.is_file():
        problems.append(f"缺少 {fact.name}")
    else:
        tail = fact.read_text(encoding="utf-8", errors="replace")[-600:]
        match = FACT_FOOTER.search(tail)
        if not match:
            problems.append(f"{fact.name} 缺「已核 K 条」尾行")
        elif int(match.group(1)) == 0:
            problems.append(f"{fact.name} 已核 0 条（骨架存根，视为无效）")
    return problems


def state_path(tour_root: Path, number: int) -> Path:
    return tour_root / ".state" / f"s{number:02d}.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cmd_init(args) -> int:
    spec = args.chapters
    if ".." in spec:
        start, end = spec.split("..", 1)
        numbers = list(range(int(start), int(end) + 1))
    else:
        numbers = [int(part) for part in spec.split(",") if part.strip()]
    for number in numbers:
        path = state_path(Path(args.tour_root), number)
        if path.is_file() and not args.force:
            continue
        save(path, {
            "chapter": number,
            "status": "pending",
            "attempts": 0,
            "files_read": [],
            "started_at": None,
            "finished_at": None,
            "error": None,
        })
    print(f"initialized {len(numbers)} chapters")
    return 0


def cmd_set(args) -> int:
    if args.status not in VALID:
        print(f"invalid status: {args.status}", file=sys.stderr)
        return 2
    tour_root = Path(args.tour_root)
    # 机械门禁：reviewed/verified 必须以两份合格把关报告为前提。
    # 文字纪律挡不住「状态先行、报告后到」，脚本直接拒绝。
    if args.status in ("reviewed", "verified") and not args.force:
        problems = gate_report_problems(tour_root, args.chapter)
        if problems:
            print(json.dumps({
                "refused": True, "chapter": args.chapter, "status": args.status,
                "reasons": problems,
                "hint": "报告缺失或不合格：重派对应关口；确需跳过用 --force（仅限人工授权的补救）",
            }, ensure_ascii=False))
            return 1
    path = state_path(tour_root, args.chapter)
    data = load(path) or {"chapter": args.chapter, "attempts": 0, "files_read": []}
    data["status"] = args.status
    data["chapter"] = args.chapter
    now = datetime.now().isoformat(timespec="seconds")
    if args.status == "writing" and not data.get("started_at"):
        data["started_at"] = now
    if args.status in ("verified", "failed"):
        data["finished_at"] = now
        if args.status == "failed":
            data["attempts"] = int(data.get("attempts", 0)) + 1
    if args.error is not None:
        data["error"] = args.error
    save(path, data)
    print(json.dumps(data, ensure_ascii=False))
    return 0


def cmd_get(args) -> int:
    print(json.dumps(load(state_path(Path(args.tour_root), args.chapter)), ensure_ascii=False))
    return 0


def cmd_fail(args) -> int:
    args.status = "failed"
    return cmd_set(args)


def cmd_reset(args) -> int:
    path = state_path(Path(args.tour_root), args.chapter)
    data = load(path) or {"chapter": args.chapter, "attempts": 0, "files_read": []}
    data.update({"status": "pending", "error": None, "finished_at": None})
    save(path, data)
    print(json.dumps(data, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("tour_root")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init")
    init.add_argument("chapters")
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=cmd_init)

    setter = sub.add_parser("set")
    setter.add_argument("chapter", type=int)
    setter.add_argument("status")
    setter.add_argument("--error")
    setter.add_argument("--force", action="store_true",
                        help="跳过把关报告门禁（仅限人工授权的补救）")
    setter.set_defaults(func=cmd_set)

    getter = sub.add_parser("get")
    getter.add_argument("chapter", type=int)
    getter.set_defaults(func=cmd_get)

    fail = sub.add_parser("fail")
    fail.add_argument("chapter", type=int)
    fail.add_argument("--error", required=True)
    fail.set_defaults(func=cmd_fail)

    reset = sub.add_parser("reset")
    reset.add_argument("chapter", type=int)
    reset.set_defaults(func=cmd_reset)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
