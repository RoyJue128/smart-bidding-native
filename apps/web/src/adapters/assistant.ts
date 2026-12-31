// 复用同源会话、禁止重定向和无缓存传输。助手没有任意技能、路径或模型调用参数。
// 逐项校验服务端回执，来源只能通过当前项目带水印的预览接口打开。
import { z } from 'zod'

import {
  type AssistantPort,
  LABEL,
  MODELS,
  OFFLINE,
  question,
  sensitive,
  type Target,
} from '../domain/assistant.ts'
import { type Table, TABLES } from '../domain/interpret.ts'
import { PublicError, RequestError } from '../domain/viewState.ts'
import { checked, transport } from './http.ts'
import { ID, RECEIPT, REQUEST, WRITE } from './jobs.ts'
import { WATERMARK } from './tenderSchemas.ts'

const MODEL = z.enum(MODELS)
const SETTINGS = '/api/settings/ai-model'
const SELECTION = z.strictObject({
  revision: z.int().nonnegative(),
  model: MODEL,
  source: z.enum(['organization', 'server']),
})
const TARGET = RECEIPT.extend({ stage: z.int().min(1).max(6) })
const SOURCE = z.strictObject({
  ref: z.string().regex(/^s[1-9]\d*$/),
  anchorId: z.string().regex(/^[\w-]{1,128}$/),
  page: ID,
  table: z.enum(Object.keys(TABLES) as Table[]),
})
const ONLINE = TARGET.extend({
  mode: z.literal('online'),
  label: z.literal(LABEL),
  answer: z.string().refine((value) => !!value.trim() && !sensitive(value)),
  sources: z
    .array(SOURCE)
    .max(3)
    .refine((rows) => new Set(rows.map((row) => row.ref)).size === rows.length),
})
const LOCAL = TARGET.extend({
  mode: z.literal('offline'),
  label: z.literal('离线模式'),
  answer: z.literal(OFFLINE),
  sources: z.array(SOURCE).length(0),
})
function bound(target: Target) {
  return z
    .discriminatedUnion('mode', [ONLINE, LOCAL])
    .refine((row) => row.id === target.id && row.revision === target.revision && row.stage === target.stage)
}
function scoped(send: typeof fetch, expired: () => void, signal: AbortSignal) {
  return transport((path, options) => {
    signal.throwIfAborted()
    const timeout = options?.signal
    return send(path, { ...options, signal: timeout ? AbortSignal.any([signal, timeout]) : signal })
  }, expired)
}
function explain(error: unknown): never {
  if (error instanceof RequestError) {
    if (error.code === 'REQUEST_CONFLICT') throw new PublicError('此请求已处理，如仍有需要请重新提问。')
    if (error.code === 'RATE_LIMITED') throw new PublicError('提问较频繁，请稍后重试。')
  }
  throw error
}
/** 输入会话失效回调和同源传输，返回问答与组织设置端口。非法请求、错版及网络异常抛公开错误。 */
export function createAssistantPort(expired: () => void, send: typeof fetch = fetch): AssistantPort {
  const read = transport(send, expired)
  return {
    async ask(target, text, id, signal) {
      const { revision, stage } = checked(TARGET, target)
      const body = { requestId: checked(REQUEST, id), revision, stage, message: question(text) }
      return scoped(send, expired, signal)(
        '/api/projects/' + target.id + '/assistant-messages',
        bound(target),
        { method: 'POST', body, timeout: 60000 },
      ).catch(explain)
    },
    async preview(target, source, signal) {
      const { id, revision } = checked(TARGET, target)
      const { anchorId, page } = checked(SOURCE, source)
      const path =
        '/api/projects/' +
        id +
        '/previews?revision=' +
        revision +
        '&anchorId=' +
        encodeURIComponent(anchorId)
      const schema = WATERMARK.refine(
        (row) => row.anchorId === anchorId && row.page === page && row.revision === revision,
      )
      return scoped(send, expired, signal)(path, schema)
    },
    selection: () => read(SETTINGS, SELECTION),
    async saveModel(write) {
      const body = checked(WRITE.extend({ model: MODEL }), write)
      return read(SETTINGS, z.strictObject({ revision: ID.refine((n) => n === body.revision + 1) }), {
        method: 'PUT',
        body,
      })
    },
  }
}
