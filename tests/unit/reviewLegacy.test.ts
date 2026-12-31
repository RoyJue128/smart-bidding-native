// 用合成报告区分绿色通过行、实际遗留项和逐项豁免。
// 遗留数取独立预期，其他组与各组的闭环统计仍须匹配。
import { equal } from 'node:assert/strict'
import { test } from 'node:test'

import { REPORT } from '../../apps/web/src/adapters/reviewSchemas.ts'

const passed = { open: 0, red: 0, closed: 1 }
const green = { risk: 'green', state: 'closed', waiver: null }
const amber = { risk: 'amber', state: 'open', waiver: null }
const red = { risk: 'red', state: 'open', waiver: null }
const waived = {
  risk: 'red',
  state: 'waived',
  waiver: {
    id: 1,
    issue: 'deferred',
    alias: '合成成员',
    reason: '已确认接受此风险',
    at: '2026-12-30T12:00:00Z',
  },
}
type Result = typeof green | typeof waived
function report(mark: Result, deferred: Result, legacy: number) {
  const outcomes = { redlines: green, placeholders: mark, consistency: amber, deferred, diff: green }
  const issues = Object.entries(outcomes).map(([kind, value]) => ({
    id: kind,
    kind,
    ...value,
    rule: kind.toUpperCase(),
    title: '合成检查行',
    stage: kind === 'deferred' ? 2 : 4,
    section: '',
    row: 0,
    column: 0,
    anchorId: '',
    finding: '',
    hint: '',
  }))
  const checks = issues.map(({ kind, state, risk }) => ({
    kind,
    ...(state === 'open' ? { open: 1, red: Number(risk === 'red'), closed: 0 } : passed),
  }))
  const open = issues.filter((item) => item.state === 'open')
  return {
    id: 1,
    revision: 44,
    inputRevision: 44,
    package: '2',
    proofId: 'a'.repeat(64),
    states: [...Array<string>(5).fill('confirmed'), 'in_progress'],
    status: 'ready',
    job: null,
    review: 63,
    brief: '',
    canExport: deferred.state !== 'open',
    snapshot: null,
    formats: [],
    files: [],
    issues,
    checks,
    summary: {
      legacy,
      open: open.length,
      red: open.filter((item) => item.risk === 'red').length,
      closed: issues.length - open.length,
    },
  }
}
function check(mark: Result, deferred: Result, expected: number) {
  const response = report(mark, deferred, expected)
  const parsed = REPORT.parse(response)
  equal(parsed.summary.legacy, expected)
  equal(parsed.summary.closed, response.summary.closed)
}
test('两组都通过时遗留为零，其他组黄项不计入', () => check(green, green, 0))
test('仅暂不响应未解决时遗留为一', () => check(green, red, 1))
test('仅有待补充项时遗留为一', () => check(amber, green, 1))
test('已豁免的非绿项同时计入已闭环和遗留', () => {
  check(green, waived, 1)
  check(amber, waived, 2)
})
test('绿色虚增、漏报豁免或分组闭环错计均拒绝', () => {
  for (const value of [
    report(green, green, 2),
    report(amber, green, 2),
    report(green, waived, 0),
    report(amber, waived, 1),
  ])
    equal(REPORT.safeParse(value).success, false)
  const response = report(amber, waived, 2)
  response.checks[1] = { kind: 'placeholders', ...passed }
  equal(REPORT.safeParse(response).success, false)
})
