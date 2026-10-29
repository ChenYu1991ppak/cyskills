#!/usr/bin/env bash
# 端点自检：在临时目录里造一个最小 tour，验证脚本链路与校验规则。
# 用法: bash scripts/selftest.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FIXTURE="$(mktemp -d)"
trap 'rm -rf "$FIXTURE"' EXIT

pass=0
fail=0

ok()   { printf '  ok   %s\n' "$1"; pass=$((pass + 1)); }
bad()  { printf '  FAIL %s\n' "$1"; fail=$((fail + 1)); }

expect() { # expect <desc> <want-exit> <command...>
  local desc="$1" want="$2"; shift 2
  local got=0
  "$@" >/dev/null 2>&1 || got=$?
  if [ "$got" -eq "$want" ]; then ok "$desc"; else bad "$desc (exit $got, want $want)"; fi
}

echo "fixture: $FIXTURE"
mkdir -p "$FIXTURE/repo/src" "$FIXTURE/tour/.state" "$FIXTURE/tour/_map" "$FIXTURE/tour/_briefs"
printf '{"name":"mini","dependencies":{"a":"1"}}\n' > "$FIXTURE/repo/package.json"
printf '# Mini\n' > "$FIXTURE/repo/README.md"
printf '// 1\n// 2\nexport function alpha() {}\n' > "$FIXTURE/repo/src/a.ts"
printf '目标项目根路径：%s\n\n## 1. 核心\n\n- **延伸基础章**：—\n\n## 2. 二章\n\n- **延伸基础章**：第 1 章\n' \
  "$FIXTURE/repo" > "$FIXTURE/tour/outline.md"
printf '# 术语表\n\n**Alpha**:\n测试符号。\n' > "$FIXTURE/tour/术语表.md"

cat > "$FIXTURE/tour/s01.md" <<'EOF'
# 第 1 章 核心

这是项目的最小核心。

**Alpha** 是测试符号，见 `src/a.ts:3`。

```mermaid
flowchart TB
    A[开始] --> B[结束]
```

## 小结

下一章再讲。
## 源码对照

| 机制 | 对应源码位置 | 教学版差异概括 |
|---|---|---|
| Alpha | `src/a.ts:3` | 无 |
| Beta | `src/a.ts:1` | 无 |
| Gamma | `src/a.ts:2` | 无 |
EOF

cat > "$FIXTURE/tour/s02.md" <<'EOF'
# 第 2 章 越界

承接第 1 章。

## 源码对照

| 机制 | 对应源码位置 | 教学版差异概括 |
|---|---|---|
| A | `src/a.ts:99` | x |
| B | `src/a.ts:1` | x |
| C | `src/a.ts:2` | x |

```mermaid
notadiagram
  A --> B
```
EOF

echo "package-map"
expect "生成包级地图" 0 python3 "$HERE/package-map.py" "$FIXTURE/repo" --out "$FIXTURE/tour/_map/package-map.md"
grep -qi 'mini' "$FIXTURE/tour/_map/package-map.md" && ok "地图含包名" || bad "地图缺包名"

echo "verify-chapter"
expect "合规章通过" 0 python3 "$HERE/verify-chapter.py" "$FIXTURE/tour" 1
expect "越界章被打回" 1 python3 "$HERE/verify-chapter.py" "$FIXTURE/tour" 2
expect "缺失章被打回" 1 python3 "$HERE/verify-chapter.py" "$FIXTURE/tour" 9
out2="$(python3 "$HERE/verify-chapter.py" "$FIXTURE/tour" 2 2>/dev/null || true)"
case "$out2" in
  *行号越界*) ok "检出越界行号" ;;
  *) bad "未检出越界行号" ;;
esac

echo "hardening"
rm -rf "$FIXTURE/noroot" && mkdir -p "$FIXTURE/noroot"
printf '# 第 1 章 x\n\n见 `a.ts:3`。\n\n## 源码对照\n\n| 机制 | 对应源码位置 | 教学版差异概括 |\n|---|---|---|\n| a | `a.ts:1` | x |\n| b | `a.ts:2` | x |\n| c | `a.ts:3` | x |\n' > "$FIXTURE/noroot/s01.md"
printf '# 大纲\n\n没有根路径。\n' > "$FIXTURE/noroot/outline.md"
expect "缺仓库根路径即打回" 1 python3 "$HERE/verify-chapter.py" "$FIXTURE/noroot" 1
rm -rf "$FIXTURE/noroot"

