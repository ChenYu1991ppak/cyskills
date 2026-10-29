---
name: source-tour
description: Turn a large codebase into a progressive, chapter-by-chapter source tour written for human readers. Use when the user asks to analyze a repository's source, break a big project into chapters, or produce learning docs from code.
disable-model-invocation: true
---

# 源码导览

把目标代码库变成一套按顺序阅读的分章节学习文档。产物落在目标仓库的 `docs/source-tour/`。

三个子命令由参数决定：

```
/source-tour              # 派活：读章状态 → 算出待办 → 派一批 → 回收 → 更新状态
/source-tour status       # 只读：汇总章状态，刷新 STATUS.md，不派任何 agent
/source-tour retry 7      # 重跑单章：把第 7 章重置为 pending 后交由派活流程
```

## 先定位

`ROOT` = 当前工作目录下的 `docs/source-tour`。**`ROOT/.state/` 下存在 `s*.json` 才算已开工**（空目录不算）；没有则走「第一次开工」。

开工前先看 `ROOT` 里已有什么：半成品（例如只有占位 `outline.md`）不算完成，按缺失的步骤补，不要从头重做已落盘且合格的部分。

## 第一次开工（仅当 `docs/source-tour/.state/` 不存在）

按顺序做，每步落盘后再做下一步：

1. **包级地图**：产出 `_map/package-map.md`。**必须带 `--out` 落盘**，并在派 surveyor 前确认文件存在：

   ```bash
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/package-map.py <目标仓库根> --out docs/source-tour/_map/package-map.md
   test -s docs/source-tour/_map/package-map.md || echo "地图未落盘，重跑"
   ```

   不要自己读源码代替这一步，也不要用管道截断输出代替落盘。
2. **候选机制簇**：把地图交给 `surveyor`，产出 `_map/candidates.md`（簇名 + 涉及路径 + 为什么是一个独立机制）。
3. **章节简报**：对每个候选簇并行 spawn `scout`，产出 `_briefs/cNN-<slug>.md`（可读路径、关键符号、预计机制数、与其他簇的依赖）。**簇是勘探单位，不是章**。
4. **大纲与术语表**：把简报交回 `surveyor`，按 `references/chaptering.md` 把簇合并成递进章节（通常 10–20 章，硬上限 25），产出 `outline.md`（每章含吸收簇与章节预算）、`术语表.md`、`00-architecture.md`、`章节索引.md`、`README.md`。

   `outline.md` **头部必须有一行** `目标项目根路径：\`/abs/path\``（绝对路径）。`verify-chapter.py` 靠它校验正文里每个 `path:line`；缺了这行，H1 会直接判定整章不合格。产出后立刻自检：

   ```bash
   grep -n "目标项目根路径" docs/source-tour/outline.md
   ```

5. **停下**，把大纲表打印给用户确认。**确认前不进入生产。**

用户确认大纲后，先建状态再开跑（章数取自大纲）：

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py docs/source-tour init 1..<N>
```

## 生产（`/source-tour`，或大纲确认后的默认路径）

**第一步永远是待办计算，不是回忆进度**：

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/pending.py docs/source-tour --batch 5
```

它输出本批该跑的章号（JSON）。照单执行，不要增删——该跑哪些章由脚本按 `.state/` 决定。

**输出里 `"stop_after_batch": true` 是硬性停止信号。** 做完 `batch` 里这些章、刷新完状态、报告完本批结果，就必须结束这次调用，**不许再跑一次 `pending.py` 接着派活**——即使 `remaining_after_this_batch` 大于 0。继续推进是用户敲下一次 `/source-tour` 时的事。

**Agent 调用是异步的**：返回「launched」不等于完成。**派出任何一批 subagent 后，禁止结束回合**——用 Bash 轮询等待（`sleep 60` 后查产物是否落盘、报告尾行是否合格），全部到齐才进入下一步。在 `-p` 模式下结束回合 = 会话终止 = 在飞的 subagent 全部被杀。单关等待超过 60 分钟视为该子 agent 死亡：重派该关一次，再失败按章失败处理。

对每批并行 spawn 一条流水线，**每步都是一个全新 subagent**：

1. `author` → 写 `sNN.md`，把章状态置为 `writing`，完成后置 `written`
2. `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/verify-chapter.py docs/source-tour NN` → 不过则回到第 1 步（重试时在委派里把章节预算减半）
3. **并行**派两个互不通信的 subagent：
   - `reviewer` → 写 `_review/review-sNN.md`（读者视角 + 章内自洽，P0）
   - `fact-checker` → 写 `_review/fact-sNN.md`（断言 vs 源码，FAIL）
   两者都回来后**先验报告合格性再置 `reviewed`**：review 必须有 `P0 条数：N　P1 条数：M` 尾行；fact 必须有 `已核 K 条，FAIL N 条` 尾行且 **K > 0**（「已核 0 条」的骨架 = 子 agent 中途死亡，重派该关，不重派整章）。返回值不能替代报告文件——文件缺失或无尾行一律重派。
4. 若审校有 **P0 或 P1**、或事实核对有 FAIL → 再派一次 `author` 修订（两份报告一起给它，**P0/FAIL/P1 全部要修**，忽略「读者困惑」与「存疑」），修订后重跑第 2 步校验，通过则置 `verified`。P1 是风格违规（`style-guide.md` 是产物的必要要求），不是可选项。

