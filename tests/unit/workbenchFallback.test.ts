// 核对匹配、大纲、章节和终审各自的只读兜底范围。不根据任务列表推断来源。
// 同源替身只返回合成快照，不连接模型、不记录请求载荷。
import { deepStrictEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createMatchPort } from '../../apps/web/src/adapters/matching.ts'
import { createReviewPort } from '../../apps/web/src/adapters/review.ts'
import { createWritingPort } from '../../apps/web/src/adapters/writing.ts'

const REF = { id: 1, revision: 12 }
const BASE = { ...REF, package: '2', status: 'ready', job: null }
function stages(stage: number) {
  return Array.from({ length: 6 }, (_, index) =>
    index + 1 < stage ? 'confirmed' : index + 1 === stage ? 'in_progress' : 'locked',
  )
}
const ITEM = {
  id: 'gap',
  anchorId: 'd1-1',
  group: 'technical',
  rule: 'SAMPLE',
  risk: 'amber',
  reason: '请核对',
  missing: [],
  evidence: [],
  candidates: [],
  advice: '供货建议',
}
const MATCHES = {
  ...BASE,
  states: stages(2),
  ruleVersion: 1,
  materials: [],
  decisions: [],
  performanceScore: '0',
  deduction: '0',
  offer: { rows: [], parameters: [], omittedWan: '0', roundingAccepted: false },
  totals: {
    subtotalsWan: [],
    totalWan: '0',
    partsWan: '0',
    ratio: null,
    limitWan: null,
    roundingRequired: false,
  },
}
const NODE = {
  id: 'c1',
  parent: '',
  title: '合成目录',
  scores: [],
  assets: [],
  anchor: '',
  mode: 'text',
  mandatory: false,
}
const OUTLINE = {
  ...BASE,
  states: stages(3),
  nodes: [NODE],
  scores: [],
  assets: [],
  coverage: {
    total: 0,
    covered: 0,
    percent: '0',
    missing: [],
    mandatoryMissing: [],
    emptyTitles: [],
    ready: false,
  },
}
const SECTION = {
  ...NODE,
  version: 1,
  human: '人工编辑',
  draft: '候选内容',
  confirmed: false,
  history: [],
  hints: ['待核'],
  placeholders: [],
  fields: [],
}
const BOOK = { ...BASE, states: stages(4), totalWan: '0', rmbUpper: '零元整' }
const REPORT = {
  ...BASE,
  states: stages(6),
  inputRevision: REF.revision,
  proofId: 'a'.repeat(64),
  review: 17,
  summary: { open: 0, red: 0, closed: 0, legacy: 0 },
  checks: ['redlines', 'placeholders', 'consistency', 'deferred', 'diff'].map((kind) => ({
    kind,
    open: 0,
    red: 0,
    closed: 0,
  })),
  issues: [],
  brief: '简报',
  canExport: false,
  snapshot: null,
  formats: [],
  files: [],
}

function reader() {
  const queue: Response[] = []
  const unused = (): never => {
    throw new Error('不应发生会话变更')
  }
  const send: typeof fetch = async (path, options) => {
    equal(options?.mode, 'same-origin')
    equal(options?.cache, 'no-store')
    equal(options?.method ?? 'GET', 'GET')
    equal(String(path).endsWith('?revision=12'), true)
    const next = queue.shift()
    if (!next) throw new Error('额外请求')
    return next
  }
  const writing = createWritingPort(unused, send)
  return {
    read: [
      createMatchPort(unused, send).read,
      writing.outline,
      writing.sections,
      createReviewPort(unused, send).current,
    ],
    add: (value: unknown, status = 200) => queue.push(Response.json(value, { status })),
  }
}
function results(flag: object) {
  return [
    {
      ...MATCHES,
      findings: [
        { ...ITEM, ...flag },
        { ...ITEM, id: 'other', group: 'qualification' },
      ],
    },
    { ...OUTLINE, ...flag },
    { ...BOOK, sections: [SECTION, { ...SECTION, id: 'c2', ...flag }] },
    { ...REPORT, ...flag },
  ]
}

for (const [index, scope] of ['匹配项', '大纲', '章节', '本轮终审'].entries()) {
  test(scope + '兜底标志按当前回执读取，重算和旧回执不继承，正文与裁决不变', async () => {
    const { read, add } = reader()
    const current = read[index]
    if (!current) throw new Error('缺少读取入口')
    for (const flag of [{ fallback: true }, { fallback: false }, {}]) {
      const value = results(flag)[index]
      add(value)
      deepStrictEqual(await current(REF), value)
    }
  })
}

test('拒绝标志错型、越界字段、错版和无权限，禁止跨层级兜底标志', async () => {
  const { read, add } = reader()
  const misplaced = [
    { ...MATCHES, findings: [ITEM], fallback: true },
    { ...OUTLINE, nodes: [{ ...NODE, fallback: true }] },
    { ...BOOK, sections: [SECTION], fallback: true },
    { ...REPORT, checks: REPORT.checks.map((row) => ({ ...row, fallback: true })) },
  ]
  for (const [index, current] of read.entries()) {
    for (const flag of [
      { fallback: 1 },
      { fallback: null },
      { fallback: 'true' },
      { fallback: true, payload: '不可显示' },
    ]) {
      add(results(flag)[index])
      await rejects(current(REF))
    }
    add(misplaced[index])
    await rejects(current(REF))
    add({ ...results({ fallback: true })[index], revision: 11 })
    await rejects(current(REF))
    add({ code: 'FORBIDDEN', message: '非公开', detail: {} }, 403)
    await rejects(current(REF), /无权/)
  }
})
