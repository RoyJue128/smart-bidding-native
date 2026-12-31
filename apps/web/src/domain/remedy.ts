// 仅按本版终检切分规则定位章节、段落或单元格。保留空行和原有分隔符。
// 范本和偏离表只指向已有核对来源，不提供填值、推定或放行操作。
import type { Group } from './matching.ts'
import type { Issue, Report } from './reviewReport.ts'
import type { Tender } from './tenders.ts'
import { PublicError } from './viewState.ts'
import type { Book, Section } from './writing.ts'

export const LOST = '终审定位已失效，请核对当前版本和扫描号。来源已变化时，请逐阶段重新确认、排版并终检。'
export const NO_ANCHOR = '范本来源待核，缺少唯一已确认的原文位置。请核对本包招标文件。'
type Spot = { before: string; text: string; after: string }
export type Remedy = { issue: Issue; spot?: Spot; anchor?: string; group?: Group }
const SEPARATOR = '｜'

/** 输入当前报告和已授权快照，返回项目、包、版本与阶段是否一致，无异常。 */
export function sameScope(report: Report, value: Pick<Book, 'id' | 'revision' | 'package' | 'states'>) {
  return (
    report.id === value.id &&
    report.revision === value.revision &&
    report.package === value.package &&
    report.states.length === value.states.length &&
    report.states.every((state, index) => value.states[index] === state)
  )
}
function cell(line: string, column: number, paragraph: boolean) {
  if (paragraph) {
    if (column !== 0) throw new PublicError(LOST)
    return { start: 0, text: line }
  }
  const cells = line.split(SEPARATOR)
  const text = cells[column - 1]
  if (text === undefined) throw new PublicError(LOST)
  return { start: line.length - cells.slice(column - 1).join(SEPARATOR).length, text }
}
function locate(section: Section, issue: Issue): Spot {
  const content = section.human.replace(/\r\n?/g, '\n')
  const lines = content.split('\n')
  const line = lines[issue.row - 1]
  if (line === undefined) throw new PublicError(LOST)
  const { start, text } = cell(line, issue.column, section.mode === 'template' || section.mode === 'text')
  // 与终检一致，仅核对时归一化；展示时保留原字形和空白。
  if (
    issue.kind === 'placeholders' &&
    !/【待补充(?:[:：][^】]*)?】/u.test(text.normalize('NFKC').replace(/\s/gu, ''))
  )
    throw new PublicError(LOST)
  const offset = content.length - lines.slice(issue.row - 1).join('\n').length + start
  return { before: content.slice(0, offset), text, after: content.slice(offset + text.length) }
}
function templateAnchor(doc: Tender, section: Section) {
  if (!section.anchor) return
  const rows = Object.values(doc.tables)
    .flat()
    .filter((row) => row.anchorId === section.anchor)
  const [row] = rows
  if (
    rows.length !== 1 ||
    !row ||
    row.table !== 'templates' ||
    !row.confirmed ||
    row.uncertain ||
    !row.page ||
    !row.bbox
  )
    return
  if (!['', doc.package].includes(row.package)) return
  return row.anchorId
}
function source(section: Section, doc: Tender, stage: number): Omit<Remedy, 'issue'> {
  if (section.mode === 'template') {
    if (stage !== 4 && stage !== 1) throw new PublicError(LOST)
    const anchor = templateAnchor(doc, section)
    if (!anchor && stage === 1) throw new PublicError(NO_ANCHOR)
    return anchor ? { anchor } : {}
  }
  if (stage !== 4 && (stage !== 2 || section.mode === 'text')) throw new PublicError(LOST)
  return groupOf(section)
}
function groupOf(section: Section): Pick<Remedy, 'group'> {
  if (section.mode === 'key') return { group: 'redlines' }
  if (section.mode === 'technical') return { group: 'technical' }
  return {}
}
/** 输入终审条目与当前章节快照，返回真实坐标及可核来源。越级、错页或缺证据时拒绝定位。 */
export function chapterRemedy(issue: Issue, book: Book, doc: Tender, stage: number): Remedy {
  if (book.status !== 'confirmed') throw new PublicError(LOST)
  const rows = book.sections.filter((item) => item.id === issue.section)
  const [section] = rows
  if (rows.length !== 1 || !section?.confirmed) throw new PublicError(LOST)
  const spot = locate(section, issue)
  const origin = source(section, doc, stage)
  return stage === 4 ? { issue, spot, ...origin } : { issue, ...origin }
}
