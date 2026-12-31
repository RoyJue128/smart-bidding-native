// 招标解读的包边界和人工确认条件。只为显示及写入前的检查提供依据。
// 不从原文推断废标结论，不在浏览器推进阶段或决定补遗是否生效。
import { fileHint } from './library.ts'
import { PublicError } from './viewState.ts'

export const SECTIONS = [
  '项目基本信息',
  '废标条款',
  '资格要求',
  '评标办法',
  '技术参数',
  '供货清单',
  '商务与合同条款',
  '报价与最高限价',
  '保证金与有效期',
  '统一接口与信创',
  '验收与售后 SLA',
  '投标文件格式',
] as const
export interface Candidate {
  id: string
  package: string
  star: boolean
  uncertain: boolean
  confirmed: boolean
  critical: boolean
  risk: 'red' | 'amber' | 'green'
  confidence: string | null
  // 旧回执缺省按未隔离处理，不能用空置信度推断。
  readonly isolated?: boolean
  readonly fallback?: boolean
}
const AUTO_MINIMUM = 85

/** 输入包清单、当前选择和条款，验证选包及条款范围。无返回值，歧义、跨包或重号抛公开错误。 */
export function confirmedScope(options: string[], selected: string, rows: Candidate[]) {
  if (!selected || !options.includes(selected) || new Set(options).size !== options.length)
    throw new PublicError('标包已变化，请刷新后选择一个标包。')
  if (
    new Set(rows.map((row) => row.id)).size !== rows.length ||
    rows.some((row) => row.package !== '' && row.package !== selected)
  )
    throw new PublicError('条款与当前标包不一致，请刷新后重新核对。')
}

/** 输入百分数字符串，按整数部分判定 85% 界线。缺失读数按低置信处理，非法值抛公开错误。 */
export function lowConfidence(value: string | null) {
  if (value === null) return true
  if (!/^(?:\d{1,2}(?:\.\d+)?|100(?:\.0+)?)$/.test(value))
    throw new PublicError('条款置信度有误，请重新读取。')
  return Number(value.split('.')[0]) < AUTO_MINIMUM
}

/** 输入服务端条款，返回是否按兜底行展示；隔离限制优先，旧回执默认否。无异常。 */
export function fallbackClause(row: Candidate) {
  return row.fallback === true && !row.isolated
}

/** 输入已校验条款，返回可批量项与须逐项复核的未确认项。非法置信度抛公开错误。 */
export function batchPlan(rows: Candidate[]) {
  const eligible: string[] = []
  const manual: string[] = []
  for (const row of rows) {
    if (row.confirmed) continue
    const low = lowConfidence(row.confidence)
    const list =
      row.fallback || row.isolated || row.critical || row.star || row.uncertain || row.risk === 'red' || low
        ? manual
        : eligible
    list.push(row.id)
  }
  return { eligible, manual }
}

/** 输入文件名、大小和类型，返回预检提示或空串，无异常。内部结构交由后端复验。 */
export function checkTender(file: Pick<File, 'name' | 'size' | 'type'>) {
  return fileHint(file, 'history') ? '文件不符合要求，请选择不超过 50 MB 的 PDF 或 DOCX。' : ''
}

export const TABLES = {
  metadata: '项目元数据卡',
  redlines: '废标红线清单',
  scoring: '评标分值矩阵',
  qualification: '资格业绩门槛',
  supply: '供货与技术表',
  templates: '第六章官方范本',
} as const
export type Table = keyof typeof TABLES
export const LIMIT = /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/

/** 输入万元字符串，返回无损的可选限价。非正数、越精度或科学记数法抛公开错误。 */
export function bidLimit(raw: string) {
  const value = raw.trim()
  if (!value) return undefined
  if (!LIMIT.test(value) || !/[1-9]/.test(value))
    throw new PublicError('最高投标限价须为正数，单位为万元，最多 12 位整数和 2 位小数。请核对后重试。')
  return value
}
