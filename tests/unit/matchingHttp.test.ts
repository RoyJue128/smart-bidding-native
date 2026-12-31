// 使用脱敏的同源调用样例，验证当前项目版本、报价确认和裁决的传输边界。
// 不调用真实存储或模型，服务端风控和事务另由联调覆盖。
import { deepStrictEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createMatchPort } from '../../apps/web/src/adapters/matching.ts'
import { createImports } from '../../apps/web/src/application/imports.ts'
import type { MatchSet } from '../../apps/web/src/domain/matching.ts'
const SNAP: MatchSet = {
  id: 1,
  revision: 8,
  ruleVersion: 0,
  package: '2',
  status: 'ready',
  job: 11,
  states: ['confirmed', 'in_progress', 'locked', 'locked', 'locked', 'locked'],
  offer: {
    rows: [
      { itemName: '固定机场', qty: '5.00', unitPriceWan: '46.0000', role: 'whole' },
      { itemName: '解体配件', qty: '1.00', unitPriceWan: '52.4400', role: 'part' },
    ],
    parameters: [
      { key: 'powerW', value: '750' },
      { key: 'windMs', value: '11' },
      { key: 'shell', value: '钢板' },
    ],
    omittedWan: '0.00',
    roundingAccepted: false,
  },
  totals: {
    subtotalsWan: ['230.00', '52.44'],
    totalWan: '230.00',
    partsWan: '52.44',
    ratio: '1.14',
    limitWan: '488.00',
    roundingRequired: false,
  },
  materials: [
    {
      id: 21,
      revision: 2,
      purpose: 'contract',
      signedDate: '2024-06-18',
      voltageKv: '110',
      scope: '输电线路无人机巡检系统销售',
    },
    { id: 22, revision: 2, purpose: 'certificate' },
  ],
  findings: [
    {
      id: 'd1-2:CERTIFICATE',
      anchorId: 'd1-2',
      group: 'qualification',
      rule: 'CERTIFICATE',
      risk: 'red',
      reason: '证书有效期早于投标截止日。',
      missing: ['expiry'],
      evidence: [{ kind: 'asset', id: 22, revision: 2, page: 1 }],
      candidates: [],
      advice: '请复核证书有效期。',
    },
  ],
  decisions: [],
  performanceScore: '1.50',
  deduction: '2.00',
}
const FILE = new File(['CSV'], '示例.csv', { type: 'text/csv' })
const HASH = 'a'.repeat(64)
const RESPONSE = { revision: 8, ruleVersion: 0, offer: SNAP.offer, totals: SNAP.totals, previewHash: HASH }
function fixture() {
  const responses: Response[] = []
  const calls: { path: string; method: string; body: Record<string, unknown> }[] = []
  const send: typeof fetch = async (path, options) => {
    equal(options?.mode, 'same-origin')
    equal(options?.redirect, 'error')
    equal(options?.credentials, 'same-origin')
    calls.push({
      path: String(path),
      method: options?.method ?? 'GET',
      body: JSON.parse(String(options?.body ?? '{}')),
    })
    const next = responses.shift()
    if (!next) throw new Error('意外请求')
    return next
  }
  const port = createMatchPort(() => {
    throw new Error('未登录')
  }, send)
  const queue = (json: unknown, status = 200) => responses.push(Response.json(json, { status }))
  return { calls, port, queue, api: createImports(port) }
}
test('同源读取匹配，不接受串项目、旧版本、未确认的上游或旧结论冒充当前结果', async () => {
  const { port, queue, calls } = fixture()
  queue(SNAP)
  deepStrictEqual(await port.read(SNAP), SNAP)
  equal(calls[0]?.path, '/api/projects/1/matches?revision=8')
  for (const change of [
    { revision: 7 },
    { id: 2 },
    { status: 'stale' },
    { states: Array(6).fill('locked') },
    { totals: { ...SNAP.totals, totalWan: 230 } },
    { url: '/file' },
  ]) {
    queue({ ...SNAP, ...change })
    await rejects(port.read(SNAP))
  }
})
test('导入先预检再确认，原始文件不进入保存。版本改变、摘要缺失或拒绝舍入时不写入', async () => {
  const { queue, api, calls } = fixture()
  queue({ ...RESPONSE, totals: { ...RESPONSE.totals, roundingRequired: true } })
  const preview = await api.preview(SNAP, FILE, 'prices')
  equal(calls[0]?.path, '/api/projects/1/price-imports')
  equal(calls[0]?.method, 'POST')
  deepStrictEqual(calls[0]?.body.file, { name: '示例.csv', mime: 'text/csv', contentBase64: 'Q1NW' })
  await rejects(api.save({ ...SNAP, revision: 9 }, preview, true))
  await rejects(api.save({ ...SNAP, ruleVersion: 1 }, preview, true))
  await rejects(api.save({ ...SNAP, package: '1' }, preview, true))
  await rejects(api.save(SNAP, preview, false))
  equal(calls.length, 1)
  queue({ id: 1, revision: 9, totals: SNAP.totals })
  await api.save(SNAP, preview, true)
  equal(calls[1]?.path, '/api/projects/1/prices')
  equal(calls[1]?.method, 'PUT')
  deepStrictEqual(calls[1]?.body, {
    ...SNAP.offer,
    roundingAccepted: true,
    revision: 8,
    ruleVersion: 0,
    confirmed: true,
    previewHash: HASH,
    requestId: calls[1]?.body.requestId,
  })
  queue({ ...RESPONSE, previewHash: '' })
  await rejects(api.preview(SNAP, FILE, 'parameters'))
})
test('手编不带导入摘要，试算只对当前版本发起，回执必须是试算', async () => {
  const { queue, api, calls } = fixture()
  const preview = api.manual(SNAP, SNAP.offer)
  equal(calls.length, 0)
  queue({ id: 1, revision: 9, totals: SNAP.totals })
  await api.save(SNAP, preview, false)
  equal(Object.hasOwn(calls[0]?.body ?? {}, 'previewHash'), false)
  const trial = { benchmarkWan: '472.000000', deviationPct: '-2.12', score: '36.06', hypothetical: true }
  queue(trial)
  deepStrictEqual(await api.trial(SNAP, 'benchmark', '472'), trial)
  equal(calls[1]?.path, '/api/projects/1/price-trials')
  equal(calls[1]?.body.benchmarkWan, '472')
  queue({ ...trial, hypothetical: false })
  await rejects(api.trial(SNAP, 'bids', '460,462,478'))
})
test('行级错误仅回显允许的行列，冲突显示本地文案', async () => {
  const { queue, api, calls } = fixture()
  queue({ code: 'INVALID_REQUEST', message: '不展示原文', detail: { row: 2, field: 'qty' } }, 422)
  await rejects(api.preview(SNAP, FILE, 'prices'), /第 2 行「数量」/)
  queue({ code: 'INVALID_REQUEST', message: '不展示原文', detail: { row: 2, field: '不允许' } }, 422)
  await rejects(api.preview(SNAP, FILE, 'prices'), /返回的数据不完整/)
  queue({ code: 'MATCH_CONFLICT', message: '不展示原文', detail: {} }, 409)
  await rejects(api.preview(SNAP, FILE, 'prices'), /匹配依据已变化/)
  equal(
    calls.every((call) => call.method === 'POST'),
    true,
  )
})

