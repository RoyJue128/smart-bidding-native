// 阶段六只读当前项目与扫描回执，不把进度或排队当成已发布。
// 失效重扫重新取得排版证明，旧决定和旧素材不得沿用。
import {
  archiveChoice,
  type ArchiveMode,
  chosenFormats,
  type Format,
  requireReport,
  waiverReason,
} from '../domain/review.ts'
import {
  canWaive,
  checkPublication,
  checkVersion,
  exportAllowed,
  type Report,
  type ReviewPort,
} from '../domain/reviewReport.ts'
import type { Tender } from '../domain/tenders.ts'
import {
  type Project,
  type ProjectsPort,
  PublicError,
  type Receipt,
  STAGE_CONFLICT,
} from '../domain/viewState.ts'
import { eligible, type Layout } from './layout.ts'
import { submission } from './projects.ts'
import { type Origin, type Remedy, resolveRemedy } from './remedy.ts'

export type { ArchiveMode, Format } from '../domain/review.ts'
export { FORMATS, GROUPS, MIN_REASON, waiverLength } from '../domain/review.ts'
export type { Issue, Report } from '../domain/reviewReport.ts'
export { canWaive, exportAllowed, legacyWarning, mandatory } from '../domain/reviewReport.ts'
export type Review = ReturnType<typeof createReview>
export type ReviewSnapshot = { project: Project; report: Report; doc?: Tender }
const CHANGED = '终审依据已变化，请刷新后核对当前版本与扫描号。'

function reference({ id, revision }: Receipt) {
  return { id, revision }
}
function bind(project: Project, report: Report) {
  if (project.id !== report.id || project.revision !== report.revision) throw new PublicError(CHANGED)
  checkVersion(report, project.status)
  if (project.states.some((state, index) => state !== report.states[index])) throw new PublicError(CHANGED)
}
function current(report: Report) {
  if (report.status !== 'ready' || !report.review) throw new PublicError(CHANGED)
  return { ...reference(report), review: report.review, confirmed: true as const }
}
function decisions(port: ReviewPort) {
  const waive = submission(port.waive)
  const publish = submission(port.publish)
  const archive = submission(port.archive)
  return {
    async waive(report: Report, issue: string, text: string, confirmed: boolean) {
      if (!canWaive(report, issue)) throw new PublicError(CHANGED)
      const reason = waiverReason(text, confirmed)
      return waive({ ...current(report), issue, reason })
    },
    async publish(report: Report, formats: Format[], confirmed: boolean) {
      if (!exportAllowed(report)) throw new PublicError(CHANGED)
      return publish({ ...current(report), formats: chosenFormats(formats, confirmed) })
    },
    async published(project: Project) {
      if (project.states[5] !== 'confirmed') return null
      const report = await port.current(project)
      bind(project, report)
      checkPublication(project, report)
      if (report.status !== 'published') throw new PublicError(CHANGED)
      return report.snapshot
    },
    async archive(project: Project, mode: ArchiveMode | '', snapshot: number | null, approved: boolean) {
      if (['archived', 'abandoned'].includes(project.status)) throw new PublicError(CHANGED)
      if (mode === 'submitted' && project.states[5] !== 'confirmed') throw new PublicError(CHANGED)
      return archive(archiveChoice(project, mode, snapshot, approved))
    },
    async download(report: Report, format: Format) {
      const file = report.files.find((entry) => entry.format === format)
      if (report.status !== 'published' || !report.snapshot || !file || !report.formats.includes(format))
        throw new PublicError(CHANGED)
      return port.download(report.id, report.snapshot, file)
    },
  }
}
function reader(port: ReviewPort, layout: Layout, readProject: ProjectsPort['project']) {
  return async function load(id: number, prior?: Report): Promise<ReviewSnapshot> {
    const project = await readProject(id, 6)
    const report = await port.current(project)
    bind(project, report)
    checkPublication(project, report, prior)
    // 阶段六与报告端口已联查冻结标包和排版证明。发布、归档只推进项目版，不能按新项目版读取六表。
    if (report.status === 'published') return { project, report }
    const source = await layout.writing.matching.tender.load(id)
    bind(source.project, report)
    if (!source.doc.package || report.package !== source.doc.package) throw new PublicError(CHANGED)
    return { ...source, report }
  }
}
/** 输入终审端口、排版用例和阶段授权读取器，返回本包终审和交付操作。权限、版本或依据冲突时拒绝。 */
export function createReview(port: ReviewPort, layout: Layout, readProject: ProjectsPort['project']) {
  const scan = submission(port.scan)
  return {
    layout,
    ...decisions(port),
    /** 输入阶段快照与回跳标记，返回本次扫描核实的定位。来源错版或越权时拒绝跳转。 */
    async locate<T extends Origin & { project: Project }>(
      snapshot: T,
      stage: number,
      hash: string,
    ): Promise<T & { remedy?: Remedy }> {
      if (!hash) return snapshot
      const report = await port.current(snapshot.project)
      bind(snapshot.project, report)
      const remedy = await resolveRemedy(report, hash, stage, snapshot, async () => {
        const current = await layout.writing.load(report.id, 4)
        if (!('book' in current)) throw new PublicError(CHANGED)
        return current.book
      })
      return { ...snapshot, remedy }
    },
    load: reader(port, layout, readProject),
    async scan(report: Report) {
      if (!['empty', 'stale', 'ready'].includes(report.status)) throw new PublicError(CHANGED)
      const { layout: data } = await layout.load(report.id, reference(report))
      if (data.status !== 'confirmed' || !eligible(data) || !data.proof)
        throw new PublicError(STAGE_CONFLICT)
      const proofId = data.proof.proofId
      requireReport({ ...reference(data), package: data.package, proofId }, report)
      return scan({ ...reference(report), proofId })
    },
    async job(report: Report) {
      if (!report.job || !['processing', 'exporting'].includes(report.status))
        throw new PublicError(CHANGED)
      return port.job(
        report.job,
        report.id,
        report.status === 'processing' ? 'review_scan' : 'final_export',
      )
    },
  }
}
