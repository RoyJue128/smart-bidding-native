// 对话只在当前页面、会话、项目、版本与阶段内存活。网络失败不自动重放。
// 每轮前后核实身份和阶段准入，关闭时中止在途请求并丢弃迟到结果。
import { type Answer, type AssistantPort, question, type Source, type Target } from '../domain/assistant.ts'
import { PublicError, RequestError, type WorkbenchPort } from '../domain/viewState.ts'
import { createEngine } from './engine.ts'
import { message } from './session.ts'
export { LABEL, LIMIT, OFFLINE, SECRET_WARNING, sensitive, type Source } from '../domain/assistant.ts'

export type Turn = { question: string; answer: Answer }
export type Transcript = {
  turns: Turn[]
  pending?: string
  failed?: string
  error?: string
  expired?: boolean
}
export type Scope = { member: string; target: Target }
const CHANGED = '会话、项目版本或阶段已变化，请刷新后重新提问。'
const DENIED = ['FORBIDDEN', 'UNAUTHENTICATED', 'STAGE_CONFLICT', 'STALE_VERSION']
class Changed extends PublicError {}

async function verify(api: WorkbenchPort, { member, target }: Scope, signal: AbortSignal) {
  signal.throwIfAborted()
  const current = await api.current()
  if (current.id !== member) throw new Changed(CHANGED)
  signal.throwIfAborted()
  const project = await api.project(target.id, target.stage)
  signal.throwIfAborted()
  if (
    project.id !== target.id ||
    project.revision !== target.revision ||
    project.states[target.stage - 1] === 'locked' ||
    project.states.slice(0, target.stage - 1).some((value) => value !== 'confirmed')
  )
    throw new Changed(CHANGED)
}
function lost(error: unknown) {
  return error instanceof Changed || (error instanceof RequestError && DENIED.includes(error.code))
}

function connection(
  port: AssistantPort,
  api: WorkbenchPort,
  scope: Scope,
  publish: (state: Transcript) => void,
) {
  const control = new AbortController()
  const { signal } = control
  let turns: Turn[] = []
  let busy = false
  function close() {
    control.abort()
    turns = []
  }
  function invalidate(reason: unknown) {
    if (signal.aborted || !lost(reason)) return
    close()
    publish({ turns, expired: true, error: message(reason) })
  }
  async function send(text: string) {
    if (signal.aborted || busy) return
    const content = question(text)
    busy = true
    publish({ turns, pending: content })
    try {
      await verify(api, scope, signal)
      const answer = await port.ask(scope.target, content, crypto.randomUUID(), signal)
      await verify(api, scope, signal)
      if (signal.aborted) return
      turns = [...turns, { question: content, answer }]
      publish({ turns })
    } catch (reason) {
      invalidate(reason)
      if (!signal.aborted) publish({ turns, failed: content, error: message(reason) })
    } finally {
      busy = false
    }
  }
  const preview = sourceReader({ port, api, scope, signal }, () => turns, invalidate)
  return { send, close, preview }
}
type Context = { port: AssistantPort; api: WorkbenchPort; scope: Scope; signal: AbortSignal }
function sourceReader(ctx: Context, history: () => Turn[], invalidate: (e: unknown) => void) {
  return async (source: Source, local: AbortSignal) => {
    const signal = AbortSignal.any([local, ctx.signal])
    if (!history().some((turn) => turn.answer.sources.includes(source)))
      throw new PublicError('来源已失效，请重新提问。')
    try {
      await verify(ctx.api, ctx.scope, signal)
      const page = await ctx.port.preview(ctx.scope.target, source, signal)
      await verify(ctx.api, ctx.scope, signal)
      return page
    } catch (error) {
      invalidate(error)
      throw error
    }
  }
}
/** 输入问答与工作台端口，返回会话内连接工厂和设置用例。调用方销毁时须关闭连接，非法问题及来源拒绝。 */
export function createAssistant(port: AssistantPort, api: WorkbenchPort) {
  return {
    engine: createEngine(port, api),
    open: (scope: Scope, publish: (state: Transcript) => void) => connection(port, api, scope, publish),
  }
}
export type AssistantApi = ReturnType<typeof createAssistant>
export type Thread = ReturnType<AssistantApi['open']>
