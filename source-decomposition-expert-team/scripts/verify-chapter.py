#!/usr/bin/env python3
"""机械校验：不调用语言模型，只靠文本与文件系统检查一章的事实正确性。

用法: python3 verify-chapter.py <tour-root> <chapter-number>

检查项（对应 references/hard-rules.md）：
  H1 源码位置可查     正文每个 `path:line` 真实存在且行号不越界
  H2 术语在表内       正文反引号里的领域符号能在术语表找到（警告级）
  H3 Mermaid 可渲染   每个 mermaid 块有闭合的 ``` 与合法节点行
  H4 承接与预告       章首出现延伸基础章章号，章末出现下一章号
  H5 源码对照表       章末对照表 >= 3 行
  H6 摘录标注         非 python 代码块必须标注语言（信息级）

退出码 0 = 通过；1 = 有 fail；2 = 用法错误。
输出 JSON，便于调度方直接判断。
"""

from __future__ import annotations
import json
import re
import sys
from pathlib import Path

SRC_LOC = re.compile(r"`([\w./@-]+\.[A-Za-z0-9]+):(\d+)(?:-(\d+))?`")
CODE_BLOCK = re.compile(r"```([A-Za-z0-9_-]*)\n(.*?)```", re.S)
MERMAID_NODE = re.compile(r"^\s*[A-Za-z_][\w-]*(\[|\(|\{)")


def load_outline_root(tour_root: Path) -> tuple[Path | None, list[dict]]:
    """定位目标仓库根。找不到时返回 fail 而不是 warn：

    跳过 H1 会让「源码位置可查」这条硬规则静默失效，整章的错误位置
    就能一路通过校验——这是最危险的一种假通过。
    """
    outline = tour_root / "outline.md"
    if not outline.is_file():
        return None, [{"rule": "H1", "level": "fail", "detail": "找不到 outline.md，无法校验源码位置"}]
    text = outline.read_text(encoding="utf-8", errors="replace")
    patterns = (
        r"目标项目根路径[：:]\s*`?([^`\n]+?)`?\s*$",
        r"目标仓库[：:]\s*`?([^`\n]+?)`?\s*$",
        r"(?:仓库根|项目根)[：:]\s*`?([^`\n]+?)`?\s*$",
    )
    for pattern in patterns:
        for line in text.splitlines():
            match = re.search(pattern, line)
            if not match:
                continue
            raw = match.group(1).strip().strip("`")
            candidate = Path(raw)
            if not candidate.is_absolute():
                candidate = (tour_root.parent.parent / candidate).resolve()
            if candidate.is_dir():
                return candidate, []
    return None, [{
        "rule": "H1",
        "level": "fail",
        "detail": "outline.md 里没有可解析的目标仓库根路径（需形如「目标项目根路径：`/abs/path`」），源码位置无法校验",
    }]


def check_source_locations(chapter: str, repo_root: Path | None, setup: list[dict]) -> list[dict]:
    problems = list(setup)
    if repo_root is None:
        return problems

    # 路径既可能相对仓库根，也可能相对工作区根（作者两种写法都合理），都试一下
    bases = [repo_root, repo_root.parent]
    line_counts: dict[str, int | None] = {}
    for match in SRC_LOC.finditer(chapter):
        rel, start, end = match.group(1), int(match.group(2)), match.group(3)
        if rel not in line_counts:
            line_counts[rel] = None
            for base in bases:
                target = base / rel
                if target.is_file():
                    try:
                        line_counts[rel] = target.read_bytes().count(b"\n") + 1
                    except OSError:
                        pass
                    break
        total = line_counts[rel]
        if total is None:
            problems.append({
                "rule": "H1", "level": "fail",
                "detail": f"文件不存在：{rel}（已在 {repo_root} 及其上级查找）",
            })
            continue
        last = int(end) if end else start
        if start < 1 or last > total:
            problems.append({
                "rule": "H1", "level": "fail",
                "detail": f"行号越界：{rel}:{start}{'-' + end if end else ''}（文件共 {total} 行）",
            })
    return problems


