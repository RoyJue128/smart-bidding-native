// 只在本版授权回执中按扫描号和问题号重建定位。片段不携带正文、理由或原件地址。
// 沿来源回跳时重新读取冻结章节，不以网址中的行列、分组或锚点作为授权。
import type { MatchSet } from '../domain/matching.ts'
import { chapterRemedy, LOST, type Remedy, sameScope } from '../domain/remedy.ts'
import { reviewOpen } from '../domain/review.ts'
import type { Issue, Report } from '../domain/reviewReport.ts'
import type { Tender } from '../domain/tenders.ts'
import { PublicError } from '../domain/viewState.ts'
import type { Book } from '../domain/writing.ts'

export { LOST, NO_ANCHOR, type Remedy } from '../domain/remedy.ts'
export type Origin = { doc: Tender; book?: Book; set?: MatchSet }
const CODE = /^[A-Za-z0-9_:.\-]{1,160}$/
function fragment(report: Report, issue: Issue) {
  const target = issue.stage === 1 ? issue.anchorId : issue.stage === 2 ? issue.finding : issue.section
  if (![report.package, report.proofId, issue.id, issue.rule].every((value) => CODE.test(value))) return ''
  const values = new URLSearchParams({
    review: String(report.revision),
    project: String(report.id),
    lot: report.package,
    scan: String(report.review),
    proof: report.proofId,
    issue: issue.id,
    rule: issue.rule,
    stage: String(issue.stage),
  })
  if (target && !CODE.test(target)) return ''
  if (target) values.set('target', target)
  if (issue.row) values.set('row', String(issue.row))
  if (issue.column) values.set('column', String(issue.column))
  return '#' + values
}
/** 输入已获准的阶段路径、当前报告和条目，返回不含文档信息的回跳地址。非法代号抛公开错误。 */
export function remedyPath(path: string, report: Report, issue: Issue) {
  const hash = fragment(report, issue)
  if (!hash) throw new PublicError(LOST)
  return path + hash
}
/** 输入新读报告与页内标记，仅当整份定位绑定仍一致时返回原问题。无匹配返回空。 */
export function returnIssue(report: Report, hash: string) {
  if (
    !hash ||
    report.status !== 'ready' ||
    !report.review ||
    report.inputRevision !== report.revision ||
    !reviewOpen(report.states)
  )
    return
  const id = new URLSearchParams(hash.slice(1)).get('issue')
  const issue = report.issues.find((row) => row.id === id)
  return issue && fragment(report, issue) === hash ? issue : undefined
}
function direct(issue: Issue, stage: number, origin: Origin): Remedy {
  if (stage !== issue.stage) throw new PublicError(LOST)
  if (stage === 1 && issue.anchorId) {
    const rows = Object.values(origin.doc.tables)
      .flat()
      .filter((row) => row.anchorId === issue.anchorId)
    if (rows.length !== 1) throw new PublicError(LOST)
    return { issue, anchor: issue.anchorId }
  }
  if (stage === 2 && issue.finding && !origin.set?.findings.some((item) => item.id === issue.finding))
    throw new PublicError(LOST)
  return { issue }
}
/** 输入本版终审、当前阶段快照及授权章节读取器，返回核实后的定位。错版、来源不符或读取失败时拒绝。 */
export async function resolveRemedy(
  report: Report,
  hash: string,
  stage: number,
  origin: Origin,
  readBook: () => Promise<Book>,
): Promise<Remedy> {
  const issue = returnIssue(report, hash)
  if (!issue || !sameScope(report, origin.doc)) throw new PublicError(LOST)
  if (origin.set && !sameScope(report, origin.set)) throw new PublicError(LOST)
  if (issue.stage !== 4) return direct(issue, stage, origin)
  // 0/0 仅提示核查范围，不替用户选中任意一章或推断来源。
  if (!issue.row && !issue.column) return direct(issue, stage, origin)
  const book = origin.book ?? (await readBook())
  if (!sameScope(report, book)) throw new PublicError(LOST)
  return chapterRemedy(issue, book, origin.doc, stage)
}
