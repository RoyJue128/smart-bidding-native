// 把当前标包、已确认解读、匹配结果、规则版本和证据关联到同一项目。
// 不自动发起模型请求，不计算分值或修改服务端风险，不接受其他项目或旧快照的处理动作。
import type {
  DecisionForm,
  DecisionInput,
  Evidence,
  Finding,
  MatchPort,
  MatchSet,
  Material,
} from '../domain/matching.ts'
import {
  historyBlocks,
  materialInput,
  selection,
  stageHint,
  verifiedAsset,
} from '../domain/matchSources.ts'
import { reasonText } from '../domain/priceInput.ts'
import { PublicError, STAGE_CONFLICT } from '../domain/viewState.ts'
import { createImports, version } from './imports.ts'
import { clauses, type Interpretation, type Snapshot } from './interpret.ts'
import type { Catalog } from './library.ts'
import { submission } from './projects.ts'

export {
  type Decision,
  type DecisionInput,
  type Evidence,
  type Finding,
  type Group,
  GROUPS,
  type MatchSet,
  type Material,
  type Purpose,
  PURPOSES,
} from '../domain/matching.ts'
export { fits, historyBlocks } from '../domain/matchSources.ts'
export { type Choice, OPTIONS, riskLabel } from '../domain/priceInput.ts'
export type Matching = ReturnType<typeof createMatching>
export type Results = Snapshot & { set: MatchSet }

function current(doc: MatchSet) {
  if (doc.status !== 'ready' && doc.status !== 'confirmed')
    throw new PublicError('匹配结果尚不可用，请重新匹配后复核。')
}

/** 输入完整快照及条目，返回当前标包唯一的招标原文引用。无锚点或有歧义返回空。 */
export function sourceOf(data: Results, item: Finding) {
  if (!item.anchorId || !data.set.findings.includes(item)) return
  const found = clauses(data.doc).filter((clause) => clause.anchorId === item.anchorId)
  return found.length === 1 ? found[0] : undefined
}

/** 输入匹配快照，返回尚待人工完成的步骤。空串仅表示可请求后端复核，不宣告通过。 */
export function guidance(doc: MatchSet) {
  if (doc.status === 'confirmed') return '本阶段已确认，可从侧栏进入大纲生成。'
  if (doc.status !== 'ready') return '请先完成当前版本的材料匹配。'
  if (!doc.offer.rows.length) return '请先填写并确认分项报价。'
  return stageHint(doc.findings, doc.decisions)
}

function ensure(snapshot: Snapshot, set: MatchSet, rules: number) {
  const { doc, project } = snapshot
  if (doc.states[0] !== 'confirmed' || doc.status !== 'ready') throw new PublicError(STAGE_CONFLICT)
  if (
    set.id !== project.id ||
    set.revision !== project.revision ||
    doc.package !== set.package ||
    set.ruleVersion !== rules ||
    doc.states.some((state, index) => set.states[index] !== state)
  )
    throw new PublicError('匹配依据已变化，请刷新项目和规则后重试。')
}

async function evidence(catalog: Catalog, ref: Evidence) {
  const { id, revision, page } = ref
  const doc = ref.kind === 'asset' ? await catalog.asset(ref) : await catalog.bid(ref)
  if (doc.id !== id || doc.revision !== revision || doc.status !== 'ready' || !page || page > doc.pages)
    throw new PublicError('证据版本或页码已变化，请重新匹配。')
  if ('clean' in doc) {
    if (!historyBlocks([doc]).some((row) => row.block.page === page))
      throw new PublicError('历史片段已失效，请重新选择。')
  } else verifiedAsset([doc], id, revision)
  return { doc, page, kind: ref.kind === 'asset' ? ('library' as const) : ('history' as const) }
}

async function decision(
  catalog: Catalog,
  doc: MatchSet,
  item: Finding,
  input: DecisionInput,
): Promise<DecisionForm> {
  current(doc)
  if (!doc.findings.includes(item) || item.risk === 'green')
    throw new PublicError('只可处理本次匹配中的红黄项，请刷新后核对。')
  const base = { ...version(doc), finding: item.id }
  const { action } = input
  if (action === 'added_asset') {
    const assets = await catalog.assets()
    return { ...base, action, material: materialInput(assets.items, input.material) }
  }
  if (action === 'referenced_history') {
    if (input.source.kind !== 'history') throw new PublicError('请选择已清洗的历史投标书片段。')
    await evidence(catalog, input.source)
    return { ...base, action, source: input.source }
  }
  return { ...base, action, reason: reasonText(action === 'deferred' ? 'defer' : 'note', input.reason) }
}

/** 输入同源端口、阶段一和资料用例，返回处理当前匹配的操作。错版、无权限或参数不全抛公开错误。 */
export function createMatching(port: MatchPort, tender: Interpretation, catalog: Catalog) {
  const calculate = submission(port.calculate)
  const decide = submission(port.decide)
  const advance = submission(port.advance)
  return {
    imports: createImports(port),
    job: port.job,
    catalog,
    tender,
    async load(id: number): Promise<Results> {
      const snapshot = await tender.load(id)
      if (snapshot.doc.states[0] !== 'confirmed') throw new PublicError(STAGE_CONFLICT)
      const [set, rules] = await Promise.all([port.read(snapshot.project), catalog.rules()])
      ensure(snapshot, set, rules.revision)
      return { ...snapshot, set }
    },
    evidence: (ref: Evidence) => evidence(catalog, ref),
    async recalculate(doc: MatchSet, materials?: Material[]) {
      const base = version(doc)
      if (!materials) return calculate(base)
      const assets = await catalog.assets()
      return calculate({ ...base, materials: selection(assets.items, materials) })
    },
    async decide(doc: MatchSet, item: Finding, input: DecisionInput) {
      return decide(await decision(catalog, doc, item, input))
    },
    async advance(doc: MatchSet) {
      const hint = guidance(doc)
      if (hint) throw new PublicError(hint)
      return advance({ id: doc.id, revision: doc.revision })
    },
  }
}