echo "state / pending / status"
expect "初始化章节状态" 0 python3 "$HERE/state.py" "$FIXTURE/tour" init 1..4
expect "置为写作中" 0 python3 "$HERE/state.py" "$FIXTURE/tour" set 2 writing
expect "记录失败" 0 python3 "$HERE/state.py" "$FIXTURE/tour" fail 3 --error "预算读超"

echo "把关报告门禁"
expect "无报告时拒绝 reviewed" 1 python3 "$HERE/state.py" "$FIXTURE/tour" set 1 reviewed
mkdir -p "$FIXTURE/tour/_review"
printf '# 评审 s01\n\n---\nP0 条数：0\n' > "$FIXTURE/tour/_review/review-s01.md"
expect "评审报告缺P1尾行被拒" 1 python3 "$HERE/state.py" "$FIXTURE/tour" set 1 reviewed
printf '# 评审 s01\n\n---\nP0 条数：0　P1 条数：2\n' > "$FIXTURE/tour/_review/review-s01.md"
printf '# 事实核对 s01\n\n---\n已核 0 条，FAIL 0 条\n' > "$FIXTURE/tour/_review/fact-s01.md"
expect "骨架存根(已核0条)被拒" 1 python3 "$HERE/state.py" "$FIXTURE/tour" set 1 reviewed
printf '# 事实核对 s01\n\n---\n已核 12 条，FAIL 1 条\n' > "$FIXTURE/tour/_review/fact-s01.md"
expect "报告齐备后放行 reviewed" 0 python3 "$HERE/state.py" "$FIXTURE/tour" set 1 reviewed
expect "报告齐备后放行 verified" 0 python3 "$HERE/state.py" "$FIXTURE/tour" set 1 verified
printf '# 评审 s04\n\n---\nP0 条数：0　P1 条数：0\n' > "$FIXTURE/tour/_review/review-s04.md"
printf '# 事实核对 s04\n\n---\n已核 8 条，FAIL 0 条\n' > "$FIXTURE/tour/_review/fact-s04.md"
expect "标记四章完成但无文件" 0 python3 "$HERE/state.py" "$FIXTURE/tour" set 4 verified

batch="$(python3 "$HERE/pending.py" "$FIXTURE/tour" --batch 3)"
echo "$batch" | grep -q '"total": 4' && ok "待办统计总章数" || bad "待办统计错：$batch"
echo "$batch" | grep -q '"done": 1' && ok "待办统计已完成数" || bad "已完成数错：$batch"
echo "$batch" | grep -q '"inconsistent": \[4\]' && ok "检出状态与磁盘不符" || bad "未检出状态与磁盘不符：$batch"
echo "$batch" | grep -q '"stop_after_batch": true' && ok "输出批次停止信号" || bad "缺批次停止信号：$batch"
echo "$batch" | grep -q '"batch": \[2, 3, 4\]' && ok "待办按序补完在途章" || bad "待办顺序错：$batch"

expect "刷新 STATUS" 0 python3 "$HERE/status.py" "$FIXTURE/tour"
grep -q '完成 1/4' "$FIXTURE/tour/STATUS.md" && ok "STATUS 有完成计数" || bad "STATUS 缺计数"
grep -q '预算读超' "$FIXTURE/tour/STATUS.md" && ok "STATUS 记录错误" || bad "STATUS 丢错误"
grep -q '状态异常' "$FIXTURE/tour/STATUS.md" && ok "STATUS 标注状态异常" || bad "STATUS 未标注状态异常"

echo "progress"
python3 "$HERE/progress.py" "$FIXTURE/tour" >/dev/null
python3 "$HERE/state.py" "$FIXTURE/tour" set 2 written >/dev/null
prog="$(python3 "$HERE/progress.py" "$FIXTURE/tour")"
case "$prog" in
  *"状态 s02"*"→ written"*) ok "增量报告检出状态流转" ;;
  *) bad "增量报告漏检状态流转：$prog" ;;
esac
prog2="$(python3 "$HERE/progress.py" "$FIXTURE/tour")"
case "$prog2" in
  无变化*) ok "无变化时静默" ;;
  *) bad "无变化时误报：$prog2" ;;
esac
case "$prog2" in
  *"总结: verified"*) ok "带总结行" ;;
  *) bad "缺总结行：$prog2" ;;
esac

echo
echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ]
