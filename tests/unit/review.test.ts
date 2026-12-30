// 用合成版本、理由和格式选择验证终审的人工确认边界。
// 客户端只能阻止不完整操作，正式发布与豁免效力仍由服务端裁定。
import { deepEqual, equal, rejects, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { submission } from '../../apps/web/src/application/projects.ts'
import {
  archiveChoice,
  chosenFormats,
  requireReport,
  reviewOpen,
  waiverReason,
} from '../../apps/web/src/domain/review.ts'

const SOURCE = { id: 1, revision: 8, package: '2', proofId: 'a'.repeat(64) }
test('已更新、跨包或跨项目的豁免不得带入当前报告，缺证明时一律拒绝', () => {
  requireReport(SOURCE, SOURCE)
  for (const patch of [
    { revision: 7 },
    { revision: 9 },
    { id: 2 },
    { package: '1' },
    { proofId: '' },
    { proofId: 'b'.repeat(64) },
  ])
    throws(() => requireReport(SOURCE, { ...SOURCE, ...patch }))
  throws(() => requireReport({ ...SOURCE, proofId: '' }, { ...SOURCE, proofId: '' }))
})
test('豁免理由按去除首尾空白后的字符计，七字、空白和未人工确认均不能提交', () => {
  const valid = '已核实原件并留档'
  equal(waiverReason('  ' + valid + '  ', true), valid)
  for (const reason of ['', '         ', ' 已核实原件并留 ', '已核实原件并𠮷'])
    throws(() => waiverReason(reason, true))
  throws(() => waiverReason(valid, false))
})
test('仅允许明确选择至少一种正式格式，顺序稳定，不能重复、混入草稿或跳过二次确认', () => {
  deepEqual(chosenFormats(['pdf'], true), ['pdf'])
  deepEqual(chosenFormats(['docx'], true), ['docx'])
  deepEqual(chosenFormats(['pdf', 'docx'], true), ['docx', 'pdf'])
  for (const invalid of [[], ['draft'], ['docx', 'docx'], ['pdf', 'zip']])
    throws(() => chosenFormats(invalid, true))
  throws(() => chosenFormats(['pdf'], false))
})
test('前五阶段均须确认，待复核标识不能提前放行', () => {
  const first = ['confirmed', 'confirmed', 'confirmed', 'confirmed', 'confirmed'] as const
  equal(reviewOpen([...first, 'not_started']), true)
  equal(reviewOpen([...first, 'needs_review']), true)
  equal(reviewOpen([...first, 'locked']), false)
  for (let i = 0; i < 5; i++) {
    const states = [...first, 'needs_review'] as const
    equal(reviewOpen(states.map((state, index) => (index === i ? 'needs_review' : state))), false)
  }
})
test('同版同格式并发导出只发一次，拒绝并发变更，结果未知重试复用请求号', async () => {
  const ids: string[] = []
  const send = submission(async (formats: string[], requestId) => {
    ids.push(requestId)
    if (ids.length === 1) throw Error('合成断线')
    return formats
  })
  const request = send(chosenFormats(['pdf', 'docx'], true))
  equal(send(chosenFormats(['docx', 'pdf'], true)), request)
  await rejects(send(['docx']))
  await rejects(request)
  await send(['docx', 'pdf'])
  equal(ids.length, 2)
  equal(ids[0], ids[1])
})

test('正式定稿不代表线下已投，只有人工选择且二次确认才提交，弃标不携带快照', () => {
  const archive = { id: 1, revision: 11 }
  deepEqual(archiveChoice(archive, 'submitted', 5, true), {
    ...archive,
    mode: 'submitted',
    confirmed: true,
    snapshot: 5,
  })
  deepEqual(archiveChoice(archive, 'abandoned', 5, true), {
    ...archive,
    mode: 'abandoned',
    confirmed: true,
  })
  for (const choice of ['', 'abandoned', 'submitted'] as const)
    throws(() => archiveChoice(archive, choice, 5, false))
  throws(() => archiveChoice(archive, '', 5, true))
  for (const id of [null, 0, -1, 1.2]) throws(() => archiveChoice(archive, 'submitted', id, true))
})
