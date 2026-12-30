// 校验目录先序、局部编辑、缺项与未提交正文的归属。
// 只预览映射缺口，不代替后端确认、生成正文或决定投标承诺。
import { PublicError, type Receipt } from './viewState.ts'
import type { Chapter, Section } from './writing.ts'

const MAX_LEVEL = 3
const INVALID = '目录层级或顺序已变化，请重新加载大纲。'
const LOCKED = '法定章、必答章和固定表不可改动，请另选文字子章。'
const CUSTOM_ID = /^u-[0-9a-f]{32}$/

/** 输入先序目录，输出逐项层级。重复、断链、越级或非连续子树抛公开错误。 */
export function levels(nodes: Chapter[]) {
  const seen = new Set<string>()
  const path: string[] = []
  return nodes.map(({ id, parent }) => {
    const depth = parent ? path.indexOf(parent) + 1 : 0
    if (!id || seen.has(id) || (parent && !depth) || depth >= MAX_LEVEL) throw new PublicError(INVALID)
    path.length = depth
    path.push(id)
    seen.add(id)
    return path.length
  })
}
/** 输入当前节点，返回能否修改该子章。无异常。 */
export function editable(node: Chapter) {
  return !!node.parent && !node.mandatory && node.mode === 'text'
}
function branch(nodes: Chapter[], node: Chapter) {
  const start = nodes.indexOf(node)
  const depths = levels(nodes)
  const depth = depths[start]
  if (!depth) throw new PublicError(INVALID)
  const next = depths.findIndex((level, index) => index > start && level <= depth)
  const end = next < 0 ? nodes.length : next
  const items = nodes.slice(start, end)
  return { start, end, depth, items }
}
function requireFree(rows: Chapter[]) {
  if (!rows.every(editable)) throw new PublicError(LOCKED)
}
/** 输入父节点及新标识，返回插入末子章后的先序目录。无效标识、第四级或已占用时拒绝。 */
export function addChild(nodes: Chapter[], parent: Chapter, id: string) {
  const { depth, end } = branch(nodes, parent)
  if (depth >= MAX_LEVEL || !CUSTOM_ID.test(id) || nodes.some((row) => row.id === id))
    throw new PublicError(INVALID)
  const row: Chapter = {
    id,
    parent: parent.id,
    title: '',
    mandatory: false,
    mode: 'text',
    scores: [],
    assets: [],
    anchor: '',
  }
  return nodes.toSpliced(end, 0, row)
}
/** 输入要删除的子章，返回移除整棵子树后的目录。包含锁定项或断链时拒绝。 */
export function removeBranch(nodes: Chapter[], row: Chapter) {
  const { start, items } = branch(nodes, row)
  requireFree(items)
  return nodes.toSpliced(start, items.length)
}
/** 输入文字子章和方向，返回相邻同级子树交换后的目录。越界或跨固定章时拒绝。 */
export function move(nodes: Chapter[], row: Chapter, delta: 1 | -1) {
  const siblings = nodes.filter((item) => item.parent === row.parent)
  const other = siblings[siblings.indexOf(row) + delta]
  if (!other) throw new PublicError('已到可移动范围的边界，请换一个方向。')
  const first = branch(nodes, delta === 1 ? row : other)
  const last = branch(nodes, delta === 1 ? other : row)
  requireFree([...first.items, ...last.items])
  return nodes.toSpliced(first.start, last.end - first.start, ...last.items, ...first.items)
}
/** 输入工作副本与本包有效锚点，返回缺口清单。无来源永不显示为全覆盖，不抛异常。 */
export function gaps(nodes: Chapter[], scores: string[]) {
  const mapped = new Set(nodes.flatMap((row) => row.scores))
  const required = new Set(scores)
  const missing = [...required].filter((key) => !mapped.has(key))
  const empty = nodes.filter((row) => !row.title.trim()).map((row) => row.id)
  const complete =
    required.size > 0 && !missing.length && !empty.length && [...mapped].every((key) => required.has(key))
  return { missing, empty, complete, covered: required.size - missing.length, total: required.size }
}

type Reference = Receipt & { package: string }
type Basis = Pick<Section, 'id' | 'version' | 'human'>
export type Pending = ReturnType<typeof pendingText>
/** 输入当前项目、章节和手改文本，返回内存副本，不含候选草稿。无异常。 */
export function pendingText(ref: Reference, row: Basis, text: string) {
  return {
    project: ref.id,
    revision: ref.revision,
    package: ref.package,
    section: row.id,
    version: row.version,
    base: row.human,
    text,
  }
}
/** 输入手改副本与当前正文，返回是否可沿用原基线。仅候选文本更新时不触发冲突。 */
export function sameBase(edit: Pending, ref: Reference, row: Basis) {
  return (
    edit.project === ref.id &&
    edit.package === ref.package &&
    edit.revision === ref.revision &&
    edit.section === row.id &&
    edit.version === row.version &&
    edit.base === row.human
  )
}
/** 输入纯文本，返回逐处占位及字符偏移。同名标记单独保留，无异常。 */
export function placeholders(text: string) {
  return Array.from(text.matchAll(/【待补充[^【】\n]*】/gu), (match) => ({
    start: match.index,
    label: match[0],
  }))
}
export type Mark = ReturnType<typeof placeholders>[number]
/** 输入选中的占位和人工值，返回原位替换后的文本。位置失效或空值抛公开提示。 */
export function fill(text: string, mark: Mark, value: string) {
  if (!value.trim()) throw new PublicError('内容为空，请核对依据后填写。')
  if (!placeholders(text).some((row) => row.start === mark.start && row.label === mark.label))
    throw new PublicError('待补充位置已变化，请重新选择。')
  return text.slice(0, mark.start) + value + text.slice(mark.start + mark.label.length)
}
/** 输入候选原文，按服务端行号切分。保留空行位置，不产生新承诺，不抛异常。 */
export function paragraphs(text: string) {
  return text ? text.split(/\r?\n/) : []
}
