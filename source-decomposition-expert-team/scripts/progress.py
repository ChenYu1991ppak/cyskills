#!/usr/bin/env python3
"""进度增量报告：与上次快照对比，只打印变化。

用法: python3 progress.py <tour-root> [--reset]

为定时监控循环设计：每个 tick 调一次，输出几行增量事实 + 一行总结，
让监控方不需要读任何产物全文。快照存于 <tour-root>/.state/.progress.json；
首次运行建基线，--reset 重建基线。只读产物、只写快照。
"""

from __future__ import annotations
import json
import re
import sys
from pathlib import Path

P0_FOOTER = re.compile(r"P0 条数：\s*(\d+)")
P1_FOOTER = re.compile(r"P1 条数：\s*(\d+)")
FACT_FOOTER = re.compile(r"已核\s*(\d+)\s*条.*?FAIL\s*(\d+)\s*条")
WATCH_GLOBS = [
    "s*.md", "_review/*.md", "_briefs/*.md", "_map/*.md",
    "outline.md", "术语表.md", "章节索引.md", "00-architecture.md",
    "STATUS.md", "run-report.md",
]


def scan(tour_root: Path) -> dict:
    snap: dict = {"states": {}, "files": {}}
    state_dir = tour_root / ".state"
    if state_dir.is_dir():
        for path in sorted(state_dir.glob("s*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            snap["states"][path.stem] = {
                "status": data.get("status"),
                "attempts": data.get("attempts"),
                "error": data.get("error"),
            }
    for pattern in WATCH_GLOBS:
        for path in sorted(tour_root.glob(pattern)):
            try:
                stat = path.stat()
                entry: dict = {"size": stat.st_size, "mtime": int(stat.st_mtime)}
                if path.parent.name == "_review":
                    tail = path.read_text(encoding="utf-8", errors="replace")[-600:]
                    p0 = P0_FOOTER.search(tail)
                    if p0:
                        entry["p0"] = int(p0.group(1))
                    p1 = P1_FOOTER.search(tail)
                    if p1:
                        entry["p1"] = int(p1.group(1))
                    fact = FACT_FOOTER.search(tail)
                    if fact:
                        entry["checked"] = int(fact.group(1))
                        entry["fail"] = int(fact.group(2))
                snap["files"][str(path.relative_to(tour_root))] = entry
            except OSError:
                continue
    return snap


def diff(old: dict, new: dict) -> list[str]:
    lines = []
    old_states = old.get("states", {})
    for key in sorted(set(old_states) | set(new["states"])):
        before, after = old_states.get(key), new["states"].get(key)
        if before != after:
            old_status = before["status"] if before else "—"
            new_status = after["status"] if after else "已删除"
            extra = ""
            if after and after.get("error"):
                extra = f"　error=\"{str(after['error'])[:60]}\""
            lines.append(f"状态 {key}: {old_status} → {new_status}{extra}")
    old_files = old.get("files", {})
    for key in sorted(set(old_files) | set(new["files"])):
        before, after = old_files.get(key), new["files"].get(key)
        if after is None:
            lines.append(f"移除 {key}")
        elif before is None:
            tag = ""
            if "p0" in after:
                tag = f"（P0 {after['p0']}" + (f"，P1 {after['p1']}）" if "p1" in after else "）")
            elif "fail" in after:
                tag = f"（已核 {after['checked']}，FAIL {after['fail']}）"
            lines.append(f"新增 {key} {after['size']}B{tag}")
        elif (before.get("size"), before.get("mtime")) != (after["size"], after["mtime"]):
            lines.append(f"更新 {key} {before.get('size')}→{after['size']}B")
    return lines


def summarize(snap: dict) -> str:
    counts: dict[str, int] = {}
    for value in snap["states"].values():
        counts[value["status"]] = counts.get(value["status"], 0) + 1
    total = len(snap["states"])
    done = counts.get("verified", 0)
    failed = counts.get("failed", 0)
    briefs = sum(1 for k in snap["files"] if k.startswith("_briefs/"))
    parts = [f"总结: verified {done}/{total}"]
    if failed:
        parts.append(f"failed {failed}")
    if not total:
        parts.append("尚未建状态（测绘阶段）")
    if briefs:
        parts.append(f"简报 {briefs} 份")
    return "，".join(parts)


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: progress.py <tour-root> [--reset]", file=sys.stderr)
        return 2
    tour_root = Path(sys.argv[1])
    if not tour_root.is_dir():
        print(f"no such directory: {tour_root}", file=sys.stderr)
        return 2

    snap_path = tour_root / ".state" / ".progress.json"
    reset = "--reset" in sys.argv
    old: dict = {}
    if snap_path.is_file() and not reset:
        try:
            old = json.loads(snap_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}

    new = scan(tour_root)
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    snap_path.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")

    if not old:
        print("基线快照已建立（无历史可比）")
    else:
        changes = diff(old, new)
        print("\n".join(changes) if changes else "无变化")
    print(summarize(new))
    return 0


if __name__ == "__main__":
    sys.exit(main())
