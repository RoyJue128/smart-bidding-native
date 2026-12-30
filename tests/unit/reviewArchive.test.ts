// 系统归档未填实际投标日期时，列表和单项须保留同一空值。
// 已提供的本地日期仍按公历年月日校验，禁止挪用归档时间。
import { equal } from 'node:assert/strict'
import { test } from 'node:test'

import { BID, BIDS } from '../../apps/web/src/adapters/catalogSchemas.ts'
const archived = {
  id: 21,
  revision: 1,
  status: 'ready',
  pages: 2,
  title: '合成归档',
  job: null,
  source: 'system_archive',
  outcome: 'submitted',
  bidCode: null,
  submittedAt: null,
  sanitized: true,
  blocks: [],
}
test('系统归档可以没有线下投标日，不推断日期或接受额外时间字段', () => {
  const list = BIDS.parse({
    items: [archived],
    stats: { total: 1, warnings: 0, won: 0, submitted: 1, lost: 0 },
  })
  equal(list.items[0]?.submittedAt, null)
  equal(BID.parse(archived).submittedAt, null)
  equal(BID.safeParse({ ...archived, createdAt: '2026-01-01' }).success, false)
})
test('本地历史只接受已提供的合法日期或空值', () => {
  const local = { ...archived, source: 'local_upload' }
  for (const date of ['2024-02-29', null])
    equal(BID.parse({ ...local, submittedAt: date }).submittedAt, date)
  for (const date of ['', '2026-02-29', '2026-01-01T00:00:00Z'])
    equal(BID.safeParse({ ...local, submittedAt: date }).success, false)
})
