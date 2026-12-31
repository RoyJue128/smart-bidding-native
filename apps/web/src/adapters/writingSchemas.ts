// 核对当前包大纲、章节和版本历史的同源响应。
// 不转换正文空白、金额或服务端提示，不接受地址、指令或额外写入字段。
import { z } from 'zod'

import type { Book, Chapter, Outline } from '../domain/writing.ts'
import { ID, RECEIPT, WRITE } from './jobs.ts'
import { EVIDENCE, HASH, VERSION } from './matchSchemas.ts'

z.config({ jitless: true })
export const KEY = z.string().regex(/^[a-zA-Z0-9_-]+$/)
const TEXT = z.string()
const LABEL = TEXT.min(1)
const LIST = z.array(TEXT)
const STATE = z.enum(['locked', 'not_started', 'in_progress', 'confirmed', 'needs_review'])
const COMMON = RECEIPT.extend({
  package: LABEL,
  states: z.array(STATE).length(6),
  status: z.enum(['empty', 'processing', 'ready', 'confirmed', 'stale']),
  job: ID.nullable(),
}).refine((row) => row.status !== 'processing' || row.job !== null)
export const COVERAGE = z
  .strictObject({
    total: VERSION,
    covered: VERSION,
    percent: TEXT.regex(/^(?:100(?:\.0+)?|\d{1,2}(?:\.\d+)?)$/),
    missing: LIST,
    mandatoryMissing: LIST,
    emptyTitles: LIST,
    ready: z.boolean(),
  })
  .refine((value) => value.covered <= value.total)
const ASSET = EVIDENCE.extend({ kind: z.literal('asset') })
const NODE = z.strictObject({
  id: KEY,
  parent: z.union([KEY, z.literal('')]),
  title: TEXT,
  scores: z.array(LABEL),
  assets: z.array(ASSET),
  anchor: TEXT,
  mode: z.enum(['text', 'template', 'opening', 'details', 'business', 'technical', 'key']),
  mandatory: z.boolean(),
}) satisfies z.ZodType<Chapter>
export const NODES = z.array(NODE)
export const OUTLINE = COMMON.safeExtend({
  fallback: z.boolean().exactOptional(),
  nodes: NODES,
  scores: z.array(z.strictObject({ anchorId: LABEL, title: LABEL })),
  assets: z.array(ASSET),
  coverage: COVERAGE,
}) satisfies z.ZodType<Outline>
const SECTION = NODE.extend({
  fallback: z.boolean().exactOptional(),
  version: VERSION,
  human: TEXT,
  draft: TEXT,
  confirmed: z.boolean(),
  history: z.array(EVIDENCE.extend({ kind: z.literal('history') })),
  hints: LIST,
  placeholders: LIST,
  fields: LIST,
})
export const BOOK = COMMON.safeExtend({
  sections: z.array(SECTION),
  totalWan: TEXT.regex(/^(?:0|[1-9]\d*)(?:\.\d{1,2})?$/),
  rmbUpper: TEXT,
}) satisfies z.ZodType<Book>
export const HISTORY = z
  .strictObject({
    id: KEY,
    revision: ID,
    versions: z.array(z.strictObject({ version: ID, text: TEXT, digest: HASH })),
  })
  .refine((row) => row.versions.every((item, i) => item.version > (row.versions[i - 1]?.version ?? 0)))
export const EDIT = z.discriminatedUnion('action', [
  WRITE.extend({
    version: VERSION,
    action: z.literal('save'),
    text: TEXT,
    confirmed: z.literal(true).optional(),
  }),
  WRITE.extend({ version: VERSION, action: z.literal('append'), paragraph: ID }),
  WRITE.extend({
    version: VERSION,
    action: z.literal('replace'),
    paragraph: ID,
    confirmed: z.literal(true),
  }),
])
