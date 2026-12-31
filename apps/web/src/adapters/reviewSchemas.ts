// 校验五组回执、项目版本与独立任务的关联，禁止把排队或失效数据当正式成品。
// 校验只用于拒绝矛盾数据，统计显示和放行结论均来自报告。
import { z } from 'zod'

import { FORMATS, MIN_REASON, waiverLength } from '../domain/review.ts'
import { consistentRelease, type Issue, KINDS, type Report } from '../domain/reviewReport.ts'
import { ID, RECEIPT } from './jobs.ts'
import { HASH } from './matchSchemas.ts'

z.config({ jitless: true })
const COUNT = z.int().nonnegative()
const LABEL = z.string().min(1)
const STAGE = z.enum(['locked', 'not_started', 'in_progress', 'confirmed', 'needs_review'])
const TALLY = z.strictObject({ open: COUNT, red: COUNT, closed: COUNT })
export const WAIVER_REASON = LABEL.refine((value) => waiverLength(value) >= MIN_REASON)
const WAIVER = z.strictObject({
  id: ID,
  issue: LABEL,
  reason: WAIVER_REASON,
  alias: LABEL,
  at: z.iso.datetime({ offset: true }),
})
const ISSUE = z
  .strictObject({
    id: LABEL,
    kind: z.enum(KINDS),
    rule: LABEL,
    title: LABEL,
    risk: z.enum(['green', 'amber', 'red']),
    state: z.enum(['open', 'closed', 'waived']),
    stage: ID.max(5),
    section: z.string(),
    row: COUNT,
    column: COUNT,
    anchorId: z.string(),
    finding: z.string(),
    hint: z.string(),
    waiver: WAIVER.nullable(),
  })
  .refine(validIssue)
export const FORMAT = z.enum(FORMATS)
const FILE = z.strictObject({ format: FORMAT, size: ID, digest: HASH })
export const FORMATS_BODY = z.array(FORMAT).min(1).refine(unique)
export const ARCHIVE = z.discriminatedUnion('mode', [
  RECEIPT.extend({ mode: z.literal('submitted'), snapshot: ID, history: ID, job: ID }),
  RECEIPT.extend({ mode: z.literal('abandoned'), snapshot: z.null(), history: z.null(), job: z.null() }),
])
function unique(values: unknown[]) {
  return new Set(values).size === values.length
}
function validIssue(issue: Issue) {
  if ((issue.risk === 'green') !== (issue.state === 'closed')) return false
  if (issue.state === 'waived') return issue.kind !== 'diff' && issue.waiver?.issue === issue.id
  return issue.waiver === null
}
function counts(values: Issue[], sum: Report['checks'][number] | Report['summary']) {
  const opened = values.filter((item) => item.state === 'open')
  return (
    sum.open === opened.length &&
    sum.closed === values.length - opened.length &&
    sum.red === opened.filter((item) => item.risk === 'red').length
  )
}
function stats({ issues, checks, summary }: Report) {
  // 绿色行是检查通过的占位结果，豁免只改变处置状态，仍须保留原有遗留数。
  const legacy = issues.filter(
    (issue) => issue.risk !== 'green' && ['deferred', 'placeholders'].includes(issue.kind),
  )
  if (
    summary.legacy !== legacy.length ||
    !counts(issues, summary) ||
    !unique(issues.map((item) => item.id))
  )
    return false
  return checks.every(
    (check, index) =>
      check.kind === KINDS[index] &&
      counts(
        issues.filter((item) => item.kind === check.kind),
        check,
      ),
  )
}
function unreported({ status, review, job }: Report) {
  if (status === 'processing') return review !== null && job === review
  return !review && !job
}
function phase(data: Report) {
  const { status, review, job, checks, issues, brief } = data
  if (['processing', 'empty', 'stale'].includes(status))
    return unreported(data) && !checks.length && !issues.length && !brief
  if (!review || checks.length !== KINDS.length) return false
  return status === 'exporting' ? !!job && job !== review : job === null
}
function publishable(data: Report) {
  const { status, states, canExport } = data
  if (['published', 'exporting'].includes(status) && !consistentRelease(data)) return false
  if (canExport && status !== 'ready') return false
  if ((status === 'published') !== (states[5] === 'confirmed')) return false
  return true
}
function manifest({ status, files, formats, snapshot }: Report) {
  if (status !== 'published')
    return !snapshot && !files.length && (status === 'exporting') === !!formats.length
  return (
    !!snapshot &&
    !!formats.length &&
    formats.length === files.length &&
    formats.every((format) => files.some((file) => file.format === format))
  )
}
export const REPORT = RECEIPT.extend({
  fallback: z.boolean().exactOptional(),
  inputRevision: ID,
  package: LABEL,
  states: z.array(STAGE).length(6),
  status: z.enum(['empty', 'processing', 'ready', 'exporting', 'published', 'stale']),
  proofId: HASH,
  review: ID.nullable(),
  job: ID.nullable(),
  summary: TALLY.extend({ legacy: COUNT }),
  checks: z.array(TALLY.extend({ kind: z.enum(KINDS) })),
  issues: z.array(ISSUE),
  brief: z.string().refine((text) => Array.from(text).length <= 1200),
  canExport: z.boolean(),
  snapshot: ID.nullable(),
  formats: z.array(FORMAT).refine(unique),
  files: z.array(FILE),
})
  .refine(phase)
  .refine(stats)
  .refine(publishable)
  .refine(manifest) satisfies z.ZodType<Report>
