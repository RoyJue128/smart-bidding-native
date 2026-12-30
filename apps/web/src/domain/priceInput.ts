// 阶段二输入只校验格式和人工理由，金额始终保留原始十进制字符串。
// 不在前端合计、四舍五入、评估材料有效性或改变服务端结论。
import { PublicError } from './viewState.ts'

const FORMAT = {
  quantity: /^(?:0|[1-9]\d{0,9})(?:\.\d{1,2})?$/,
  unit: /^(?:0|[1-9]\d{0,9})(?:\.\d{1,4})?$/,
}
const SHEET_BYTES = 20 * 1024 * 1024
const TYPES = new Map([
  ['csv', 'text/csv'],
  ['xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
  ['xls', 'application/vnd.ms-excel'],
])
const REASON_LENGTH = 8
export const OPTIONS = { asset: '补素材', history: '查历史', defer: '暂不响应', note: '人工说明' } as const
export type Choice = keyof typeof OPTIONS
export const RISK = { red: '✕ 废标风险', amber: '! 待人工核对', green: '✓ 已满足' } as const
export type Risk = keyof typeof RISK

/** 输入待提交的数量或万元单价，返回原始定点字符串。超过字段精度或格式不符抛公开错误。 */
export function fixed(kind: keyof typeof FORMAT, value: string) {
  if (!FORMAT[kind].test(value) || (kind === 'quantity' && !/[1-9]/.test(value)))
    throw new PublicError(
      kind === 'quantity'
        ? '数量须为正数，最多 10 位整数、2 位小数。'
        : '单价格式有误，请按万元填写，最多 10 位整数、4 位小数。',
    )
  return value
}

/** 输入本地文件元信息，返回对应表格媒体类型。扩展名、类型或大小不符时抛公开错误。 */
export function sheetMime(file: Pick<File, 'name' | 'size' | 'type'>) {
  const suffix = /^[^/\\]+\.([a-z]+)$/i.exec(file.name)?.[1]
  const type = TYPES.get(suffix?.toLowerCase() ?? '')
  if (!type || (file.type && file.type !== type))
    throw new PublicError('报价文件格式不符，请选择 CSV、XLSX 或 XLS 文件。')
  if (!Number.isSafeInteger(file.size) || file.size <= 0 || file.size > SHEET_BYTES)
    throw new PublicError('请上传非空且不超过 20 MB 的报价文件。')
  return type
}

/** 输入人工处理方式和理由，返回去除首尾空白的说明。缺少必填说明或理由过短时抛公开错误。 */
export function reasonText(action: Choice, input: string) {
  const text = input.trim()
  if (action === 'defer' && Array.from(text.replace(/\s/g, '')).length < REASON_LENGTH)
    throw new PublicError('暂不响应须填写至少 8 个字的理由，请补充后重试。')
  if (action === 'note' && !text) throw new PublicError('请填写人工说明后再提交。')
  return text
}

/** 输入服务端风险与处理记录，返回同时保留原色含义及未闭环提示的标签，不抛异常。 */
export function riskLabel(risk: Risk, action: Choice | null) {
  return RISK[risk] + (action && risk !== 'green' ? ' · 未闭环' : '')
}

export const ROLES = { item: '普通分项', whole: '整机', part: '配件' } as const
export interface PriceRow {
  itemName: string
  qty: string
  unitPriceWan: string
  role: keyof typeof ROLES
}

/** 输入网页分项，返回仅含四列的同序列表。格式错误附行号，整批停止，不替服务端算价。 */
export function priceRows(input: PriceRow[]) {
  return input.map((row, index) => {
    try {
      const itemName = row.itemName.trim()
      if (!itemName || !Object.hasOwn(ROLES, row.role)) throw new PublicError('请填写分项名称并选择类型。')
      return {
        itemName,
        qty: fixed('quantity', row.qty.trim()),
        unitPriceWan: fixed('unit', row.unitPriceWan.trim()),
        role: row.role,
      }
    } catch (error) {
      if (!(error instanceof PublicError)) throw error
      throw new PublicError('第 ' + (index + 1) + ' 行，' + error.message)
    }
  })
}

export const PARAMS = {
  powerW: '最大输入功率（W）',
  windMs: '最大抗风速度（m/s）',
  shell: '外壳材质',
} as const
export type Parameter = { key: keyof typeof PARAMS; value: string }
export interface Offer {
  rows: PriceRow[]
  parameters: Parameter[]
  omittedWan: string
  roundingAccepted: boolean
}
export interface TrialInput {
  benchmarkWan?: string
  validBidsWan?: string[]
}

function positive(value: string) {
  return /^(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value) && /[1-9]/.test(value)
}
function parameter({ key, value }: Parameter) {
  const text = value.trim()
  if (!Object.hasOwn(PARAMS, key) || !text || (key !== 'shell' && !positive(text)))
    throw new PublicError('技术参数无效，请填写正数功率、抗风速度或实际材质。')
  return { key, value: text }
}

/** 输入手工录入的全量草稿，返回校验后的报价字段。重复整机、错误精度或无效参数抛公开错误。 */
export function draftOffer(input: Offer): Offer {
  const rows = priceRows(input.rows)
  if (!rows.length) throw new PublicError('请先添加报价分项。')
  if (rows.filter((row) => row.role === 'whole').length > 1)
    throw new PublicError('只能选择一行整机，请核对分项类型。')
  const omittedWan = input.omittedWan.trim()
  if (!/^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(omittedWan))
    throw new PublicError('缺漏金额须为非负万元数，最多 12 位整数、2 位小数。')
  const parameters = input.parameters.map(parameter)
  if (new Set(parameters.map((item) => item.key)).size !== parameters.length)
    throw new PublicError('技术参数重复，请核对后重试。')
  return { rows, parameters, omittedWan, roundingAccepted: false }
}

/** 输入试算类型和十进制文本，返回互斥的基准价或报价序列。非正数与非法格式抛公开错误。 */
export function trialInput(mode: 'benchmark' | 'bids', input: string): TrialInput {
  const values =
    mode === 'benchmark'
      ? [input.trim()]
      : input
          .trim()
          .split(/[,，\n]/)
          .map((item) => item.trim())
  if (!values.every(positive)) throw new PublicError('请以万元填写正数，多项报价用逗号或换行分隔。')
  return mode === 'benchmark' ? { benchmarkWan: input.trim() } : { validBidsWan: values }
}
