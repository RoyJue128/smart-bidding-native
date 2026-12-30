// 用同一组合成理由核对人工确认、同源请求和已留痕决定的非空白字数。
// 仅拦截传输并检查请求体，不连接实际服务或保存输入。
import { deepEqual, equal, rejects, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { createReviewPort } from '../../apps/web/src/adapters/review.ts'
import { REPORT } from '../../apps/web/src/adapters/reviewSchemas.ts'
import { waiverReason } from '../../apps/web/src/domain/review.ts'

const SHORT = [
  '确认 接受 此风险',
  '  确认　接受　此风险　',
  '确认  \t接受\n  此风险',
  '确认\u00a0接受\u0085此风险',
  '已确认　接受　此𠮷',
  ' \n　\t ',
]
const VALID = [
  '已确认 接受 此风险',
  '已确认　接受　此风险',
  '已确认  \t接受\n  此风险',
  '已确认　接受 此风𠮷',
]
const ref = { id: 1, revision: 44, review: 63 }
const input = { ...ref, issue: 'i-3', confirmed: true as const }
const counts = { open: 0, red: 0, closed: 1 }

function report(reason: string) {
  const waiver = { id: 62, issue: input.issue, reason, alias: '合成成员', at: '2026-12-30T12:00:00Z' }
  const issue = {
    id: input.issue,
    kind: 'consistency',
    rule: 'AMOUNT',
    risk: 'red',
    state: 'waived',
    title: '合成核对项',
    stage: 4,
    section: '',
    anchorId: '',
    finding: '',
    hint: '',
    row: 0,
    column: 0,
    waiver,
  }
  const checks = ['redlines', 'placeholders', 'consistency', 'deferred', 'diff'].map((kind) => ({
    ...counts,
    kind,
    closed: Number(kind === issue.kind),
  }))
  return {
    ...ref,
    inputRevision: 44,
    package: '2',
    proofId: 'a'.repeat(64),
    states: [...Array<string>(5).fill('confirmed'), 'in_progress'],
    status: 'ready',
    job: null,
    issues: [issue],
    checks,
    brief: '',
    canExport: false,
    summary: { ...counts, legacy: 0 },
    formats: [],
    files: [],
    snapshot: null,
  }
}
test('首尾及中间空白不抵字数，保留内部空白并仍需二次确认', () => {
  for (const reason of SHORT) throws(() => waiverReason(reason, true))
  for (const reason of VALID) {
    equal(waiverReason('　 ' + reason + '\t ', true), reason)
    throws(() => waiverReason(reason, false))
  }
})
test('七字不发请求，八字按原内部空白提交', async () => {
  const sent: unknown[] = []
  const port = createReviewPort(
    () => {},
    async (_url, init) => {
      sent.push(JSON.parse(String(init?.body)))
      return Response.json({ ...ref, decision: 62 })
    },
  )
  for (const reason of SHORT) await rejects(port.waive({ ...input, reason }, crypto.randomUUID()))
  equal(sent.length, 0)
  for (const reason of VALID) {
    const requestId = crypto.randomUUID()
    await port.waive({ ...input, reason: '  ' + reason + '　' }, requestId)
    deepEqual(sent.pop(), {
      requestId,
      revision: ref.revision,
      review: ref.review,
      issue: input.issue,
      reason,
      confirmed: true,
    })
  }
})
test('已留痕决定同样拒绝空白凑字，完整保留合法回执', () => {
  for (const reason of SHORT) equal(REPORT.safeParse(report(reason)).success, false)
  for (const reason of VALID) equal(REPORT.parse(report(reason)).issues[0]?.waiver?.reason, reason)
})
