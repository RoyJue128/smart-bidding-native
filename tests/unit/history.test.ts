// 覆盖 P3 两个来源、三个投标结果、统计与安全展示条件。
// 不执行实际文档拆解，不将未清洗片段放入测试预览。
import { deepStrictEqual, equal } from 'node:assert/strict'
import { test } from 'node:test'

import { type BidRow, historyMatches, historyTotals } from '../../apps/web/src/domain/history.ts'
import { parseRoute } from '../../apps/web/src/domain/viewState.ts'

const FIRST: BidRow = {
  id: 1,
  revision: 1,
  title: '项目 A',
  source: 'system_archive',
  outcome: 'won',
  clean: true,
  count: 2,
}
const SECOND: BidRow = {
  ...FIRST,
  id: 2,
  title: '项目 B',
  source: 'local_upload',
  outcome: 'submitted',
  count: 3,
}
const THIRD: BidRow = { ...SECOND, id: 3, title: '项目 C', outcome: 'lost', count: 0, clean: false }

test('历史库可直接进入，来源、投标结果和标题取交集', () => {
  equal(parseRoute('/history-bids').page, 'history')
  const rows = [FIRST, SECOND, THIRD]
  for (const row of rows)
    deepStrictEqual(
      rows.filter((item) => historyMatches(item, row.source, row.outcome, '项目')),
      [row],
    )
  equal(historyMatches(SECOND, 'all', 'all', ' b '), true)
  equal(historyMatches(SECOND, 'system_archive', 'all', ''), false)
  equal(historyMatches(THIRD, 'all', 'submitted', '项目'), false)
})

test('空库不虚报清洗完成，已清洗覆盖率独立于当前筛选', () => {
  deepStrictEqual(historyTotals([]), { total: 0, won: 0, blocks: 0, coverage: '—' })
  deepStrictEqual(historyTotals([FIRST, SECOND, THIRD]), { total: 3, won: 1, blocks: 5, coverage: '67%' })
})
