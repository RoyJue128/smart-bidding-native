// 校验开放的提醒参数。只控制表单输入，不根据提醒比例判断废标。
// 禁止接收计算公式，保存、审计和重算由服务端执行。
import { PublicError } from './viewState.ts'
const LAST_DAY = 730
/** 输入天数字符串，返回闭区间内的整数，格式或范围不符时抛公开错误。 */
export function warningDays(value: string) {
  if (!/^[1-9]\d*$/.test(value) || Number(value) > LAST_DAY)
    throw new PublicError('规则未保存，证书临期预警天数须为 1–730 的整数。请修改后重试。')
  return Number(value)
}

export const PAGES = { stamp: '买卖双方盖章页', date: '合同签订日期页', scope: '合同供货范围页' }
export const SYMBOLS = ['*', '★', '▲'] as const
export type ContractPage = keyof typeof PAGES
export interface RuleInput {
  revision: number
  certWarnDays: number
  starSymbols: string[]
  limitWarnPct: string
  requiredContractPages: string[]
}
const PERCENT = /^(?:[5-9]\d(?:\.\d{1,2})?|100(?:\.0{1,2})?)$/
function selection(values: string[], allowed: readonly string[]) {
  return (
    values.length > 0 &&
    new Set(values).size === values.length &&
    values.every((value) => allowed.includes(value))
  )
}

/** 输入四类参数和版本，返回白名单字段。非法提醒比例、重复或越界选项抛公开错误。 */
export function parseRules(input: RuleInput): RuleInput {
  const { revision, starSymbols, limitWarnPct, requiredContractPages } = input
  const certWarnDays = warningDays(String(input.certWarnDays))
  if (!PERCENT.test(limitWarnPct))
    throw new PublicError('限价临近提醒须在 50% 至 100% 之间，最多两位小数。请修改后重试。')
  if (!selection(starSymbols, SYMBOLS) || !selection(requiredContractPages, Object.keys(PAGES)))
    throw new PublicError('请分别选择至少一个星号和一项合同关键页，不能重复。')
  return { revision, certWarnDays, starSymbols, limitWarnPct, requiredContractPages }
}
