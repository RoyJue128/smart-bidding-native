// 固定工作台 GET /matches 的原始 200 示例，覆盖合同和证书混合回填。
// 仅拦截当前测试传输，验证重算请求不携带响应专用的空占位字段。
import { deepStrictEqual, equal, ok } from 'node:assert/strict'
import { test } from 'node:test'

import { createMatchPort } from '../../apps/web/src/adapters/matching.ts'
import { MATCH, MATERIAL } from '../../apps/web/src/adapters/matchSchemas.ts'

const EXAMPLE = {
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
    { id: 22, revision: 2, purpose: 'certificate', signedDate: '', voltageKv: '', scope: '' },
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
      candidates: [{ kind: 'asset', id: 23, revision: 1, page: 1 }],
      advice: '请复核证书有效期。',
    },
  ],
  decisions: [
    {
      finding: 'd1-2:CERTIFICATE',
      action: 'deferred',
      reason: '等待更新证明后在终审复核',
      source: null,
      reviewStage: 6,
    },
  ],
  performanceScore: '0.00',
  deduction: '0.00',
} as const
const [CONTRACT, CERTIFICATE] = EXAMPLE.materials
const BASIC = { id: CERTIFICATE.id, revision: CERTIFICATE.revision, purpose: CERTIFICATE.purpose }

test('正式混合材料回执可以加载，保留合同补录值并剔除证书的空占位', () => {
  const result = MATCH.safeParse(EXAMPLE)
  ok(result.success)
  deepStrictEqual(result.data.materials, [CONTRACT, BASIC])
  equal(MATERIAL.safeParse(CERTIFICATE).success, false)
})

test('非合同占用补录字段、字段残缺、未知键和不完整合同均被拒绝', () => {
  for (const change of [
    { signedDate: '2024-06-18' },
    { voltageKv: '110' },
    { scope: '巡检' },
    { scope: ' ' },
    { voltageKv: null },
    { extra: '' },
  ]) {
    equal(
      MATCH.safeParse({ ...EXAMPLE, materials: [CONTRACT, { ...CERTIFICATE, ...change }] }).success,
      false,
    )
  }
  equal(MATCH.safeParse({ ...EXAMPLE, materials: [{ ...BASIC, signedDate: '' }] }).success, false)
  for (const field of ['signedDate', 'voltageKv', 'scope']) {
    equal(MATCH.safeParse({ ...EXAMPLE, materials: [{ ...CONTRACT, [field]: '' }, BASIC] }).success, false)
  }
})

test('读取后重新提交只发送原业务字段，非合同请求不包含三个占位字段', async () => {
  const writes: unknown[] = []
  const port = createMatchPort(
    () => {
      throw new Error('意外失效')
    },
    async (path, options) => {
      if (options?.method === 'POST') {
        equal(path, '/api/projects/' + EXAMPLE.id + '/match-recalculations')
        writes.push(JSON.parse(String(options.body)))
        return Response.json({ id: EXAMPLE.id, revision: EXAMPLE.revision + 1, job: 12 }, { status: 202 })
      }
      return Response.json(EXAMPLE)
    },
  )
  const { id, revision, ruleVersion, materials } = await port.read(EXAMPLE)
  const requestId = crypto.randomUUID()
  await port.calculate({ id, revision, ruleVersion, materials }, requestId)
  deepStrictEqual(writes, [
    { requestId, revision, ruleVersion, confirmed: true, materials: [CONTRACT, BASIC] },
  ])
})
