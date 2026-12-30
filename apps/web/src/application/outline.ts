// 核对标包、项目和阶段快照，并组织大纲生成、保存和人工推进。
// 编辑副本只用于显示缺口；最终覆盖、历史版本、待复核与阶段解锁均以服务端为准。
import { editable, gaps, levels } from '../domain/editorState.ts'
import type { Evidence } from '../domain/matching.ts'
import { PublicError, type Receipt, STAGE_CONFLICT } from '../domain/viewState.ts'
import type { Book, Chapter, Outline, WritingPort, WritingStage } from '../domain/writing.ts'
import { clauses } from './interpret.ts'
import type { Matching, Results } from './matching.ts'
import { submission } from './projects.ts'
import { canFinish, sectionActions } from './sections.ts'

export { addChild, editable, gaps, levels, move, removeBranch } from '../domain/editorState.ts'
export type { Chapter, Outline, WritingStage } from '../domain/writing.ts'
export type Writing = ReturnType<typeof createWriting>
export type DraftView = Results & ({ outline: Outline } | { book: Book })
const CHANGED = '目录、依据或项目版本已更新，请刷新后核对。'
function identity({ id, revision }: Receipt) {
  return { id, revision }
}
/** 输入两个带版本的来源，返回是否同一证据页，无异常。 */
export function samePage(left: Evidence, right: Evidence) {
  return (
    left.kind === right.kind &&
    left.id === right.id &&
    left.revision === right.revision &&
    left.page === right.page
  )
}
/** 输入当前标包和锚点，只返回唯一已确认的原文。找不到则不猜页。 */
export function citationFor(snapshot: Results, anchor: string) {
  const matches = clauses(snapshot.doc).filter((row) => row.anchorId === anchor && row.confirmed)
  return matches.length === 1 ? matches[0] : undefined
}
function available(value: Outline | Book) {
  return value.status === 'ready' || value.status === 'confirmed'
}
function verifySource(snapshot: Results, value: Outline | Book) {
  const { set } = snapshot
  if (
    set.id !== value.id ||
    set.package !== value.package ||
    set.revision !== value.revision ||
    value.states.some((item, index) => item !== set.states[index])
  )
    throw new PublicError(CHANGED)
}
function validate(snapshot: Results, value: Outline | Book, stage: WritingStage) {
  verifySource(snapshot, value)
  const { set } = snapshot
  if (value.states[stage - 2] !== 'confirmed' || value.states[stage - 1] === 'locked')
    throw new PublicError(STAGE_CONFLICT)
  const nodes = 'nodes' in value ? value.nodes : value.sections
  levels(nodes)
  if (available(value) && !nodes.length) throw new PublicError(CHANGED)
  if ('sections' in value && available(value) && value.totalWan !== set.totals.totalWan)
    throw new PublicError(CHANGED)
}
/** 输入原大纲与本地节点，返回去重预览与未覆盖锚点。来源矛盾时不声称覆盖，无业务异常。 */
export function coveragePreview(outline: Outline, nodes: Chapter[], local: boolean) {
  const { coverage, scores } = outline
  const preview = gaps(
    nodes,
    scores.map((item) => item.anchorId),
  )
  const missing = new Set([...preview.missing, ...(local ? [] : coverage.missing)])
  const count = local ? preview.covered : Math.min(preview.covered, coverage.covered)
  const valid = preview.total > 0 && !missing.size && count === preview.total
  const summary = local
    ? '本地预览'
    : !valid && /^100(?:\.0+)?$/.test(coverage.percent)
      ? '待核对'
      : coverage.percent + '%'
  return { preview, missing, valid, summary, count }
}
/** 输入已保存大纲，返回可请求阶段确认的条件。无有效来源、漏项或空标题均拒绝。 */
export function canAdvance(outline: Outline) {
  const { coverage, nodes, scores } = outline
  const summary = gaps(
    nodes,
    scores.map((row) => row.anchorId),
  )
  return (
    outline.status === 'ready' &&
    coverage.ready &&
    summary.complete &&
    coverage.total === summary.total &&
    coverage.covered === summary.total &&
    !coverage.missing.length &&
    !coverage.mandatoryMissing.length &&
    !coverage.emptyTitles.length &&
    /^100(?:\.0+)?$/.test(coverage.percent) &&
    nodes.some((node) => !node.parent)
  )
}

function validNode(before: Chapter | undefined, node: Chapter) {
  if (!before) return editable(node) && /^u-[a-f0-9]{32}$/.test(node.id) && !node.anchor
  if (!editable(before)) return JSON.stringify(before) === JSON.stringify(node)
  return editable(node) && before.anchor === node.anchor && before.parent === node.parent
}
function checkTree(outline: Outline, nodes: Chapter[], confirmed: boolean) {
  if (!available(outline)) throw new PublicError(CHANGED)
  levels(nodes)
  const locked = (items: Chapter[]) => items.filter((row) => !editable(row)).map((row) => row.id)
  if (JSON.stringify(locked(outline.nodes)) !== JSON.stringify(locked(nodes)))
    throw new PublicError(CHANGED)
  const used = new Set(nodes.map((item) => item.id))
  if (!confirmed && outline.nodes.some((item) => !used.has(item.id)))
    throw new PublicError('删除章节前须二次确认。')
  const valid = new Set(outline.scores.map((row) => row.anchorId))
  for (const row of nodes) {
    if (
      !validNode(
        outline.nodes.find((item) => item.id === row.id),
        row,
      )
    )
      throw new PublicError(CHANGED)
    if (
      row.scores.some((key) => !valid.has(key)) ||
      row.assets.some((item) => !outline.assets.some((key) => samePage(item, key)))
    )
      throw new PublicError('评分项或材料已变化，请重新核对来源。')
  }
}
/** 输入当前项目端口及已确认的匹配用例，返回阶段三、四操作。加载、错版及权限异常公开提示。 */
export function createWriting(port: WritingPort, matching: Matching) {
  const plan = submission(port.plan)
  const update = submission(port.update)
  const advance = submission(port.advance)
  return {
    matching,
    job: port.job,
    ...sectionActions(port),
    async load(id: number, stage: WritingStage): Promise<DraftView> {
      const snapshot = await matching.load(id)
      if (snapshot.set.status !== 'confirmed' || snapshot.set.states[stage - 2] !== 'confirmed')
        throw new PublicError(STAGE_CONFLICT)
      const project = identity(snapshot.project)
      if (stage === 3) {
        const outline = await port.outline(project)
        validate(snapshot, outline, stage)
        return { ...snapshot, outline }
      }
      const book = await port.sections(project)
      validate(snapshot, book, stage)
      return { ...snapshot, book }
    },
    async plan(outline: Outline) {
      if (!['empty', 'stale'].includes(outline.status)) throw new PublicError(CHANGED)
      return plan(identity(outline))
    },
    async update(outline: Outline, nodes: Chapter[], confirmed: boolean) {
      checkTree(outline, nodes, confirmed)
      return update({ ...identity(outline), nodes, confirmed })
    },
    async advance(value: Outline | Book) {
      if ('nodes' in value ? !canAdvance(value) : !canFinish(value))
        throw new PublicError('仍有未核对内容，请先完成本阶段核对。')
      return advance({ ...identity(value), stage: 'nodes' in value ? 3 : 4 })
    },
  }
}