def check_glossary(chapter: str, tour_root: Path) -> list[dict]:
    """只检查**加粗定义的术语**。

    正文里反引号标识符动辄上百个（局部变量、第三方 API、命令），
    把它们全当术语会造成噪音，反而掩盖真问题。硬规则 H7 要求术语在
    首次出现处加粗定义，所以加粗集合就是术语集合的机械代理。
    """
    glossary = tour_root / "术语表.md"
    if not glossary.is_file():
        return [{"rule": "H2", "level": "warn", "detail": "找不到 术语表.md"}]
    text = glossary.read_text(encoding="utf-8", errors="replace")
    # 引文块与标题里的加粗多是版式强调，不是术语定义
    body = "\n".join(
        line for line in chapter.splitlines()
        if not line.lstrip().startswith((">", "#"))
    )
    missing = []
    # 只认「**X**：」「**X** 是/指/表示」这种显式定义句式；
    # 正文里为了强调而加粗的短语不是术语，不能算进去。
    for match in re.finditer(r"\*\*([^*`\n]{2,12})\*\*\s*(?:[：:]|是|指|表示|即)", body):
        token = match.group(1).strip()
        if re.search(r"[\s。，、；？！…（）()「」“”\"'—]", token):
            continue
        if not re.search(r"[A-Za-z一-鿿]", token):
            continue
        if token not in text:
            missing.append(token)
    if not missing:
        return []
    return [{
        "rule": "H2", "level": "warn",
        "detail": "以下加粗术语不在术语表内：" + ", ".join(missing[:12]),
    }]


def check_mermaid(chapter: str) -> list[dict]:
    problems = []
    for index, (lang, body) in enumerate(CODE_BLOCK.findall(chapter), start=1):
        if lang not in ("mermaid",):
            continue
        stripped = [line for line in body.splitlines() if line.strip()]
        if not stripped:
            problems.append({"rule": "H3", "level": "fail", "detail": f"第 {index} 个 mermaid 块为空"})
            continue
        head = stripped[0].strip().split()[0]
        if head not in ("flowchart", "graph", "sequenceDiagram", "classDiagram",
                        "stateDiagram", "stateDiagram-v2", "erDiagram", "gantt",
                        "pie", "mindmap", "journey", "timeline", "gitGraph"):
            problems.append({
                "rule": "H3", "level": "fail",
                "detail": f"第 {index} 个 mermaid 块的图类型无法识别：{head}",
            })
        if not any(MERMAID_NODE.match(line) or "-->" in line or "->>" in line
                   for line in stripped[1:]):
            problems.append({
                "rule": "H3", "level": "fail",
                "detail": f"第 {index} 个 mermaid 块没有任何节点或连线",
            })
    return problems


def _table_cell(outline: str, number: int, column: str) -> str:
    """从章节总表里取某一章某列的值。大纲可能没有分章小节，只有一张总表。"""
    lines = outline.splitlines()
    for index, line in enumerate(lines):
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not cells or not re.fullmatch(r"0*%d" % number, cells[0].strip("` ")):
            continue
        header = None
        for back in range(index - 1, -1, -1):
            if lines[back].strip().startswith("|"):
                header = [c.strip() for c in lines[back].strip().strip("|").split("|")]
            else:
                break
        if not header:
            continue
        for position, name in enumerate(header):
            if column in name and position < len(cells):
                return cells[position]
    return ""


def chapter_section(outline: str, number: int) -> str:
    """返回该章在大纲里的那一段；兼容「### ch02 …」小节与「| 02 | … |」总表行。"""
    pattern = re.compile(rf"^#{{2,4}}\s*(?:ch)?\s*0*{number}[.、:：\s].*$", re.M | re.I)
    start = pattern.search(outline)
    if start:
        rest = outline[start.end():]
        nxt = re.search(rf"^#{{2,4}}\s", rest, re.M)
        return rest[:nxt.start()] if nxt else rest
    return _table_cell(outline, number, "延伸基础章")


def base_chapter_numbers(section: str, outline: str, number: int) -> list[int]:
    """本章的延伸基础章号列表。支持多基础章（「第 2 章、第 4 章」/「02、04」）。"""
    nums: list[int] = []
    match = re.search(r"(?:延伸基础章|前置章|承接章|基础章)[^\n]*", section)
    if match:
        nums = [int(x) for x in re.findall(r"\d+", match.group(0))]
    if not nums:
        cell = _table_cell(outline, number, "延伸基础章")
        if cell and not re.search(r"全部|整合|—|-", cell):
            nums = [int(x) for x in re.findall(r"\d+", cell)]
    return [n for n in nums if 0 < n < number]


