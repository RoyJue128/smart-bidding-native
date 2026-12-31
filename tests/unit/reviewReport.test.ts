// 使用最小合成终检回执覆盖报告、成品与豁免之间的关联。
// 样例中的空字段与任务状态保持线协议格式，不触碰本机资料。
import { equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { REPORT } from '../../apps/web/src/adapters/reviewSchemas.ts'
import {
  canWaive,
  checkVersion,
  exportAllowed,
  legacyWarning,
} from '../../apps/web/src/domain/reviewReport.ts'
const source = {
  id: 1,
  revision: 44,
  inputRevision: 44,
  package: '2',
  states: [...Array<string>(5).fill('confirmed'), 'in_progress'],
  status: 'ready',
  proofId: 'a'.repeat(64),
  review: 63,
  job: null,
  brief: '仅供核对',
  canExport: true,
  snapshot: null,
  formats: [],
  files: [],
}
const warning = {
  id: 'i-3',
  kind: 'consistency',
  rule: 'LEGACY_UNVERIFIED',
  title: '旧名称仍须人工核对',
  risk: 'amber',
  state: 'open',
  stage: 4,
  section: 'r-d1-4',
  row: 2,
  column: 0,
  anchorId: '',
  finding: '',
  hint: '',
  waiver: null,
}
const diff = {
  ...warning,
  id: 'i-5',
  kind: 'diff',
  rule: 'DIFF',
  title: '正文零差异',
  stage: 5,
  state: 'closed',
  risk: 'green',
}
const checks = ['redlines', 'placeholders', 'consistency', 'deferred', 'diff'].map((kind) => ({
  kind,
  open: Number(kind === 'consistency'),
  red: 0,
  closed: Number(kind === 'diff'),
}))
const ready = {
  ...source,
  summary: { open: 1, red: 0, closed: 1, legacy: 0 },
  checks,
  issues: [warning, diff],
}
const published = {
  ...ready,
  revision: 45,
  status: 'published',
  states: Array<string>(6).fill('confirmed'),
  canExport: false,
  snapshot: 33,
  formats: ['pdf'],
  files: [{ format: 'pdf', size: 300, digest: 'd'.repeat(64) }],
}
test('普通黄项按回执放行，仍提示旧名称无法排除，受阻报告不得导出', () => {
  const report = REPORT.parse(ready)
  equal(exportAllowed(report), true)
  equal(legacyWarning(report), true)
  equal(exportAllowed({ ...report, canExport: false }), false)
  equal(canWaive(report, 'i-3'), true)
  equal(canWaive(report, 'i-5'), false)
  equal(canWaive(report, '其他扫描的问题'), false)
  equal(
    exportAllowed({ ...report, issues: report.issues.map((issue) => ({ ...issue, risk: 'red' })) }),
    false,
  )
  equal(
    exportAllowed({ ...report, issues: report.issues.map((issue) => ({ ...issue, kind: 'deferred' })) }),
    false,
  )
})
test('五组汇总、状态、扫描编号、豁免归属与风险结论不能相互矛盾', () => {
  for (const patch of [
    { review: null },
    { checks: checks.slice(1) },
    { checks: checks.toReversed() },
    { issues: [warning, warning] },
    { issues: [{ ...warning, state: 'waived' }, diff] },
    { snapshot: 33 },
    { status: 'stale' },
    { states: [] },
    { summary: { ...ready.summary, red: 1 } },
  ])
    equal(REPORT.safeParse({ ...ready, ...patch }).success, false)
})
test('发布后仅绑定本版成品，不能以空清单、错版或错格式下载', () => {
  const report = REPORT.parse(published)
  checkVersion(report, 'review')
  equal(exportAllowed(report), false)
  equal(canWaive(report, 'i-3'), false)
  for (const patch of [
    { files: [] },
    { formats: ['docx'] },
    { formats: ['pdf', 'pdf'] },
    { snapshot: null },
    { canExport: true },
  ])
    equal(REPORT.safeParse({ ...published, ...patch }).success, false)
  throws(() => checkVersion({ ...report, revision: 44 }, 'review'))
  throws(() => checkVersion({ ...report, revision: 46 }, 'review'))
  checkVersion({ ...report, revision: 46 }, 'archived')
})

test('正式快照不能携带未处理的红项或缺失正文零差异复验', () => {
  const red = { ...warning, risk: 'red' }
  const triggered = checks.map((row) => (row.kind === 'consistency' ? { ...row, red: 1 } : row))
  const sample = {
    ...published,
    checks: triggered,
    summary: { ...published.summary, red: 1 },
    issues: [red, diff],
  }
  equal(REPORT.safeParse(sample).success, false)
  const missing = checks.map((row) => (row.kind === 'diff' ? { ...row, closed: 0 } : row))
  equal(
    REPORT.safeParse({
      ...published,
      summary: { ...published.summary, closed: 0 },
      checks: missing,
      issues: [warning],
    }).success,
    false,
  )
})
test('重扫后旧问题号与旧放行均不可使用，零差异失败不能豁免', () => {
  const current = REPORT.parse(ready)
  const next = {
    ...current,
    review: 64,
    issues: current.issues.map((issue) => ({ ...issue, id: 'new-' + issue.id })),
  }
  equal(canWaive(next, 'i-3'), false)
  equal(canWaive(next, 'new-i-3'), true)
  const changed = {
    ...current,
    issues: current.issues.map((issue) => ({ ...issue, state: 'open' as const, risk: 'red' as const })),
  }
  equal(canWaive(changed, 'i-5'), false)
  equal(exportAllowed(changed), false)
})
