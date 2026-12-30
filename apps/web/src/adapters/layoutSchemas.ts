// 校验版式、实测字体、附件页和逐项证明，空结果不得夹带旧版证明。
// 字体名称来自实测回执，未知或未测不能映射成原厂字形。
import { z } from 'zod'

import { CHECKS, type Config, FONTS, type Rendered, SPACING, validFailures } from '../domain/layout.ts'
import { ID, RECEIPT } from './jobs.ts'
import { HASH, LABEL, VERSION } from './matchSchemas.ts'
z.config({ jitless: true })
export const CONFIG = z.strictObject({
  marginTop: z.string().regex(/^(?:[1-4]\.\d{2}|5\.00)$/),
  fontLabel: z.enum(FONTS),
  lineHeight: z.enum(SPACING),
  showSealBox: z.boolean(),
}) satisfies z.ZodType<Config>
const FONT = z.strictObject({
  selected: z.enum(FONTS),
  actual: z.string(),
  substituted: z.boolean().nullable(),
  required: z.array(LABEL),
  message: z.string(),
})
const PAGE = z
  .strictObject({
    number: ID,
    area: z.enum(['cover', 'body', 'attachment']),
    section: z.string(),
    asset: ID.nullable(),
    revision: ID.nullable(),
    sourcePage: ID.nullable(),
  })
  .refine((page) => {
    const empty = page.asset === null && page.revision === null && page.sourcePage === null
    if (page.area !== 'attachment') return empty
    if (empty) return page.section === ''
    return !!(page.asset && page.revision && page.sourcePage && page.section.trim())
  })
const DIGEST = z.union([HASH, z.literal('')])
const ENTRY = z
  .strictObject({
    section: z.string(),
    kind: z.enum(['heading', 'paragraph', 'cell']),
    row: VERSION,
    column: VERSION,
    before: DIGEST,
    after: DIGEST,
    added: VERSION,
    deleted: VERSION,
  })
  .refine(
    (entry) =>
      (entry.kind === 'heading') === (entry.row === 0) && (entry.kind === 'cell') === entry.column > 0,
  )
const PROOF = z.strictObject({
  proofId: HASH,
  added: VERSION,
  deleted: VERSION,
  passed: z.boolean(),
  failures: z.array(z.string()).refine(validFailures),
  comparisons: z.array(ENTRY),
})
const STATE = z.enum(['locked', 'not_started', 'in_progress', 'confirmed', 'needs_review'])
function attachmentStatus({ checks, proof, pages, status, states }: Rendered) {
  const entries = checks.filter((row) => row.key === 'attachments')
  if (entries.length > 1) return false
  const failed = entries[0]?.passed === false
  const unverified = pages.some((page) => page.area === 'attachment' && page.asset === null)
  if (!failed) return !unverified && !proof?.failures.includes('attachments')
  return (
    status === 'blocked' &&
    states[4] !== 'confirmed' &&
    proof?.passed === false &&
    proof.failures.includes('attachments')
  )
}
function coherent(data: Rendered) {
  if (!attachmentStatus(data)) return false
  if ((data.status === 'processing') !== (data.job !== null)) return false
  if (data.config.fontLabel !== data.font.selected) return false
  if (data.suggestion && data.suggestion.config.fontLabel !== data.config.fontLabel) return false
  if (['empty', 'processing', 'stale'].includes(data.status))
    return !data.pages.length && !data.proof && !data.checks.length
  return data.pages.every((p, i) => p.number === i + 1)
}
export const LAYOUT = RECEIPT.extend({
  package: LABEL,
  states: z.array(STATE).length(6),
  job: ID.nullable(),
  status: z.enum(['empty', 'processing', 'ready', 'blocked', 'stale', 'confirmed']),
  config: CONFIG,
  suggestion: z.strictObject({ source: z.literal('local_rule'), reason: LABEL, config: CONFIG }).nullable(),
  font: FONT,
  pages: z.array(PAGE),
  checks: z.array(
    z.strictObject({
      key: z.string().refine((value) => Object.hasOwn(CHECKS, value)),
      passed: z.boolean(),
    }),
  ),
  proof: PROOF.nullable(),
}).refine(coherent) satisfies z.ZodType<Rendered>