def check_flow(chapter: str, outline: str, number: int) -> list[dict]:
    problems = []
    section = chapter_section(outline, number)
    bases = base_chapter_numbers(section, outline, number)
    if number == 1:
        if not re.search(r"项目|从零|最小", chapter[:1200]):
            problems.append({
                "rule": "H4", "level": "warn",
                "detail": "第 1 章开头未交代项目定位（项目是什么 / 最小核心）",
            })
    elif bases:
        head = chapter[:1500]
        missing = [
            b for b in bases
            if not any(form in head for form in (f"第 {b} 章", f"第{b}章", f"第 {b:02d} 章", f"第{b:02d}章"))
        ]
        if missing:
            problems.append({
                "rule": "H4", "level": "fail",
                "detail": "章首未点明延伸基础章：" + "、".join(f"第 {b} 章" for b in missing),
            })
    elif re.search(r"全部|整合", section or _table_cell(outline, number, "延伸基础章")):
        pass  # 末章/整合章允许不标注单一基础章
    else:
        problems.append({
            "rule": "H4", "level": "warn",
            "detail": "outline.md 中本章节未标注「延伸基础章」",
        })

    tail = chapter[-1500:]
    next_no = number + 1
    if re.search(rf"第\s*{next_no}\s*章", tail) or re.search(r"下一章|下章", tail):
        pass
    elif section and f"第 {number} 章" not in section and "末章" in section:
        pass
    else:
        problems.append({"rule": "H4", "level": "warn", "detail": "章末未预告下一章"})
    return problems


def check_source_table(chapter: str) -> list[dict]:
    for heading in re.finditer(r"^#{2,4}.{0,30}源码对照.{0,20}$", chapter, re.M):
        body = chapter[heading.end():]
        stop = re.search(r"^#{2,4}\s", body, re.M)
        block = body[:stop.start()] if stop else body[:4000]
        rows = [line for line in block.splitlines()
                if line.strip().startswith("|") and "---" not in line
                and "机制" not in line and "对应源码" not in line]
        if len(rows) >= 3:
            return []
        return [{
            "rule": "H5", "level": "fail",
            "detail": f"源码对照表只有 {len(rows)} 行，需 >= 3 行",
        }]
    return [{"rule": "H5", "level": "fail", "detail": "找不到「源码对照」小节"}]


def check_code_labels(chapter: str) -> list[dict]:
    problems = []
    for index, (lang, _body) in enumerate(CODE_BLOCK.findall(chapter), start=1):
        if not lang:
            problems.append({
                "rule": "H6", "level": "warn",
                "detail": f"第 {index} 个代码块没有标注语言",
            })
    return problems


def main() -> int:
    if len(sys.argv) < 3:
        print(json.dumps({"error": "usage: verify-chapter.py <tour-root> <chapter>"}))
        return 2
    tour_root = Path(sys.argv[1])
    number = int(sys.argv[2])

    chapter_path = tour_root / f"s{number:02d}.md"
    if not chapter_path.is_file():
        candidates = sorted(tour_root.glob(f"s{number:02d}-*.md"))
        if not candidates:
            print(json.dumps({"chapter": number, "passed": False,
                              "problems": [{"rule": "H0", "level": "fail",
                                            "detail": f"找不到 s{number:02d}.md"}]},
                             ensure_ascii=False))
            return 1
        chapter_path = candidates[0]

    chapter = chapter_path.read_text(encoding="utf-8", errors="replace")
    outline_path = tour_root / "outline.md"
    outline = outline_path.read_text(encoding="utf-8", errors="replace") if outline_path.is_file() else ""
    repo_root, setup_problems = load_outline_root(tour_root)

    problems: list[dict] = []
    problems += check_source_locations(chapter, repo_root, setup_problems)
    problems += check_glossary(chapter, tour_root)
    problems += check_mermaid(chapter)
    problems += check_flow(chapter, outline, number)
    problems += check_source_table(chapter)
    problems += check_code_labels(chapter)

    fails = [p for p in problems if p["level"] == "fail"]
    warns = [p for p in problems if p["level"] == "warn"]
    print(json.dumps({
        "chapter": number,
        "file": chapter_path.name,
        "passed": not fails,
        "fails": fails,
        "warns": warns,
    }, ensure_ascii=False, indent=2))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
