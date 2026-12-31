// 终检归属、放行前置和发布清单。扫描简报永远不参与权限或合规判定。
// 扫描和豁免不推进输入版，只有发布和已投归档各推进一版。
import { type ArchiveInput, type Basis, type Format, reviewOpen } from './review.ts'
import { type Job, type Project, PublicError, type Receipt, type Stage } from './viewState.ts'

export const KINDS = ['redlines', 'placeholders', 'consistency', 'deferred', 'diff'] as const
type Kind = (typeof KINDS)[number]
type Summary = { open: number; red: number; closed: number }
type Waiver = { id: number; issue: string; reason: string; alias: string; at: string }
export interface Issue {
  id: string
  kind: Kind
  rule: string
  title: string
  risk: 'red' | 'amber' | 'green'
  state: 'closed' | 'waived' | 'open'
  stage: number
  section: string
  row: number
  column: number
  anchorId: string
  finding: string
  hint: string
  waiver: Waiver | null
}
export type FinalFile = { format: Format; size: number; digest: string }
export interface Report extends Basis {
  readonly fallback?: boolean
  inputRevision: number
  states: Stage[]
  status: 'empty' | 'processing' | 'ready' | 'exporting' | 'published' | 'stale'
  review: number | null
  job: number | null
  summary: Summary & { legacy: number }
  checks: (Summary & { kind: Kind })[]
  issues: Issue[]
  brief: string
  canExport: boolean
  snapshot: number | null
  formats: Format[]
  files: FinalFile[]
}
type Queue = Receipt & { job: number }
type Active = Receipt & { review: number; confirmed: true }
type ArchiveResult = Receipt &
  (
    | { mode: 'submitted'; snapshot: number; history: number; job: number }
    | { mode: 'abandoned'; snapshot: null; history: null; job: null }
  )
export interface ReviewPort {
  current: (project: Receipt) => Promise<Report>
  scan: (value: Receipt & { proofId: string }, key: string) => Promise<Queue>
  waive: (
    value: Active & { issue: string; reason: string },
    key: string,
  ) => Promise<Receipt & { review: number; decision: number }>
  publish: (value: Active & { formats: Format[] }, key: string) => Promise<Queue>
  archive: (value: ArchiveInput, key: string) => Promise<ArchiveResult>
  download: (id: number, snapshot: number, file: FinalFile) => Promise<Blob>
  job: (id: number, project: number, kind: 'review_scan' | 'final_export') => Promise<Job>
}
/** 输入报告与当前项目状态，若发布与归档版本不匹配则抛出公开冲突。 */
export function checkVersion(report: Report, status: Project['status']) {
  const delta = report.status === 'published' ? (status === 'archived' ? 2 : 1) : 0
  if (
    !reviewOpen(report.states) ||
    report.inputRevision + delta !== report.revision ||
    status === 'abandoned'
  )
    throw new PublicError('项目版本或前置确认已变化，请重新加载终审。')
}
/** 输入当前报告，标识旧名称核对盲区。豁免本身不能消除覆盖不足。 */
export function legacyWarning(report: Report) {
  return report.issues.some((issue) => issue.rule === 'LEGACY_UNVERIFIED')
}
/** 输入终检条目，返回是否必须整改或明确处置，不将黄色提示等同于红项。 */
export function mandatory(issue: Issue) {
  return (
    issue.state === 'open' && (issue.risk === 'red' || issue.kind === 'deferred' || issue.kind === 'diff')
  )
}
/** 输入报告与本轮问题号，仅开放可人工处置的未闭环红黄项。 */
export function canWaive(report: Report, id: string) {
  const issue = report.issues.find((item) => item.id === id)
  return (
    report.status === 'ready' &&
    report.review !== null &&
    reviewOpen(report.states) &&
    !!issue &&
    issue.state === 'open' &&
    issue.kind !== 'diff' &&
    issue.risk !== 'green'
  )
}
/** 输入报告，核对发布的不可豁免前置与必须处理项。仅用于拒绝相互矛盾的回执。 */
export function consistentRelease(report: Report) {
  return (
    report.review !== null &&
    reviewOpen(report.states) &&
    report.summary.red === 0 &&
    !report.issues.some(mandatory) &&
    report.checks.some((check) => check.kind === 'diff' && check.closed > 0 && check.open === 0)
  )
}

/** 输入报告，检查是否具备请求导出的条件，服务端仍须复核本版扫描和零字差异。 */
export function exportAllowed(report: Report) {
  return report.status === 'ready' && report.canExport && consistentRelease(report)
}

function sameManifest(previous: Report, report: Report) {
  return (
    previous.snapshot === report.snapshot &&
    previous.files.length === report.files.length &&
    previous.files.every((file) =>
      report.files.some(
        (next) => next.format === file.format && next.digest === file.digest && next.size === file.size,
      ),
    )
  )
}
/** 输入授权项目、本次回执与可用的上一版，核对冻结输入、扫描和不可变清单。拒绝错包错版、失效或倒退。 */
export function checkPublication(project: Project, report: Report, previous?: Report) {
  const conflict = new PublicError('正式成品与当前终审依据不符，请重新进入阶段六核对。')
  if (report.status !== 'published') {
    if (
      previous?.status === 'published' ||
      project.states[5] === 'confirmed' ||
      project.status === 'archived'
    )
      throw conflict
    return
  }
  if (!published(project, report)) throw conflict
  if (previous) checkContinuity(previous, report, conflict)
}
function published(project: Project, report: Report) {
  return (
    project.stage === 6 &&
    ['review', 'archived'].includes(project.status) &&
    project.states[5] === 'confirmed' &&
    !!report.snapshot &&
    !!report.package.trim() &&
    !!report.proofId &&
    consistentRelease(report)
  )
}
function sameInput(before: Report, after: Report) {
  return (
    before.id === after.id &&
    before.inputRevision === after.inputRevision &&
    before.package === after.package &&
    before.proofId === after.proofId &&
    before.review === after.review &&
    before.revision <= after.revision
  )
}
function checkContinuity(before: Report, after: Report, error: PublicError) {
  if (!sameInput(before, after)) throw error
  if (before.status === 'published' && !sameManifest(before, after)) throw error
  if (
    before.status === 'exporting' &&
    (before.formats.length !== after.formats.length ||
      before.formats.some((format) => !after.formats.includes(format)))
  )
    throw error
}
