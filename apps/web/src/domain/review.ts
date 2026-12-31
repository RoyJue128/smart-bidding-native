// 终审写入前核对依据、格式选择和人工操作。审批与风险结论只由服务端给出。
// 未确认的排版、旧扫描和已失效的依据不可借人工豁免继续沿用。
import { PublicError, type Receipt, type Stage } from './viewState.ts'
export const GROUPS = {
  redlines: '废标项闭环',
  placeholders: '待补充项',
  consistency: '三大致命雷区',
  deferred: '前序遗留',
  diff: '正文零字差异',
}
export const FORMATS = ['docx', 'pdf'] as const
export type Format = (typeof FORMATS)[number]
export const MIN_REASON = 8
export type Basis = Receipt & { package: string; proofId: string }

/** 输入六阶段状态，返回是否满足终审前置确认，不替代服务端准入。 */
export function reviewOpen(states: Stage[]) {
  return (
    states.length === 6 &&
    states.slice(0, 5).every((stage) => stage === 'confirmed') &&
    states[5] !== 'locked'
  )
}
/** 输入当前确认依据和报告引用。错包、错版或缺少有效证明时抛出公开提示。 */
export function requireReport(current: Basis, report: Basis) {
  if (
    !current.package ||
    !current.proofId ||
    report.id !== current.id ||
    report.package !== current.package ||
    report.revision !== current.revision ||
    report.proofId !== current.proofId
  )
    throw new PublicError('终审依据已更新，请核对标包与排版证明后重新终检。')
}
/** 输入原理由，按 Unicode 码点返回非空白字符数，仅计数，不改写原文或抛出业务异常。 */
export function waiverLength(raw: string) {
  return Array.from(raw.replace(/[\p{White_Space}\uFEFF]/gu, '')).length
}
/** 输入理由和人工确认状态，返回去首尾空白的理由。字数不足或未确认抛公开提示。 */
export function waiverReason(raw: string, confirmed: boolean) {
  const reason = raw.trim()
  if (waiverLength(reason) < MIN_REASON)
    throw new PublicError('豁免理由至少需要 ' + MIN_REASON + ' 个非空白字符，请补充核对依据。')
  if (!confirmed) throw new PublicError('请先核对原文与废标风险，二次确认后再提交。')
  return reason
}
/** 输入用户逐项选中的格式与确认状态，返回稳定的正式导出清单。空选、越界或未确认抛公开提示。 */
export function chosenFormats(input: string[], confirmed: boolean) {
  const formats = FORMATS.filter((format) => input.includes(format))
  if (!formats.length || formats.length !== input.length)
    throw new PublicError('请至少选择一种有效的定稿格式。')
  if (!confirmed) throw new PublicError('生成定稿包前请二次确认。')
  return formats
}

export type ArchiveMode = 'submitted' | 'abandoned'
export type ArchiveInput = Receipt & { confirmed: true } & (
    { mode: 'submitted'; snapshot: number } | { mode: 'abandoned' }
  )
/** 输入项目、明确选择、已发布快照及二次确认，返回归档白名单。未选、缺确认或成品无效时拒绝。 */
export function archiveChoice(
  { id, revision }: Receipt,
  mode: ArchiveMode | '',
  snapshot: number | null,
  confirmed: boolean,
): ArchiveInput {
  if (!confirmed || !mode) throw new PublicError('请选择归档方式并二次确认。')
  if (mode === 'abandoned') return { id, revision, mode, confirmed }
  if (mode !== 'submitted' || snapshot === null || !Number.isSafeInteger(snapshot) || snapshot <= 0)
    throw new PublicError('未取得已发布的定稿，请先核对项目版本与正式成品。')
  return { id, revision, mode, snapshot, confirmed }
}