机械校验管「位置存在、格式合法」，fact-checker 管「引用的那几行是否真的支持论断」，reviewer 管「人读起来卡不卡、章内是否自洽」——三者不可互相替代。

每次状态变更都走脚本，不要手改 `.state/`：

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py docs/source-tour set NN writing
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py docs/source-tour fail NN --error "..."
```

**断点续跑**：批内章节状态不是 `pending` 时（上一个进程中断留下的），从状态对应的环节进入，不从头重跑——`writing`/`written`：章节文件已存在则直接从第 2 步机械校验开始（不存在才重派 author）；`checked`/`reviewed`：核对 `_review/` 两份报告是否齐备且尾行合格，缺哪份补派哪关，齐了按 P0/FAIL 决定修订或直接复验收尾。

单章失败重试 2 次（共 3 次尝试）后置 `failed`，继续下一章，不中断整批。失败章在 `pending.py` 输出里不再出现；要重跑用 `/source-tour retry NN`。

**门禁由脚本强制**：`state.py set NN reviewed/verified` 会自查两份把关报告存在且尾行合格（review 有 `P0 条数`、fact 有 `已核 K 条` 且 K>0），不合格直接拒绝并返回原因——被拒时去重派对应的关，不要用 `--force` 绕过（那是人工补救专用）。等待中的把关报告超 60 分钟未落盘视为该子 agent 死亡，重派一次；重派后原版又交卷属正常，两份报告后写覆盖，以最后落盘的为准。

**一批做完就停**，刷新状态、报告本批结果，等用户敲下一次 `/source-tour`。

状态变更只走脚本。审校 agent 没有 `Bash` 工具是有意的；如果它报告「我手写了 `.state/sNN.json`」，用 `state.py set` 覆盖回去，章状态永远以脚本为准。

### 可选：用 workflow 一次跑完一批

如果本会话可用 `Workflow` 工具，且用户明确要求（`ultracode` 或直接说「用 workflow」），可以改用它执行同一批：

```
Workflow({ name: "source-tour:produce", args: { tourRoot, chapters: <pending.py 输出的 batch>, pluginRoot } })
```

它在内部对每章跑「作者 → 机械校验 → 审校 → 修订」的 pipeline，卡住的章只丢自己那一支，不影响整批；中途中断可用 `resumeFromRunId` 续跑。**返回后仍然要更新章状态并跑 `status.py`**——workflow 不写 `.state/`。

没有 workflow 时用上面的手动流程，两者产物完全一致。

## 每次派活后必须做

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/status.py docs/source-tour
```

它会重写 `STATUS.md`（章号 / 状态 / 字数 / 耗时 / 重试次数 / 最后错误）。把表格在会话里也打印一份。

## 进度监控与定期汇报

一批要跑几十分钟。用户如果要求「定期汇报进展」，或批次以后台进程方式运行，按以下协议执行：

1. **后台跑批**（会话要空出来监控时）：生产段可作为独立后台进程启动——
   `nohup claude -p "/source-tour" --max-turns 200 >> docs/source-tour/_log/batch.log 2>&1 &`
   ——或用宿主的后台任务机制。注意：调度会话自己前台跑批时无法同时汇报，二者取一。
2. **武装定时监控**：若宿主有定时任务工具（如 CronCreate），建一个 **5–10 分钟**周期任务，提示词固定为：

   > 运行 `python3 <插件>/scripts/progress.py <tour-root>`，向用户汇报增量输出；当前批全部章节到达终态（verified/failed）或批次进程已退出时，汇报批次总结并删除本定时任务。

3. **监控只读磁盘**：`progress.py` 自动对比上次快照（`.state/.progress.json`），只打印变化——状态流转、新增/更新的产物、把关报告尾行计数（P0 数 / 已核 K 条 FAIL N 条），尾行带一行总结。首次运行建基线；`--reset` 重建。
4. **监控方纪律**：不 spawn 任何内容角色、不读章节全文、不进目标仓库源码——它是仪表盘，不是工人。发现异常（子 agent 长时间无产物、状态与磁盘不符）只向用户报告，处置由用户决定。

## 全部章节 verified 后

按顺序做两件收尾，然后交付：

1. **裁定待定术语**：`grep -n "（待定）" docs/source-tour/术语表.md`。对每一条判断「收（确认并去掉标记）」还是「删（描述性短语或教学叫法不必入表）」，派一次 `surveyor` 做这个裁定——它是术语表的拥有者。裁定完再跑一遍 `verify-chapter.py` 确认没有新增 fail。
2. **生成 `run-report.md`**：成功章、失败章、跳过章、正文总行数、P0 类型分布、建议抽样章节（随机 5 章 + 全部 failed）。

之后才刷新 `STATUS.md` 并汇报。

## 硬约束

- **不读目标源码做内容判断**：所有源码事实由 `author` / `scout` 在预算内读取；主会话只读 `docs/source-tour/` 下的产物。
- **不绕过脚本**：待办、机械校验、状态刷新三件事一律调脚本，不靠判断。
- **不并行超过一批**：批次大小由 `pending.py --batch` 决定，不要在一次回复里派两批。
- **每次 tick 之间可以 `/clear`**：状态全在磁盘，清上下文不丢任何东西。
