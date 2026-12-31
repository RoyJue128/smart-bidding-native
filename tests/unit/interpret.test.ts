// 按阶段一的包边界与原文复核规则设置独立样例，数据均为合成代号。
// 不用前端计算代替服务端授权、补遗去重或阶段判定。
import { deepStrictEqual, equal, rejects, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { fileSubmission } from '../../apps/web/src/application/tenderFiles.ts'
import {
  batchPlan,
  bidLimit,
  type Candidate,
  checkTender,
  confirmedScope,
  SECTIONS,
} from '../../apps/web/src/domain/interpret.ts'

const safe: Candidate = {
  id: 'd-1',
  package: 'B',
  confirmed: false,
  critical: false,
  star: false,
  uncertain: false,
  risk: 'green',
  confidence: '85.00',
}
test('只能选一个有效标包，允许公共条款，拒绝混入其他包和重复标识', () => {
  const options = ['A', 'B']
  const shared = { ...safe, id: 'd-2', package: '' }
  confirmedScope(options, 'B', [safe, shared])
  for (const selected of ['', 'A', 'B,C', 'C']) throws(() => confirmedScope(options, selected, [safe]))
  throws(() => confirmedScope(['B', 'B'], 'B', [safe]))
  throws(() => confirmedScope(options, 'B', [safe, { ...shared, package: 'A' }]))
  throws(() => confirmedScope(options, 'B', [safe, safe]))
  equal(SECTIONS.length, 12)
})

test('批量仅包含未确认的非关键高置信项，红项、关键项和缺失读数均须单独确认', () => {
  const rows: Candidate[] = [
    safe,
    { ...safe, id: 'd-2', confidence: '84.99' },
    { ...safe, id: 'd-3', critical: true, confidence: '100.00' },
    { ...safe, id: 'd-4', risk: 'red' },
    { ...safe, id: 'd-5', confirmed: true },
    { ...safe, id: 'd-6', confidence: null },
    { ...safe, id: 'd-7', confidence: '0' },
    { ...safe, id: 'd-8', risk: 'amber', confidence: '100' },
    { ...safe, id: 'd-9', star: true },
    { ...safe, id: 'd-10', uncertain: true },
  ]
  deepStrictEqual(batchPlan(rows), {
    eligible: ['d-1', 'd-8'],
    manual: ['d-2', 'd-3', 'd-4', 'd-6', 'd-7', 'd-9', 'd-10'],
  })
  deepStrictEqual(batchPlan([]), { eligible: [], manual: [] })
  for (const value of ['1e2', '100.1', '-1', '85%', ''])
    throws(() => batchPlan([{ ...safe, confidence: value }]))
})

test('重复补遗提交合并同一请求，未获确认时复用请求号，同名不同内容不合并', async () => {
  const calls: string[] = []
  const send = fileSubmission(async (input: { file: File; revision: number }, key) => {
    calls.push(key)
    return input.file.size
  })
  const first = { file: new File(['A'], 'change.pdf'), revision: 2 }
  const second = { file: new File(['BB'], 'change.pdf'), revision: 2 }
  deepStrictEqual(await Promise.all([send(first), send(first)]), [1, 1])
  equal(calls.length, 1)
  equal(await send(second), 2)
  equal(calls.length, 2)
  equal(calls[0] !== calls[1], true)
})

test('招标文件和补遗只收不超过 50 MB 的有效 PDF 或 DOCX 元信息', () => {
  const limit = 52428800
  const pdf = { name: 'draft.pdf', type: 'application/pdf', size: limit }
  equal(checkTender(pdf), '')
  equal(checkTender({ ...pdf, name: 'draft.docx', type: '' }), '')
  for (const change of [
    { size: 0 },
    { size: limit + 1 },
    { name: 'photo.png', type: 'image/png' },
    { name: 'a.xls' },
    { name: 'new.pdf.js' },
  ])
    equal(!!checkTender({ ...pdf, ...change }), true)
})

test('未获回执的补遗原样重试复用请求号，换文件后申请新号', async () => {
  const keys: string[] = []
  const send = fileSubmission(async (_input: { file: File }, key) => {
    keys.push(key)
    if (keys.length < 3) throw new Error('连接中断')
    return true
  })
  const form = { file: new File(['A'], 'change.pdf') }
  await rejects(send(form))
  await rejects(send(form))
  equal(await send({ file: new File(['B'], 'change.pdf') }), true)
  equal(keys[0], keys[1])
  equal(keys[1] !== keys[2], true)
})

test('万元上限、零、小数位和非标准记法均按定点字符串验证', () => {
  for (const value of ['0.01', '165.00', '999999999999.99']) equal(bidLimit(value), value)
  for (const value of ['1000000000000', '0.001', '0', '0.00', '-1', '1e2', '165元'])
    throws(() => bidLimit(value))
  equal(bidLimit(''), undefined)
})
