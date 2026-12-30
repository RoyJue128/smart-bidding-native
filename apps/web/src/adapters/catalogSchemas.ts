// 工作台资料、历史与规则接口边界。按服务端对象版本转换为可显示快照。
// 原件只接受带水印的页图，历史块须清洗完成且处于可用状态才可展示。
import { z } from 'zod'

import { CATEGORY_CODES, FIELDS, reading } from '../domain/library.ts'
import { parseRules } from '../domain/rules.ts'
import { ID } from './jobs.ts'

z.config({ jitless: true })
export const KIND = z.enum(['library', 'history'])
export const OUTCOME = z.enum(['won', 'submitted', 'lost'])
export const CATEGORY = z.enum(['company', 'qualification', 'contract', 'product', 'template'])
export const TITLE = z.string().trim().min(1).max(120)
const COUNT = z.int().nonnegative()
const PAGE = z.enum(['stamp', 'date', 'scope'])
const BASE = {
  id: ID,
  revision: ID,
  title: TITLE,
  job: ID.nullable(),
  pages: COUNT.nullable().transform((value) => value ?? 0),
  status: z.enum(['processing', 'pending_review', 'indexing', 'ready', 'blocked']),
}
const FIELD = z
  .strictObject({
    name: z.enum(Object.keys(FIELDS) as (keyof typeof FIELDS)[]),
    value: z
      .string()
      .nullable()
      .transform((value) => value ?? ''),
    confidence: z.string().nullable(),
    low: z.boolean(),
    page: ID,
  })
  .transform(({ name, value, page, confidence, low }) => ({
    name,
    value,
    page,
    ...reading(confidence, low),
  }))
export const ASSET = z
  .strictObject({
    ...BASE,
    category: CATEGORY,
    fields: z.array(FIELD),
    risk: z.enum(['expired', 'expiring', 'missing', 'review', 'valid']),
    missing: z.array(PAGE),
    expiry: z.enum(['valid', 'expiring', 'expired', 'unknown']).nullable(),
  })
  .refine(
    (row) =>
      new Set(row.fields.map((field) => field.name)).size === row.fields.length &&
      row.fields.every((field) => field.page <= row.pages),
  )
  .transform((row) => ({
    ...row,
    category: CATEGORY_CODES[row.category],
    code: row.fields.find((field) => field.name === 'code')?.value ?? '',
    review: row.status === 'pending_review' || row.risk === 'review',
  }))

const BLOCK = z.strictObject({ chapter: z.string(), text: z.string(), page: ID })
export const BID = z
  .strictObject({
    ...BASE,
    source: z.enum(['system_archive', 'local_upload']),
    outcome: OUTCOME,
    bidCode: z.string().nullable(),
    submittedAt: z.iso.date().nullable(),
    sanitized: z.boolean(),
    blocks: z.array(BLOCK),
  })
  .transform(({ blocks, sanitized, ...row }) => {
    const clean = sanitized && row.status === 'ready'
    const visible = clean ? blocks : []
    return { ...row, code: row.bidCode ?? '', clean, blocks: visible, count: visible.length }
  })
  .refine((row) => row.blocks.every((block) => block.page <= row.pages))

const STATS = z.strictObject({ total: COUNT, warnings: COUNT, won: COUNT, lost: COUNT, submitted: COUNT })
export const ASSETS = z.strictObject({ items: z.array(ASSET), stats: STATS })
export const BIDS = z.strictObject({ items: z.array(BID), stats: STATS })
export const RULE_INPUT = z.strictObject({
  revision: COUNT,
  certWarnDays: ID,
  starSymbols: z.array(z.enum(['*', '★', '▲'])),
  limitWarnPct: z.string(),
  requiredContractPages: z.array(PAGE),
})
export const RULES = RULE_INPUT.transform(parseRules)
export const IMAGE = z.strictObject({
  id: ID,
  revision: ID,
  page: ID,
  imageBase64: z.base64().startsWith('iVBORw0KGgo'),
})
export const HIT = z.strictObject({
  kind: z.enum(['asset', 'history']),
  id: ID,
  revision: ID,
  page: ID,
  text: z.string(),
})
