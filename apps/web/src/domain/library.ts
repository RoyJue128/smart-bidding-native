// 企业资料的展示、上传预检和置信度标签，供列表与原件复核共用。
// 不在浏览器解析文件，不计算到期日和合同有效性，不代替服务端审核。
import type { ContractPage } from './rules.ts'
import { PublicError } from './viewState.ts'

export const CATEGORIES = {
  企业信息与证照: '企业信息与证照',
  资质与检测报告: '资质与检测报告',
  业绩合同: '业绩合同',
  供应商与产品参数: '供应商与产品参数',
  公共方案与模板: '公共方案与模板',
} as const
export type Category = keyof typeof CATEGORIES
export type Scope = 'library' | 'history'
export type Warning = 'current' | 'warnings' | 'expired' | 'expiring' | 'missing' | 'review'
export interface Resource {
  id: number
  title: string
  revision: number
  code?: string
}
export interface AssetRow extends Resource {
  category: Category
  expiry: 'valid' | 'expiring' | 'expired' | 'unknown' | null
  missing: string[]
  review: boolean
}
export const CATEGORY_CODES = {
  company: '企业信息与证照',
  qualification: '资质与检测报告',
  contract: '业绩合同',
  product: '供应商与产品参数',
  template: '公共方案与模板',
} as const
export const FIELDS = {
  code: '证书编号',
  issuer: '发证机构',
  expires: '有效期至',
  stamp: '买卖双方盖章页',
  date: '合同签订日期页',
  scope: '合同供货范围页',
  supplier: '供应商',
  model: '产品型号',
  parameters: '产品参数',
  summary: '方案摘要',
}
export type FieldName = keyof typeof FIELDS
export type Status = 'processing' | 'pending_review' | 'indexing' | 'ready' | 'blocked'
export interface Original extends Resource {
  pages: number
  job: number | null
  status: Status
}
export interface Field {
  name: FieldName
  value: string
  page: number
  warn: boolean
  label: string
}
export interface Asset extends AssetRow, Original {
  fields: Field[]
  risk: 'expired' | 'expiring' | 'missing' | 'review' | 'valid'
  missing: ContractPage[]
}
const MB = 1024 * 1024
const DOCUMENT_LIMIT = 50 * MB
const IMAGE_LIMIT = 20 * MB
const MIMES = new Map([
  ['pdf', 'application/pdf'],
  ['docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
  ['jpeg', 'image/jpeg'],
  ['jpg', 'image/jpeg'],
  ['png', 'image/png'],
])
const LOW_CONFIDENCE = 85

function allowed(file: Pick<File, 'name' | 'type'>, scope: Scope) {
  const name = /^[^/\\]+\.([a-z0-9]+)$/i.exec(file.name)
  const mime = MIMES.get(name?.[1]?.toLowerCase() ?? '')
  if (!mime || (file.type && file.type !== mime)) return
  const image = mime.startsWith('image/')
  if (scope === 'history' && image) return
  return image ? 'image' : 'document'
}

/** 输入文件元信息与目标库，返回本地拒绝说明或空串。无异常，文件内容交由服务端检查。 */
export function fileHint(file: Pick<File, 'name' | 'size' | 'type'>, scope: Scope): string {
  const kind = allowed(file, scope)
  const image = kind === 'image'
  if (!kind)
    return scope === 'history'
      ? '格式不符，请选择 PDF 或 DOCX 成品投标文件。'
      : '格式不符，请选择 PDF、DOCX、PNG 或 JPG 文件。'
  if (!Number.isSafeInteger(file.size) || file.size <= 0) return '文件为空或无法读取，请重新选择。'
  if (file.size > (image ? IMAGE_LIMIT : DOCUMENT_LIMIT))
    return image ? '图片过大，请上传不超过 20 MB 的图片。' : '文档过大，请上传不超过 50 MB 的文档。'
  return ''
}

/** 输入 0–1 的十进制置信度或空值，返回提示及百分比。非法值抛公开错误。 */
export function confidence(ratio: string | null) {
  if (ratio === null) return { warn: true, label: '未提供置信度' }
  if (!/^(0(?:\.\d+)?|1(?:\.0+)?)$/.test(ratio)) throw new PublicError('识别置信度无效，请重新加载资料。')
  if (ratio.startsWith('1')) return { warn: false, label: '100%' }
  // 直接移动小数点，避免四舍五入把临界值误显示为已达阈值。
  const digits = ratio.slice(2).padEnd(2, '0')
  const whole = Number(digits.slice(0, 2))
  const tail = digits.slice(2).replace(/0+$/, '')
  return { warn: whole < LOW_CONFIDENCE, label: whole + (tail ? '.' + tail : '') + '%' }
}

function pending(row: AssetRow) {
  return row.review || row.missing.length > 0
}
function warned(row: AssetRow) {
  return pending(row) || row.expiry === 'expiring' || row.expiry === 'expired'
}

/** 汇总组织内可见的服务端状态，侧栏按资料去重，空列表返回零值，无异常。 */
export function assetTotals(rows: AssetRow[]) {
  return {
    total: rows.length,
    expiring: rows.filter((row) => row.expiry === 'expiring').length,
    expired: rows.filter((row) => row.expiry === 'expired').length,
    pending: rows.filter(pending).length,
    warnings: rows.filter(warned).length,
  }
}

/** 输入摘要与筛选值，返回是否可见。预警筛选跨分类，关键词始终生效，无异常。 */
export function assetMatches(row: AssetRow, category: Category, filter: Warning, query: string) {
  if (
    ![row.title, row.code ?? ''].some((value) => value.toLowerCase().includes(query.trim().toLowerCase()))
  )
    return false
  switch (filter) {
    case 'current':
      return category === row.category
    case 'warnings':
      return warned(row)
    case 'missing':
      return row.missing.length > 0
    case 'review':
      return row.review
    default:
      return row.expiry === filter
  }
}

/** 输入当前可见行和上次选择，返回当前行、首个可见项或空。删除后不再引用旧对象，无异常。 */
export function selectedRow<T extends Resource>(rows: T[], id?: number) {
  return rows.find((row) => row.id === id) ?? rows[0]
}

/** 输入接口百分数字符串及低置信标签，返回一致的显示标识。矛盾或越界抛公开错误。 */
export function reading(percent: string | null, low: boolean) {
  if (percent === null) return confidence(null)
  if (!/^(?:\d{1,2}(?:\.\d+)?|100(?:\.0+)?)$/.test(percent))
    throw new PublicError('识别置信度无效，请重新加载。')
  const [whole = '', fraction = ''] = percent.split('.')
  const view = confidence(whole === '100' ? '1' : '0.' + whole.padStart(2, '0') + fraction)
  if (view.warn !== low) throw new PublicError('识别状态不一致，请重新加载。')
  return view
}

/** 输入浏览器选取的文件，按扩展名返回标准媒体类型，未识别时为空，不抛异常。 */
export function mediaType(name: string) {
  return MIMES.get(name.slice(name.lastIndexOf('.') + 1).toLowerCase()) ?? ''
}
