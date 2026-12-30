// 仅用合成的同名问题核对终审定位、来源和返回，不请求真实文件。
// 回执与位置须逐项相符，不能仅凭提示文案或顺序跳转。
import { deepEqual, equal, notEqual, ok, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import type { Clause, Tender } from '../../apps/web/src/application/interpret.ts'
import { remedyPath, resolveRemedy, returnIssue } from '../../apps/web/src/application/remedy.ts'
import type { Issue, Report } from '../../apps/web/src/application/review.ts'
import type { Book, Section } from '../../apps/web/src/application/sections.ts'

function gap(id: string, section: string, row = 3, column = 1): Issue {
  return {
    id,
    kind: 'placeholders',
    rule: 'PLACEHOLDER',
    title: '正文存在待补充项，请核对。',
    stage: 4,
    risk: 'amber',
    state: 'open',
    section,
    row,
    column,
    anchorId: '',
    finding: '',
    hint: '',
    waiver: null,
  }
}
const template = gap('p1', 'form', 2, 0)
const key = gap('p2', 'indicators')
const technical = gap('p3', 'deviation')
const report: Report = {
  id: 7,
  revision: 31,
  inputRevision: 31,
  review: 80,
  status: 'ready',
  package: 'lot-2',
  proofId: 'a'.repeat(64),
  states: ['confirmed', 'confirmed', 'confirmed', 'confirmed', 'confirmed', 'in_progress'],
  issues: [template, key, technical],
  summary: { open: 3, closed: 0, red: 0, legacy: 3 },
  checks: [],
  brief: '',
  job: null,
  snapshot: null,
  canExport: true,
  formats: [],
  files: [],
}
const path = '/projects/7/stages/4'
test('同版换扫描、改包、跨项目或同坐标不同问题不能复用整改定位', () => {
  const link = remedyPath(path, report, key)
  for (const change of [{ review: 81 }, { package: 'lot-1' }, { id: 8 }, { proofId: 'b'.repeat(64) }])
    notEqual(remedyPath(path, { ...report, ...change }, key), link)
  notEqual(remedyPath(path, report, { ...key, id: 'p4' }), link)
  equal(link.includes(key.title), false)
})

const miss = '【待补充：核对对应条款及偏离依据】'
const same = '表头\r\n' + miss + '\r\n' + miss + '｜' + miss
function section(issue: Issue, mode: Section['mode'], human: string, anchor = ''): Section {
  return {
    id: issue.section,
    mode,
    human,
    anchor,
    confirmed: true,
    version: 1,
    parent: '',
    title: '核对',
    scores: [],
    assets: [],
    mandatory: true,
    draft: '',
    history: [],
    hints: [],
    placeholders: [],
    fields: [],
  }
}
const scope = {
  id: report.id,
  revision: report.revision,
  package: report.package,
  states: report.states,
  job: null,
}
const form = section(template, 'template', '范本\r单位：【待补充：单位】', 'source-1')
const book: Book = {
  ...scope,
  status: 'confirmed',
  totalWan: '0.00',
  rmbUpper: '零元',
  sections: [form, section(key, 'key', same), section(technical, 'technical', same)],
}
const clause: Clause = {
  id: form.anchor,
  anchorId: form.anchor,
  confirmed: true,
  table: 'templates',
  section: 'sec-02',
  chapter: '第二章',
  document: 1,
  number: '2',
  page: 1,
  bbox: { x0: 0, y0: 0, x1: 1, y1: 1 },
  source: 'rule',
  text: '范本',
  original: '范本',
  template: '范本',
  fields: ['单位'],
  package: '',
  risk: 'amber',
  confidence: '99',
  critical: false,
  star: false,
  uncertain: false,
}
function tender(templates: Clause[]): Tender {
  return {
    ...scope,
    status: 'ready',
    packages: [{ ref: scope.package, name: '本包' }],
    tenderCode: '',
    maxBidLimitWan: null,
    tables: { metadata: [], redlines: [], scoring: [], qualification: [], supply: [], templates },
    changes: [],
  }
}
function hash(item: Issue, current = report) {
  return new URL(remedyPath(path, current, item), 'http://127.0.0.1').hash
}
function visit(item: Issue, stage: number, templates = [clause], current = report, copy = book) {
  return resolveRemedy(
    current,
    hash(item, current),
    stage,
    { doc: tender(templates), book: copy },
    async () => copy,
  )
}
test('段落第 2 行不取第零列，核验唯一范本锚点，跨阶段后按问题号返回', async () => {
  const result = await visit(template, 4)
  equal(result.spot?.text, '单位：【待补充：单位】')
  equal(result.spot?.before, '范本\n')
  equal(result.anchor, clause.anchorId)
  const link = remedyPath('/projects/7/stages/1', report, template)
  const via = new URL(link, 'http://127.0.0.1').hash
  const ref = await resolveRemedy(report, via, 1, { doc: tender([clause]) }, async () => book)
  equal(ref.anchor, clause.anchorId)
  const back = remedyPath('/projects/7/stages/6', report, ref.issue)
  equal(
    returnIssue({ ...report, issues: [technical, key, template] }, new URL(back, 'http://127.0.0.1').hash),
    template,
  )
})
test('同文两章和相邻同文单元格只选目标坐标，原文空行与全角分隔符合预期', async () => {
  for (const [item, group] of [
    [key, 'redlines'],
    [technical, 'technical'],
  ] as const) {
    const here = await visit(item, 4)
    equal(here.spot?.before, '表头\n' + miss + '\n')
    equal(here.spot?.text, miss)
    equal(here.spot?.after, '｜' + miss)
    const cross = await visit(item, 2)
    equal(cross.group, group)
    equal(returnIssue({ ...report, issues: [technical, template, key] }, hash(item)), item)
  }
  const next = { ...technical, column: 2 }
  const copy = { ...book, sections: [section(next, 'technical', '表头\n\n' + miss + '｜' + miss)] }
  const other = await visit(next, 4, [], { ...report, issues: [next] }, copy)
  equal(other.spot?.before, '表头\n\n' + miss + '｜')
  equal(other.spot?.after, '')
})
test('范本来源缺失、歧义、未确认或非本包时不直达，不推断单位', async () => {
  for (const rows of [
    [],
    [clause, clause],
    [{ ...clause, confirmed: false }],
    [{ ...clause, package: 'other' }],
    [{ ...clause, page: null }],
  ]) {
    equal((await visit(template, 4, rows)).anchor, undefined)
    await rejects(visit(template, 1, rows), /来源/)
  }
  await rejects(visit(key, 1))
  await rejects(visit(template, 2))
})
test('错版、换扫描、错包、旧证明及修改或重复链接参数均失效', async () => {
  const link = hash(key)
  for (const change of [
    { id: 8 },
    { revision: 32 },
    { inputRevision: 30 },
    { package: 'lot-3' },
    { review: 81 },
    { issues: [template] },
    { proofId: 'c'.repeat(64) },
    { states: ['needs_review' as const] },
    { status: 'stale' as const },
  ]) {
    equal(returnIssue({ ...report, ...change }, link), undefined)
  }
  for (const tampered of [
    link + '&row=2',
    link.replace('column=1', 'column=2'),
    link.replace('target=indicators', 'target=deviation'),
  ]) {
    equal(returnIssue(report, tampered), undefined)
  }
  await rejects(visit(key, 4, [], report, { ...book, revision: 32 }))
  await rejects(visit(key, 4, [], report, { ...book, package: 'lot-1' }))
})
test('行列不符、位置已无标记、缺章或未确认均不回落到相邻目标', async () => {
  for (const wrong of [
    { ...key, row: 4 },
    { ...key, column: 0 },
    { ...key, column: 3 },
    { ...template, column: 1 },
  ]) {
    await rejects(visit(wrong, 4, [], { ...report, issues: [wrong] }))
  }
  for (const sections of [
    [],
    [section(key, 'key', '表头\n' + miss + '\n已变化')],
    [{ ...form, confirmed: false }],
  ]) {
    await rejects(
      visit(sections[0]?.mode === 'template' ? template : key, 4, [], report, { ...book, sections }),
    )
  }
})
test('旧名称与落款日期的范围提示不分配章节、行列或来源，返回原问题不依赖顺序', async () => {
  const issues = ['LEGACY_UNVERIFIED', 'SIGN_DATE'].map((rule, index) => ({
    ...gap('scope-' + index, '', 0, 0),
    kind: 'consistency' as const,
    rule,
  }))
  for (const issue of issues) {
    const current = { ...report, issues }
    const result = await visit(issue, 4, [], current)
    deepEqual(result, { issue })
    ok(!hash(issue, current).includes('row='))
    equal(returnIssue({ ...current, issues: [...issues].reverse() }, hash(issue, current)), issue)
  }
})
