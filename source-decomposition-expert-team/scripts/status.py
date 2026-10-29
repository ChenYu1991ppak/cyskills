#!/usr/bin/env python3
"""状态刷新：汇总章状态，重写 STATUS.md 与每批的进度快照。

用法: python3 status.py <tour-root>

只读 .state/，只写 STATUS.md。不派 agent、不改章文件。
"""

from __future__ import annotations
import json
import sys
from datetime import datetime
from pathlib import Path

STATUS_ORDER = ["verified", "reviewed", "checked", "written", "writing", "pending", "failed"]
STATUS_LABEL = {
    "pending": "待办",
    "writing": "写作中",
    "written": "已写",
    "checked": "校验通过",
    "reviewed": "已审校",
    "verified": "完成",
    "failed": "失败",
}


def read_states(tour_root: Path) -> list[dict]:
    state_dir = tour_root / ".state"
    states = []
    if not state_dir.is_dir():
        return states
    for path in sorted(state_dir.glob("s*.json")):
        try:
            states.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(states, key=lambda s: int(s.get("chapter", 0)))


def chapter_file(tour_root: Path, number: int) -> Path | None:
    for pattern in (f"s{number:02d}.md", f"s{number:02d}-*.md"):
        for path in sorted(tour_root.glob(pattern)):
            return path
    return None


def chapter_words(tour_root: Path, number: int) -> int:
    path = chapter_file(tour_root, number)
    if path is None:
        return 0
    try:
        return len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return 0


def effective_status(tour_root: Path, state: dict) -> str:
    """状态说完成、磁盘上却没有章节时，不能算完成。"""
    status = state.get("status", "pending")
    if status == "verified" and chapter_file(tour_root, int(state.get("chapter", 0))) is None:
        return "inconsistent"
    return status


def render(tour_root: Path, states: list[dict]) -> str:
    counts = {key: 0 for key in STATUS_LABEL}
    counts["inconsistent"] = 0
    for state in states:
        status = effective_status(tour_root, state)
        counts[status] = counts.get(status, 0) + 1

    total = len(states)
    done = counts.get("verified", 0)
    percent = int(done / total * 100) if total else 0

    lines = [
        "# 生成进度",
        "",
        f"> 刷新于 {datetime.now():%Y-%m-%d %H:%M}　|　完成 {done}/{total}（{percent}%）",
        "",
    ]
    if counts["inconsistent"]:
        lines += [
            f"> ⚠ {counts['inconsistent']} 章状态标为完成但磁盘上没有章节文件，已计入待办。",
            "",
        ]
    lines += [
        "| 状态 | 章数 |",
        "|---|---|",
    ]
    for key in STATUS_ORDER + ["inconsistent"]:
        if counts.get(key):
            label = STATUS_LABEL.get(key, "状态异常")
            lines.append(f"| {label} | {counts[key]} |")

    lines += [
        "",
        "| 章 | 状态 | 行数 | 尝试 | 开始时间 | 最后错误 |",
        "|---|---|---|---|---|---|",
    ]
    for state in states:
        number = int(state.get("chapter", 0))
        status = effective_status(tour_root, state)
        label = STATUS_LABEL.get(status, "状态异常")
        error = (state.get("error") or "").replace("|", "\\|")[:80] or "—"
        if status == "inconsistent":
            error = "状态标为完成但无章节文件"
        started = state.get("started_at") or "—"
        lines.append(
            f"| s{number:02d} | {label} | "
            f"{chapter_words(tour_root, number)} | {state.get('attempts', 0)} | "
            f"{started} | {error} |"
        )

    lines += ["", f"_共 {total} 章。由 `scripts/status.py` 生成，不要手改。_", ""]
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: status.py <tour-root>", file=sys.stderr)
        return 2
    tour_root = Path(sys.argv[1])
    if not tour_root.is_dir():
        print(f"no such directory: {tour_root}", file=sys.stderr)
        return 2

    states = read_states(tour_root)
    if not states:
        print("no chapter state yet — run survey first", file=sys.stderr)
        return 1

    text = render(tour_root, states)
    (tour_root / "STATUS.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
