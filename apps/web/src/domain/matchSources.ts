// 为当前项目筛选可选择的资料版本，拒绝无法唯一定位的证据。
// 不负责评定资格、材料有效期、合同业务范围或决定业绩得分。
import type { Bid } from './history.ts'
import type { Asset } from './library.ts'
import type { Decision, Finding, Material, Purpose } from './matching.ts'
import { PublicError } from './viewState.ts'

function available(doc: Asset) {
  return doc.status === 'ready' && !doc.review && doc.pages > 0
}

/** 输入当前企业资料列表，返回可补录的已复核合同，缺页由规则另判，不抛异常。 */
export function contracts(rows: Asset[]) {
  return rows.filter((row) => row.category === '业绩合同' && available(row))
}

/** 输入资料、编号和期望版本，返回唯一已复核原件。找不到、重号或换版抛公开错误。 */
export function verifiedAsset(rows: Asset[], id: number, revision: number) {
  const found = rows.filter((row) => row.id === id)
  const row = found[0]
  if (!row || found.length !== 1 || !available(row) || row.revision !== revision)
    throw new PublicError('引用的资料已变化或尚未复核，请刷新后重新选择。')
  return row
}

/** 输入历史投标书快照，返回清洗完成且页码可追溯的块及原顺序，未就绪时返回空列表。 */
export function historyBlocks(rows: Bid[]) {
  return rows.flatMap((doc) =>
    !doc.clean || doc.status !== 'ready'
      ? []
      : doc.blocks.flatMap((block, index) =>
          block.page > 0 && block.page <= doc.pages ? [{ doc, block, index }] : [],
        ),
  )
}

const SUPPORT = ['供应商与产品参数', '公共方案与模板', '资质与检测报告']
/** 输入已复核资料和用途，返回是否属于允许的分类。仅选项过滤，不裁决证明是否合格。 */
export function fits(row: Asset, purpose: Purpose) {
  if (!available(row)) return false
  if (purpose === 'contract') return row.category === '业绩合同'
  if (purpose === 'certificate') return ['企业信息与证照', '资质与检测报告'].includes(row.category)
  return SUPPORT.includes(row.category)
}

/** 输入有权限的当前资料与人工指定用途，返回绑定信息。过期版本、缺字段或用途冲突拒绝。 */
export function materialInput(rows: Asset[], material: Material): Material {
  const { id, revision, purpose } = material
  const doc = verifiedAsset(rows, id, revision)
  if (!fits(doc, purpose)) throw new PublicError('材料分类与用途不一致，请核对证明类型。')
  if (material.purpose !== 'contract') return { id, revision, purpose: material.purpose }
  const { signedDate, voltageKv, scope } = material
  if (!/^\d{4}-\d{2}-\d{2}$/.test(signedDate) || !/^[1-9]\d*$/.test(voltageKv) || !scope.trim())
    throw new PublicError('请补齐合同签约日期、正整数电压等级和业务范围。')
  return { id, revision, purpose: 'contract', signedDate, voltageKv, scope: scope.trim() }
}

/** 输入最新资料及整批绑定，返回去除额外字段的材料列表；重复绑定和无效资料拒绝。 */
export function selection(rows: Asset[], materials: Material[]) {
  if (new Set(materials.map((item) => item.id)).size !== materials.length)
    throw new PublicError('同一份资料不能重复绑定，请检查已选材料。')
  return materials.map((item) => materialInput(rows, item))
}

/** 输入服务端的最新风险和裁决，仅返回人工步骤提醒。最终报价和准入由服务端复核。 */
export function stageHint(
  rows: Pick<Finding, 'id' | 'risk'>[],
  records: Pick<Decision, 'finding' | 'action' | 'reviewStage'>[],
) {
  const byItem = new Map(records.map((record) => [record.finding, record]))
  for (const row of rows) {
    if (row.risk === 'green') continue
    const action = byItem.get(row.id)
    if (!action) return '仍有待处理的红黄项，请逐项核对后再确认。'
    if (row.risk === 'red' && (action.action !== 'deferred' || action.reviewStage !== 6))
      return '红项尚未闭环。请补件重算，或明确选择暂不响应并转终审复核。'
  }
  return ''
}
