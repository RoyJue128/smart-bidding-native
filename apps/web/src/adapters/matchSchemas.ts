// 严格解析同源报价、匹配与证据版本。只接收有定位的证据和确定的小数字符串。
// 不接收链接、原始文件、任意调用指令，候选与已采用证据分别校验。
import { z } from 'zod'

import type { MatchSet, Material, Totals } from '../domain/matching.ts'
import type { Offer } from '../domain/priceInput.ts'
import { ID, RECEIPT } from './jobs.ts'

z.config({ jitless: true })
export const VERSION = z.int().nonnegative()
export const LABEL = z.string().trim().min(1)
const DECIMAL = z.string().regex(/^(?:0|[1-9]\d*)(?:\.\d+)?$/)
const MONEY = z.string().regex(/^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/)
const ROW = z.strictObject({
  itemName: LABEL,
  qty: z
    .string()
    .regex(/^(?:0|[1-9]\d{0,9})(?:\.\d{1,2})?$/)
    .regex(/[1-9]/),
  unitPriceWan: z.string().regex(/^(?:0|[1-9]\d{0,9})(?:\.\d{1,4})?$/),
  role: z.enum(['item', 'whole', 'part']),
})
const PARAM = z
  .strictObject({ key: z.enum(['powerW', 'windMs', 'shell']), value: LABEL })
  .refine((p) => p.key === 'shell' || DECIMAL.regex(/[1-9]/).safeParse(p.value).success)
export const OFFER = z
  .strictObject({
    rows: z.array(ROW),
    parameters: z.array(PARAM),
    omittedWan: MONEY,
    roundingAccepted: z.boolean(),
  })
  .refine(
    (o) => new Set(o.parameters.map((p) => p.key)).size === o.parameters.length,
  ) satisfies z.ZodType<Offer>
export const TOTALS = z.strictObject({
  subtotalsWan: z.array(MONEY),
  totalWan: MONEY,
  partsWan: MONEY,
  ratio: DECIMAL.nullable(),
  limitWan: MONEY.nullable(),
  roundingRequired: z.boolean(),
}) satisfies z.ZodType<Totals>
export const HASH = z.string().regex(/^[a-f0-9]{64}$/)
export const PREVIEW = z
  .strictObject({ revision: ID, ruleVersion: VERSION, offer: OFFER, totals: TOTALS, previewHash: HASH })
  .refine((value) => value.offer.rows.length === value.totals.subtotalsWan.length)
export const TRIAL = z.strictObject({
  benchmarkWan: DECIMAL,
  deviationPct: z.string().regex(/^-?\d+(?:\.\d+)?$/),
  score: DECIMAL,
  hypothetical: z.literal(true),
})
const NON_CONTRACT = RECEIPT.extend({
  purpose: z.enum(['certificate', 'catalog', 'screenshot', 'commitment', 'compatLetter', 'compatProof']),
})
export const MATERIAL = z.union([
  NON_CONTRACT,
  RECEIPT.extend({
    purpose: z.literal('contract'),
    signedDate: z.iso.date(),
    voltageKv: z.string().regex(/^[1-9]\d*$/),
    scope: LABEL,
  }),
]) satisfies z.ZodType<Material>
// 仅匹配回执会补齐合同列。非合同记录须三列均为空串，进入业务层前移除。
const READ_MATERIAL = z.union([
  MATERIAL,
  NON_CONTRACT.extend({
    signedDate: z.literal(''),
    voltageKv: z.literal(''),
    scope: z.literal(''),
  }).transform(({ id, revision, purpose }) => ({ id, revision, purpose })),
])
export const EVIDENCE = RECEIPT.extend({ kind: z.enum(['asset', 'history']), page: ID })
export const RISK = z.enum(['red', 'amber', 'green'])
const FINDING = z.strictObject({
  fallback: z.boolean().exactOptional(),
  id: LABEL,
  anchorId: z.string(),
  group: z.enum(['redlines', 'qualification', 'scoring', 'technical', 'pricing']),
  rule: LABEL,
  risk: RISK,
  reason: LABEL,
  missing: z.array(z.string()),
  evidence: z.array(EVIDENCE),
  candidates: z.array(EVIDENCE),
  advice: z.string(),
})
export const REVIEW = z.union([z.literal(0), z.literal(6)])
const DECISION = z.strictObject({
  finding: LABEL,
  action: z.enum(['added_asset', 'referenced_history', 'deferred', 'manual_note']),
  reason: z.string(),
  source: EVIDENCE.nullable(),
  reviewStage: REVIEW,
})
const STATE = z.enum(['locked', 'not_started', 'in_progress', 'confirmed', 'needs_review'])
export const MATCH = RECEIPT.extend({
  ruleVersion: VERSION,
  package: LABEL,
  status: z.enum(['empty', 'processing', 'ready', 'confirmed', 'stale']),
  job: ID.nullable(),
  states: z.array(STATE).length(6),
  offer: OFFER,
  totals: TOTALS,
  materials: z.array(READ_MATERIAL),
  findings: z.array(FINDING),
  decisions: z.array(DECISION),
  performanceScore: DECIMAL,
  deduction: DECIMAL,
})
  .refine((value) => value.states[0] === 'confirmed' && value.states[1] !== 'locked')
  .refine((value) => value.status !== 'processing' || !!value.job)
  .refine(
    (value) =>
      !['empty', 'stale'].includes(value.status) || (!value.findings.length && !value.decisions.length),
  )
  .refine((value) => new Set(value.findings.map((row) => row.id)).size === value.findings.length)
  .refine(
    (value) => value.status !== 'ready' || value.offer.rows.length === value.totals.subtotalsWan.length,
  ) satisfies z.ZodType<MatchSet>
