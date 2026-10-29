export const meta = {
  name: 'produce',
  description: 'Produce one batch of source-tour chapters: author, verify, review, revise',
  phases: [
    { title: 'Author', detail: 'one author per chapter, reading only its chapter budget' },
    { title: 'Verify', detail: 'mechanical checks via verify-chapter.py' },
    { title: 'Review', detail: 'reader-perspective P0 review + source fact-check, in parallel' },
    { title: 'Revise', detail: 'fix P0 and FAIL findings only' },
  ],
}

// args: { tourRoot, chapters: [7,8,9], pluginRoot }
const tourRoot = args.tourRoot
const chapters = args.chapters
const pluginRoot = args.pluginRoot

const AUTHOR_RESULT = {
  type: 'object',
  properties: {
    chapter: { type: 'integer' },
    lines: { type: 'integer' },
    filesRead: { type: 'array', items: { type: 'string' } },
    newTerms: { type: 'array', items: { type: 'string' } },
    stuck: { type: 'string', description: 'Empty unless the author could not proceed' },
  },
  required: ['chapter', 'lines', 'filesRead'],
}

const VERIFY_RESULT = {
  type: 'object',
  properties: {
    passed: { type: 'boolean' },
    fails: { type: 'array', items: { type: 'string' } },
    warns: { type: 'array', items: { type: 'string' } },
  },
  required: ['passed', 'fails'],
}

const REVIEW_RESULT = {
  type: 'object',
  properties: {
    p0Count: { type: 'integer' },
    p0: { type: 'array', items: { type: 'string' } },
    p1Count: { type: 'integer' },
    p1: { type: 'array', items: { type: 'string' } },
  },
  required: ['p0Count', 'p0', 'p1Count', 'p1'],
}

const FACTCHECK_RESULT = {
  type: 'object',
  properties: {
    failCount: { type: 'integer' },
    fails: { type: 'array', items: { type: 'string' } },
    checkedCount: { type: 'integer' },
  },
  required: ['failCount', 'fails'],
}

const nn = (n) => String(n).padStart(2, '0')

phase('Author')

