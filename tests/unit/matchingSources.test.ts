// 只用合成引用核对当前可选来源，不使用真实材料。
// 验证前端不能凭旧版本、未确认合同或未清洗片段补齐证据。
import { deepStrictEqual, equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import type { Bid } from '../../apps/web/src/domain/history.ts'
import type { Asset } from '../../apps/web/src/domain/library.ts'
import {
  contracts,
  historyBlocks,
  materialInput,
  selection,
  stageHint,
  verifiedAsset,
} from '../../apps/web/src/domain/matchSources.ts'

const ready: Asset = {
  id: 2,
  revision: 3,
  title: '演示合同',
  pages: 2,
  fields: [],
  status: 'ready',
  job: null,
  category: '业绩合同',
  review: false,
  missing: ['scope'],
  risk: 'missing',
  expiry: null,
}
const bid: Bid = {
  id: 3,
  revision: 4,
  title: '演示历史',
  source: 'local_upload',
  outcome: 'submitted',
  count: 1,
  pages: 2,
  clean: true,
  status: 'ready',
  job: null,
  bidCode: null,
  submittedAt: null,
  blocks: [{ chapter: '第二章', page: 2, text: '通用实施方案' }],
}

test('只展示可复核的当前合同，保留缺页提示，跨类别与待复核记录不供补录', () => {
  const result = contracts([
    ready,
    { ...ready, id: 3, category: '资质与检测报告' },
    { ...ready, id: 4, status: 'processing' },
    { ...ready, id: 5, review: true },
  ])
  deepStrictEqual(result, [ready])
  equal(verifiedAsset(result, 2, 3), ready)
  throws(() => verifiedAsset(result, 2, 2))
  throws(() => verifiedAsset(result, 1, 3))
  throws(() => verifiedAsset([ready, ready], 2, 3))
})
test('历史仅开放已清洗的当前块，缺页和待处理不提供复用', () => {
  const items = historyBlocks([
    bid,
    { ...bid, id: 4, clean: false },
    { ...bid, id: 5, status: 'indexing' },
    { ...bid, id: 6, pages: 1 },
  ])
  equal(items.length, 1)
  equal(items[0]?.doc, bid)
  equal(items[0]?.block.page, 2)
})

test('业绩补录绑定已复核版本，重复资料、错用途和无效电压不能作为人工确认', () => {
  const contract = {
    id: 2,
    revision: 3,
    purpose: 'contract' as const,
    signedDate: '2024-06-18',
    voltageKv: '110',
    scope: '巡检系统',
  }
  deepStrictEqual(materialInput([ready], contract), contract)
  throws(() => materialInput([ready], { ...contract, voltageKv: '0' }))
  throws(() => materialInput([ready], { ...contract, purpose: 'certificate' }))
  throws(() => selection([ready], [contract, contract]))
  throws(() => selection([ready], [{ ...contract, revision: 2 }]))
})
test('红项仅有说明或历史不允许推进，黄项需处理，暂不响应须保留终审去向', () => {
  const findings = [
    { id: 'red', risk: 'red' as const },
    { id: 'amber', risk: 'amber' as const },
  ]
  const note = { finding: 'amber', action: 'manual_note' as const, reviewStage: 0 }
  const skip = { finding: 'red', action: 'deferred' as const, reviewStage: 6 }
  for (const action of ['manual_note', 'referenced_history', 'added_asset'] as const)
    equal(!!stageHint(findings, [note, { ...note, finding: 'red', action }]), true)
  equal(!!stageHint(findings, [skip]), true)
  equal(!!stageHint(findings, [note, { ...skip, reviewStage: 0 }]), true)
  equal(stageHint(findings, [note, skip]), '')
})
