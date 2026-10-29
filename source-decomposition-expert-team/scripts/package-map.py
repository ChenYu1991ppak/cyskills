#!/usr/bin/env python3
"""包级地图：不调用语言模型，机械提取仓库的包结构与规模。

用法: python3 package-map.py <repo-root> [--depth N] [--out PATH]

输出 Markdown：每个包一行，含路径、源文件数、入口文件、README 首标题、依赖数。
这是测绘阶段的唯一初始事实来源——surveyor 不读源码，只读这份地图。
"""

from __future__ import annotations
import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

MANIFESTS = {
    "package.json": "node",
    "pyproject.toml": "python",
    "setup.py": "python",
    "go.mod": "go",
    "Cargo.toml": "rust",
    "pom.xml": "java",
    "build.gradle": "java",
    "Gemfile": "ruby",
}
SOURCE_EXT = {
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".go", ".rs",
    ".java", ".kt", ".rb", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".swift",
}
SKIP_DIRS = {
    "node_modules", ".git", "dist", "build", "target", "vendor", ".venv",
    "venv", "__pycache__", ".next", "coverage", "out", ".turbo", ".cache",
}


def manifest_kind(path: Path) -> str | None:
    for name, kind in MANIFESTS.items():
        if (path / name).is_file():
            return kind
    return None


def find_packages(root: Path, max_depth: int) -> list[Path]:
    found: list[Path] = []
    root_resolved = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        current = Path(dirpath)
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        depth = len(current.resolve().relative_to(root_resolved).parts)
        if depth >= max_depth:
            dirnames[:] = []
        if manifest_kind(current):
            found.append(current)
    return sorted(found, key=lambda p: str(p.relative_to(root)))


def count_sources(pkg: Path, root: Path) -> tuple[int, int]:
    files = lines = 0
    for dirpath, dirnames, filenames in os.walk(pkg):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            if Path(name).suffix in SOURCE_EXT:
                files += 1
                try:
                    with open(Path(dirpath) / name, "rb") as fh:
                        lines += fh.read().count(b"\n")
                except OSError:
                    pass
    return files, lines


def first_heading(readme: Path) -> str:
    try:
        for line in readme.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("#"):
                return line.lstrip("# ").strip()[:100]
    except OSError:
        pass
    return ""


def entry_files(pkg: Path) -> list[str]:
    names = []
    for candidate in ("index.ts", "index.tsx", "main.ts", "index.js", "main.py",
                      "__init__.py", "main.go", "mod.rs", "lib.rs", "index.mjs"):
        if (pkg / candidate).is_file():
            names.append(candidate)
    src = pkg / "src"
    if src.is_dir():
        for candidate in ("index.ts", "index.tsx", "main.ts", "index.js", "index.mjs"):
            if (src / candidate).is_file():
                names.append(f"src/{candidate}")
    return names[:3]


def dependency_count(pkg: Path) -> int:
    pj = pkg / "package.json"
    if not pj.is_file():
        return 0
    try:
        data = json.loads(pj.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    total = 0
    for key in ("dependencies", "peerDependencies", "devDependencies"):
        value = data.get(key)
        if isinstance(value, dict):
            total += len(value)
    return total


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo_root")
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--out")
    args = parser.parse_args()

    root = Path(args.repo_root).resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2

    packages = find_packages(root, args.depth)
    rows = []
    ext_counter: Counter[str] = Counter()
    for pkg in packages:
        files, lines = count_sources(pkg, root)
        rel = pkg.relative_to(root).as_posix()
        if rel == ".":
            rel = "."
        readme = ""
        for name in ("README.md", "README.zh.md", "README.rst", "README"):
            if (pkg / name).is_file():
                readme = first_heading(pkg / name)
                break
        rows.append({
            "path": rel,
            "kind": manifest_kind(pkg) or "?",
            "files": files,
            "lines": lines,
            "entries": entry_files(pkg),
            "readme": readme,
            "deps": dependency_count(pkg),
        })

    total_files = total_lines = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            suffix = Path(name).suffix
            if suffix in SOURCE_EXT:
                total_files += 1
                ext_counter[suffix] += 1
                try:
                    with open(Path(dirpath) / name, "rb") as fh:
                        total_lines += fh.read().count(b"\n")
                except OSError:
                    pass

    lines_out = [
        "# 包级地图",
        "",
        f"- 仓库根：`{root}`",
        f"- 识别到的包：**{len(rows)}**",
        f"- 源码文件合计：**{total_files}**（{total_lines:,} 行）",
        f"- 源码类型分布：{', '.join(f'`{k}` {v}' for k, v in ext_counter.most_common(8))}",
        "",
        "## 包清单",
        "",
        "| 路径 | 类型 | 源文件 | 行数 | 入口 | 依赖数 | README 首标题 |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        entries = ", ".join(f"`{e}`" for e in row["entries"]) or "—"
        readme = row["readme"].replace("|", "\\|") or "—"
        lines_out.append(
            f"| `{row['path']}` | {row['kind']} | {row['files']} | {row['lines']:,} | "
            f"{entries} | {row['deps']} | {readme} |"
        )

    lines_out += [
        "",
        "## 给测绘的提示",
        "",
        "- 上表只说明「每个包有多大、入口在哪」，**不说明它解决什么痛点**——那要靠 `scout` 出简报。",
        "- 单包源文件数超过 150 的，一个包通常撑得起 1–3 个机制簇。",
        "- README 首标题为空或千篇一律时，不要从它推断机制，直接派 `scout`。",
    ]

    text = "\n".join(lines_out) + "\n"
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