const results = await pipeline(
  chapters,

  // Stage 1 — write the chapter
  async (chapter) => {
    const out = await agent(
      `你是 source-tour 插件的 author 角色。读 ${pluginRoot}/agents/author.md 并严格执行。\n\n` +
        `【输出根目录】${tourRoot}\n【章号】${chapter}\n【本轮】撰写\n\n` +
        `章节预算、延伸基础章、新增机制与**吸收簇**见 ${tourRoot}/outline.md 中第 ${chapter} 章那一节。\n` +
        `简报读「吸收簇」列出的那些：${tourRoot}/_briefs/c*-*.md（一章可能吸收多份）。\n` +
        `必读：${pluginRoot}/references/hard-rules.md 与 ${pluginRoot}/references/chapter-template.md。\n` +
        `写完后运行 python3 ${pluginRoot}/scripts/verify-chapter.py ${tourRoot} ${chapter}，` +
        `按 fails 逐条修到 passed 为 true 再回报。`,
      { label: `author-s${nn(chapter)}`, phase: 'Author', schema: AUTHOR_RESULT, agentType: 'source-tour:author' }
    )
    return { chapter, author: out }
  },

  // Stage 2 — mechanical verification (cheap, script-driven)
  async (prev) => {
    if (!prev || !prev.author) return null
    const verdict = await agent(
      `只做一件事：运行 \`python3 ${pluginRoot}/scripts/verify-chapter.py ${tourRoot} ${prev.chapter}\`，` +
        `把输出 JSON 的 passed、fails、warns 原样结构化回报。不要修改任何文件、不要建议修改。`,
      { label: `verify-s${nn(prev.chapter)}`, phase: 'Verify', schema: VERIFY_RESULT, effort: 'low' }
    )
    return { ...prev, verify: verdict }
  },

  // Stage 3 — reader review + source fact-check in parallel (skip if mechanical check failed)
  async (prev) => {
    if (!prev || !prev.verify || !prev.verify.passed) return null
    const [review, factcheck] = await parallel([
      () =>
        agent(
          `你是 source-tour 插件的 reviewer 角色。读 ${pluginRoot}/agents/reviewer.md 与 ` +
            `${pluginRoot}/references/review-checklist.md 并严格执行。\n\n` +
            `【输出根目录】${tourRoot}\n【待审章节】${tourRoot}/s${nn(prev.chapter)}.md\n` +
            `另可读 ${tourRoot}/术语表.md 与 ${tourRoot}/章节索引.md。不要把「读者困惑」升级成 P0。`,
          { label: `review-s${nn(prev.chapter)}`, phase: 'Review', schema: REVIEW_RESULT, agentType: 'source-tour:reviewer' }
        ),
      () =>
        agent(
          `你是 source-tour 插件的 fact-checker 角色。读 ${pluginRoot}/agents/fact-checker.md 并严格执行。\n\n` +
            `【输出根目录】${tourRoot}\n【待核章节】${tourRoot}/s${nn(prev.chapter)}.md\n` +
            `目标仓库根路径见 ${tourRoot}/outline.md 头部。只反驳有源码证据的断言，查不到的记存疑。`,
          { label: `factcheck-s${nn(prev.chapter)}`, phase: 'Review', schema: FACTCHECK_RESULT, agentType: 'source-tour:fact-checker' }
        ),
    ])
    return { ...prev, review, factcheck }
  },

  // Stage 4 — revise when P0, P1 or FAIL exists (all must be fixed)
  async (prev) => {
    if (!prev) return null
    const p0 = prev.review ? prev.review.p0Count : 0
    const p1 = prev.review ? (prev.review.p1Count ?? 0) : 0
    const fail = prev.factcheck ? prev.factcheck.failCount : 0
    if (p0 === 0 && p1 === 0 && fail === 0) return prev
    const revised = await agent(
      `你是 source-tour 插件的 author 角色，本轮是**修订**。读 ${pluginRoot}/agents/author.md 并严格执行。\n\n` +
        `【输出根目录】${tourRoot}\n【章号】${prev.chapter}\n【本轮】修订\n\n` +
        `评审意见：${tourRoot}/_review/review-s${nn(prev.chapter)}.md（P0 与 P1 全部要修；「读者困惑」忽略。P1 是风格违规，修前重读 ${pluginRoot}/references/style-guide.md 对应条目）。\n` +
        `事实核对：${tourRoot}/_review/fact-s${nn(prev.chapter)}.md（只修 FAIL 项；修前必须重读被引用的源码行，存疑项忽略）。\n` +
        `回报里逐条列「条目 → 处置」。修完运行 python3 ${pluginRoot}/scripts/verify-chapter.py ${tourRoot} ${prev.chapter}，确认仍 passed。`,
      { label: `revise-s${nn(prev.chapter)}`, phase: 'Revise', schema: AUTHOR_RESULT, agentType: 'source-tour:author' }
    )
    return { ...prev, revised }
  }
)

const clean = results.filter(Boolean)
const written = clean.filter((r) => r.author)
const verified = clean.filter((r) => r.verify && r.verify.passed)
const needsRevise = clean.filter(
  (r) =>
    (r.review && (r.review.p0Count > 0 || (r.review.p1Count ?? 0) > 0)) ||
    (r.factcheck && r.factcheck.failCount > 0)
)

log(
  `本批 ${chapters.length} 章：产出 ${written.length}，机械校验通过 ${verified.length}，` +
    `有 P0/P1/FAIL 待修 ${needsRevise.length}`
)

return {
  batch: chapters,
  written: written.map((r) => r.chapter),
  verified: verified.map((r) => r.chapter),
  failed: chapters.filter((c) => !verified.some((r) => r.chapter === c)),
  p0: clean
    .filter((r) => r.review && r.review.p0Count > 0)
    .map((r) => ({ chapter: r.chapter, count: r.review.p0Count, items: r.review.p0 })),
  p1: clean
    .filter((r) => r.review && (r.review.p1Count ?? 0) > 0)
    .map((r) => ({ chapter: r.chapter, count: r.review.p1Count, items: r.review.p1 })),
  factFails: clean
    .filter((r) => r.factcheck && r.factcheck.failCount > 0)
    .map((r) => ({ chapter: r.chapter, count: r.factcheck.failCount, items: r.factcheck.fails })),
  details: clean.map((r) => ({
    chapter: r.chapter,
    lines: r.author ? r.author.lines : null,
    fails: r.verify ? r.verify.fails : [],
    warns: r.verify ? r.verify.warns : [],
  })),
}