test('仅确认全量选择才替换绑定；重算恢复须核对任务类型、项目和编号', async () => {
  const { port, calls, queue } = fixture()
  const ref = { id: 1, revision: 8, ruleVersion: 0 }
  const key = crypto.randomUUID()
  queue({ id: 1, revision: 9, job: 12 }, 202)
  await port.calculate(ref, key)
  deepStrictEqual(calls[0]?.body, { requestId: key, revision: 8, ruleVersion: 0 })
  queue({ id: 1, revision: 9, job: 12 }, 202)
  await port.calculate({ ...ref, materials: SNAP.materials }, crypto.randomUUID())
  equal(calls[1]?.body.confirmed, true)
  deepStrictEqual(calls[1]?.body.materials, SNAP.materials)
  const job = {
    id: 12,
    project: 1,
    kind: 'match_recalculate',
    status: 'running',
    step: '核算',
    progress: 45,
    revision: 3,
    expired: false,
    current: true,
  }
  for (const change of [{ project: 2 }, { id: 11 }, { kind: 'tender_package' }]) {
    queue({ ...job, ...change })
    await rejects(port.job(12, 1))
  }
  queue(job)
  deepStrictEqual(await port.job(12, 1), job)
})

test('人工处理保留服务端原色，暂不响应必须有终审去向，阶段确认不夹带规则和报价', async () => {
  const { port, calls, queue } = fixture()
  const request = { id: 1, revision: 8, ruleVersion: 0, finding: 'd1-2:CERTIFICATE' }
  const key = crypto.randomUUID()
  const reason = '等待更新证明后在终审复核'
  const ack = { id: 1, revision: 9, risk: 'red', reviewStage: 0 }
  queue(ack)
  await rejects(port.decide({ ...request, action: 'deferred', reason }, key))
  queue({ ...ack, reviewStage: 6 })
  equal((await port.decide({ ...request, action: 'deferred', reason }, key)).risk, 'red')
  deepStrictEqual(calls[1]?.body, {
    revision: 8,
    ruleVersion: 0,
    requestId: key,
    confirmed: true,
    finding: request.finding,
    action: 'deferred',
    reason,
  })
  queue(ack)
  equal(
    (await port.decide({ ...request, action: 'manual_note', reason: '已核对原件' }, crypto.randomUUID()))
      .risk,
    'red',
  )
  queue({ id: 1, revision: 9, stage: 3 })
  const confirm = crypto.randomUUID()
  await port.advance(SNAP, confirm)
  equal(calls[3]?.path, '/api/projects/1/stages/2/confirmations')
  deepStrictEqual(calls[3]?.body, { revision: 8, requestId: confirm, confirmed: true })
})

test('七行报价与单列配件独立显示，分数与零整比按服务端返回值原样回显', async () => {
  const { port, queue } = fixture()
  const subtotalsWan = ['230.00', '54.00', '68.00', '18.00', '7.00', '45.00', '40.00', '52.44']
  const rows = subtotalsWan.map((amount, index) => ({
    itemName: '样例' + index,
    qty: index === 0 ? '5.00' : '1.00',
    unitPriceWan: index === 0 ? '46.0000' : amount,
    role: index === 0 ? 'whole' : index === 7 ? 'part' : 'item',
  }))
  queue({
    ...SNAP,
    offer: { ...SNAP.offer, rows },
    totals: { ...SNAP.totals, subtotalsWan, totalWan: '462.00' },
  })
  const result = await port.read(SNAP)
  equal(result.performanceScore, '1.50')
  equal(result.deduction, '2.00')
  equal(result.totals.totalWan, '462.00')
  equal(result.totals.partsWan, '52.44')
  equal(result.totals.ratio, '1.14')
  equal(result.totals.limitWan, '488.00')
})
