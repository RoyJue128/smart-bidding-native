// 模型白名单、消息范围与授权来源契约。前端只接收问答文本和只读引用。
// 调用方只传当前问题，不允许把账号、模型参数、密钥或历史消息作为请求字段。
import type { WatermarkedPage } from './anchor.ts'
import type { Table } from './interpret.ts'
import { PublicError, type Receipt, type Write } from './viewState.ts'

export const MODELS = ['deepseek-flash', 'deepseek-v4-pro'] as const
export type Model = (typeof MODELS)[number]
export type Selection = { revision: number; model: Model; source: 'organization' | 'server' }
export const LABEL = 'AI 建议，请以原文和规则校验为准'
export const OFFLINE = '当前为离线模式，请先查看项目原文和规则提示。'
export type Target = Receipt & { stage: number }
export type Source = { ref: string; anchorId: string; page: number; table: Table }
export type Answer = Target & {
  mode: 'online' | 'offline'
  label: string
  answer: string
  sources: Source[]
}
export interface AssistantPort {
  ask: (target: Target, text: string, requestId: string, signal: AbortSignal) => Promise<Answer>
  preview: (target: Target, source: Source, signal: AbortSignal) => Promise<WatermarkedPage>
  selection: () => Promise<Selection>
  saveModel: (write: Write & { model: Model }) => Promise<{ revision: number }>
}
export const LIMIT = 1000
export const SECRET_WARNING = '请勿输入密钥或授权凭据。'
const SECRET = /(?:\bsk-[a-z0-9_-]{8,}|(?:deepseek[_-]?)?api[_-]?key\s*[:=]|bearer\s+\S+)/i

/** 输入待显示或发送的文字，返回是否含典型凭据格式，无异常。 */
export function sensitive(text: string) {
  return SECRET.test(text)
}
/** 输入本次手动问题，返回去首尾空白的正文。空白、超长或疑似凭据时拒绝。 */
export function question(text: string) {
  const trimmed = text.trim()
  if (sensitive(trimmed)) throw new PublicError(SECRET_WARNING)
  if (!trimmed || Array.from(trimmed).length > LIMIT) throw new PublicError('请输入 1 至 1000 字的问题。')
  return trimmed
}
