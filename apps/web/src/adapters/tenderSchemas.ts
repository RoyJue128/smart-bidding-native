// 校验六表、补遗两侧、项目状态和预览页。只承认同一次读取的版本与包范围。
// 条款编号和锚点标识保持独立，不推导页码、不解读文档中的操作文字。
import { z } from 'zod'

import { isPageBox } from '../domain/anchor.ts'
import { confirmedScope, LIMIT, TABLES } from '../domain/interpret.ts'
import type { Clause, Tender } from '../domain/tenders.ts'
import type { Receipt } from '../domain/viewState.ts'
import { PublicError } from '../domain/viewState.ts'
import { ID } from './jobs.ts'

z.config({ jitless: true })
export const TOKEN = z.string().min(1)
export const AMOUNT = z.string().regex(LIMIT).regex(/[1-9]/)
const BOX = z
  .strictObject({ x0: z.number(), y0: z.number(), x1: z.number(), y1: z.number() })
  .refine(isPageBox)
const KEY = z.enum(Object.keys(TABLES) as (keyof typeof TABLES)[])
const LOCAL_NOTICE = '仅本机处理，请对照原文单条复核。'
function validFallback(row: Clause) {
  // 双标志同时满足隔离投影和兜底风险约束，不能用候选覆盖硬扫结论。
  if (!row.fallback) return true
  const risk = row.critical || row.star ? 'red' : 'amber'
  return row.source === 'rule' && row.confidence === null && row.risk === risk
}

const CLAUSE = z
  .strictObject({
    id: TOKEN,
    anchorId: TOKEN,
    document: ID,
    chapter: z.string(),
    number: z.string(),
    page: ID.nullable(),
    bbox: BOX.nullable(),
    uncertain: z.boolean(),
    package: z.string(),
    table: KEY,
    section: z.string().regex(/^sec-(?:0[1-9]|1[0-2])$/),
    confidence: z
      .string()
      .regex(/^(?:\d{1,2}(?:\.\d+)?|100(?:\.0+)?)$/)
      .nullable(),
    risk: z.enum(['red', 'amber', 'green']),
    critical: z.boolean(),
    star: z.boolean(),
    source: z.enum(['rule', 'ai']),
    isolated: z.boolean().exactOptional(),
    fallback: z.boolean().exactOptional(),
    text: z.string(),
    original: z.string(),
    confirmed: z.boolean(),
    template: z.string(),
    fields: z.array(z.string()),
  })
  .refine(
    (row) =>
      !row.isolated ||
      (row.source === 'rule' &&
        row.confidence === null &&
        row.risk !== 'green' &&
        row.text === LOCAL_NOTICE &&
        row.original === LOCAL_NOTICE),
  )
  .refine(validFallback)
  .refine((row) => row.uncertain || !!(row.page && row.bbox))
  .refine((row) => row.table !== 'templates' || row.source === 'rule') satisfies z.ZodType<Clause>

const DELTA = z
  .strictObject({
    action: z.enum(['add', 'delete', 'replace', 'uncertain']),
    before: CLAUSE.nullable(),
    after: CLAUSE.nullable(),
  })
  .refine((row) => !!(row.before || row.after))
const STATE = z.enum(['locked', 'not_started', 'in_progress', 'confirmed', 'needs_review'])
export const TENDER = z.strictObject({
  id: ID,
  revision: ID,
  status: z.enum([
    'empty',
    'scanning',
    'choose_package',
    'decomposing',
    'ready',
    'updating',
    'review_delta',
  ]),
  job: ID.nullable(),
  packages: z.array(z.strictObject({ ref: TOKEN, name: TOKEN })),
  package: z.string(),
  tenderCode: z
    .string()
    .nullable()
    .transform((value) => value ?? ''),
  maxBidLimitWan: AMOUNT.nullable(),
  states: z.array(STATE).length(6),
  tables: z.record(KEY, z.array(CLAUSE)),
  changes: z.array(DELTA),
}) satisfies z.ZodType<Tender>

function scope(data: Tender) {
  const refs = data.packages.map((item) => item.ref)
  if (new Set(refs).size !== refs.length) throw new PublicError('标包重复，请刷新并核对招标文件。')
  const rows = Object.values(data.tables).flat()
  if (data.package) confirmedScope(refs, data.package, rows)
  else if (
    rows.length ||
    data.changes.length ||
    ['ready', 'review_delta', 'updating'].includes(data.status)
  )
    throw new PublicError('标包与拆解结果不一致，请刷新并重新核对。')
  for (const item of data.changes) {
    if (item.before) confirmedScope(refs, data.package, [item.before])
    if (item.after) confirmedScope(refs, data.package, [item.after])
  }
}

/** 输入项目及解析后的六表，返回项目绑定的快照。旧版、串表、串包、选包缺失均抛公开错误。 */
export function bindTables(ref: Receipt, data: Tender) {
  if (data.id !== ref.id || data.revision !== ref.revision)
    throw new PublicError('项目已有更新，请刷新后核对改动。')
  if (data.status === 'choose_package' && (!data.packages.length || data.package))
    throw new PublicError('无法确定标包，请刷新后核对文件。')
  scope(data)
  for (const [key, rows] of Object.entries(data.tables)) {
    if (rows.some((row) => row.table !== key)) throw new PublicError('条款与底表不匹配，请重新加载。')
  }
  return data
}

export const WATERMARK = z.strictObject({
  anchorId: TOKEN,
  revision: ID,
  page: ID,
  bbox: BOX,
  imageBase64: z.base64().startsWith('iVBORw0KGgo'),
})
/** 输入项目版本与所选来源，返回预览结构校验器。版本、锚点、页框不一致时校验失败。 */
export function boundPage(ref: Receipt, item: Clause) {
  return WATERMARK.refine((row) => {
    if (row.anchorId !== item.anchorId || row.revision !== ref.revision || row.page !== item.page)
      return false
    const box = item.bbox
    return (
      box &&
      box.x0 === row.bbox.x0 &&
      box.x1 === row.bbox.x1 &&
      box.y0 === row.bbox.y0 &&
      box.y1 === row.bbox.y1
    )
  })
}
