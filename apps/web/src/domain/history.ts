// 历史投标书的双来源筛选与统计，使用已授权的条目摘要。
// 不从历史原件推断清洗结论，不把未核验正文作为检索输入。
import type { Original, Resource } from './library.ts'
export const SOURCES = { system_archive: '系统归档', local_upload: '历史上传' }
export const OUTCOMES = { won: '已中标', submitted: '已投标', lost: '未中标' }
export type Source = keyof typeof SOURCES
export type Outcome = keyof typeof OUTCOMES
export interface BidRow extends Resource {
  source: Source
  outcome: Outcome
  clean: boolean
  count: number
}

/** 输入历史条目和筛选条件，只在所有条件满足时显示，无异常。 */
export function historyMatches(
  row: BidRow,
  source: Source | 'all',
  outcome: Outcome | 'all',
  query: string,
) {
  if (source !== 'all' && source !== row.source) return false
  if (outcome !== 'all' && outcome !== row.outcome) return false
  return [row.title, row.code ?? ''].some((value) =>
    value.toLowerCase().includes(query.trim().toLowerCase()),
  )
}

/** 输入历史库摘要，返回条目、中标、积木块数量和清洗覆盖率。空库显示未统计，无异常。 */
export function historyTotals(rows: BidRow[]) {
  const total = rows.length
  const won = rows.filter((row) => row.outcome === 'won').length
  const blocks = rows.reduce((sum, row) => sum + row.count, 0)
  const coverage = total ? Math.round((rows.filter((row) => row.clean).length * 100) / total) + '%' : '—'
  return { total, won, blocks, coverage }
}

export interface Bid extends BidRow, Original {
  bidCode: string | null
  submittedAt: string | null
  blocks: { chapter: string; text: string; page: number }[]
}
