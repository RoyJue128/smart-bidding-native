// 组织同一项目版本下的拆解、复核和补遗动作，所有回执均需重读快照。
// 权限与阶段推进由服务端执行，浏览器不修改确认历史或自行合并差异。
import { batchPlan, bidLimit, checkTender, confirmedScope } from '../domain/interpret.ts'
import type { Clause, Delta, MainFile, Resolution, Tender, TenderPort } from '../domain/tenders.ts'
import { type Project, type ProjectsPort, PublicError } from '../domain/viewState.ts'
import { submission } from './projects.ts'
import { fileSubmission } from './tenderFiles.ts'

export type { WatermarkedPage } from '../domain/anchor.ts'
export {
  batchPlan,
  checkTender,
  fallbackClause,
  lowConfidence,
  SECTIONS,
  type Table,
  TABLES,
} from '../domain/interpret.ts'
export type { Clause, Delta, Resolution, Tender } from '../domain/tenders.ts'
export type Interpretation = ReturnType<typeof createInterpret>
export type Snapshot = Awaited<ReturnType<Interpretation['load']>>

function identity({ id, revision }: Tender) {
  return { id, revision }
}
function requireReady(doc: Tender) {
  if (doc.status !== 'ready') throw new PublicError('拆解或差异复核尚未完成，请先核对任务与补遗。')
}

/** 输入当前快照，返回六表的可见条款。空表返回空数组，不抛异常。 */
export function clauses(doc: Tender) {
  return Object.values(doc.tables).flat()
}

/** 输入当前快照和条款，返回可读的章条页。定位不确定时不猜页，不抛异常。 */
export function citation(clause: Clause) {
  return [clause.chapter, clause.number, clause.page ? '第 ' + clause.page + ' 页' : '页码待核对']
    .filter(Boolean)
    .join(' · ')
}

function checkSource(doc: Tender, clause: Clause) {
  const present =
    clauses(doc).includes(clause) ||
    doc.changes.some((row) => row.before === clause || row.after === clause)
  if (!present || !clause.page || !clause.bbox)
    throw new PublicError('此处尚无可靠定位，请刷新并核对原文来源。')
}

function correction(row: Clause, mode: 'single' | 'revoke', edit?: string) {
  if (edit === undefined) return {}
  if (row.isolated) throw new PublicError('仅本机处理的条款不能校正，请对照原文单条复核。')
  if (!edit.trim() || mode !== 'single') throw new PublicError('校正内容不能为空，请重新填写。')
  return { edits: { [row.id]: edit.trim() } }
}

function reviews(port: TenderPort) {
  const confirm = submission(port.confirm)
  const advance = submission(port.advance)
  const resolve = submission(port.resolve)
  return {
    async view(doc: Tender, clause: Clause) {
      checkSource(doc, clause)
      return port.preview(identity(doc), clause)
    },
    async review(doc: Tender, row: Clause, mode: 'single' | 'revoke', edit?: string) {
      requireReady(doc)
      if (!clauses(doc).includes(row)) throw new PublicError('条款版本已变化，请刷新后核对。')
      if (mode === 'single') checkSource(doc, row)
      const edits = correction(row, mode, edit)
      return confirm({ ...identity(doc), mode, items: [row.id], ...edits })
    },
    async batch(doc: Tender) {
      requireReady(doc)
      const { eligible, manual } = batchPlan(clauses(doc))
      if (!eligible.length) throw new PublicError('没有可批量确认的条款，请逐条核对剩余项。')
      const result = await confirm({ ...identity(doc), mode: 'batch', items: eligible })
      return { ...result, skipped: result.skipped + manual.length }
    },
    async resolve(doc: Tender, delta: Delta, action: Resolution, target: string) {
      if (
        doc.status !== 'review_delta' ||
        !doc.changes.includes(delta) ||
        delta.action !== 'uncertain' ||
        !delta.after
      )
        throw new PublicError('补遗差异已变化，请刷新后重新确认。')
      if (action !== 'add' && !clauses(doc).some((item) => item.id === target))
        throw new PublicError('请选择当前标包中对应的原条款。')
      return resolve({
        ...identity(doc),
        anchorId: delta.after.id,
        action,
        ...(action === 'add' ? {} : { target }),
      })
    },
    async advance(doc: Tender) {
      requireReady(doc)
      if (batchPlan(clauses(doc)).manual.length)
        throw new PublicError('仍有必须逐项确认的条款，请核对原文。')
      return advance(identity(doc))
    },
  }
}

interface Metadata {
  tenderCode: string
  limit: string
}
function mainFile(file: File, input: Metadata): MainFile {
  const hint = checkTender(file)
  if (hint) throw new PublicError(hint)
  const maxBidLimitWan = bidLimit(input.limit)
  const tenderCode = input.tenderCode.trim()
  return { file, ...(tenderCode ? { tenderCode } : {}), ...(maxBidLimitWan ? { maxBidLimitWan } : {}) }
}

function documents(port: TenderPort) {
  const create = fileSubmission(port.create)
  const attach = fileSubmission(port.attach)
  const add = fileSubmission(port.addendum)
  const select = submission(port.select)
  return {
    async create(file: File, info: Metadata & { title: string; deadline: string }) {
      const title = info.title.trim()
      return create({
        ...mainFile(file, info),
        ...(title ? { title } : {}),
        ...(info.deadline ? { deadline: info.deadline } : {}),
      })
    },
    async attach(doc: Tender, file: File, info: Metadata) {
      if (doc.status !== 'empty') throw new PublicError('项目已有招标文件，请刷新后核对。')
      return attach({ ...identity(doc), ...mainFile(file, info) })
    },
    async select(doc: Tender, choice: string) {
      if (doc.status !== 'choose_package') throw new PublicError('请先完成招标文件解析。')
      confirmedScope(
        doc.packages.map((option) => option.ref),
        choice,
        [],
      )
      return select({ ...identity(doc), package: choice })
    },
    async add(doc: Tender, file: File) {
      requireReady(doc)
      const hint = checkTender(file)
      if (hint) throw new PublicError(hint)
      return add({ ...identity(doc), file })
    },
  }
}

/** 输入受保护的端口和项目读取器，返回绑定当前项目与版本的用例。错配、冲突与拒绝抛公开错误。 */
export function createInterpret(port: TenderPort, project: ProjectsPort['project']) {
  return {
    ...documents(port),
    ...reviews(port),
    async load(id: number) {
      const first = await project(id)
      const doc = await port.read(first)
      const matches = (row: Project) =>
        row.id === doc.id &&
        row.revision === doc.revision &&
        doc.states.every((value, index) => value === row.states[index])
      // 任务可以在两次读取间同版发布。只复核一次项目，禁止混用下一版本或无限重试。
      const current = matches(first) ? first : await project(id)
      if (!matches(current)) throw new PublicError('项目阶段已更新，请重新加载后核对。')
      return { project: current, doc }
    },
    job: port.job,
  }
}
