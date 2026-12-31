// 服务端 DSH 仅注册只读预览，私有驱动按单次受信回调复核权限。
// 不接收客户端身份，不加载宿主工具，不将页面或工具参数交给模型。
import { randomUUID } from 'node:crypto'
import { request } from 'node:http'

import { Context } from '@deepseek-ai/cordis'
import { brandString } from '@deepseek-ai/dsh-brand'
import type { ToolCallId } from '@deepseek-ai/dsh-llm'
import SessionData from '@deepseek-ai/dsh-session-data-persisted'
import SessionProjection from '@deepseek-ai/dsh-session-projection'
import SystemPrompt from '@deepseek-ai/dsh-system-prompt'
import * as NativeRegistry from '@deepseek-ai/dsh-tool-registry-native'
import Tools, { defineTool, type PostToolDecision } from '@deepseek-ai/dsh-tools'

import type { Anchor } from '../domain/anchor.ts'
import { PREVIEW_QUERY } from './schemas.ts'

const TOOL = 'preview'
const DENIAL = '预览已阻止，请从当前项目的条款重新打开。'
const SUCCESS = '已核验预览权限。'
const TIMEOUT_MS = 5000
const OK = 200
const FORBIDDEN = 403
const UNAVAILABLE = 503
const VALID_STATUS = new Set([OK, 401, FORBIDDEN, 409, 422, UNAVAILABLE])
type Authorize = (query: Anchor, signal: AbortSignal) => Promise<number>
interface Invocation {
  authorize?: Authorize | undefined
  status: number
  guarded: boolean
  postExecuted: boolean
  observed: boolean
}

function registerPreview(ctx: Context, pending: Map<string, Invocation>) {
  ctx.tools.register(
    defineTool({
      name: TOOL,
      description: '核验当前条款的预览权限。',
      parameters: {
        projectId: { type: 'string', required: true },
        anchorId: { type: 'string', required: true },
        revision: { type: 'integer', required: true },
      },
      output: { schema: { type: 'string' }, render: () => [{ type: 'text', text: SUCCESS }] },
      async execute(args, exec) {
        const entry = pending.get(exec.callId)
        const query = PREVIEW_QUERY.safeParse(args)
        if (!entry?.guarded || !entry.authorize || !query.success) throw new Error(DENIAL)
        const authorize = entry.authorize
        delete entry.authorize
        try {
          const status = await authorize(query.data, exec.signal)
          entry.status = VALID_STATUS.has(status) ? status : UNAVAILABLE
        } catch {
          entry.status = UNAVAILABLE
        }
        if (entry.status !== OK) throw new Error(DENIAL)
        return SUCCESS
      },
    }),
  )
}

function installGuard(ctx: Context, pending: Map<string, Invocation>) {
  ctx.tools.guard((exec) => {
    const entry = pending.get(exec.callId)
    if (!entry) return DENIAL
    entry.guarded = true
    if (!entry.authorize || exec.name !== TOOL || exec.agent || exec.parent || exec.host) return DENIAL
    if (!PREVIEW_QUERY.safeParse(exec.arguments).success) return DENIAL
    return undefined
  })
  ctx.on('tools/post-execute', async (exec, result, next): Promise<PostToolDecision> => {
    const entry = pending.get(exec.callId)
    if (entry) entry.postExecuted = true
    if (entry?.status !== OK || result.isError || result.value !== SUCCESS)
      return { kind: 'block', feedback: [{ type: 'text', text: DENIAL }] }
    const decision = await next()
    return decision.kind === 'accept'
      ? { kind: 'accept', value: SUCCESS }
      : { kind: 'block', feedback: [{ type: 'text', text: DENIAL }] }
  })
  ctx.on('tools/result', (exec, result) => {
    const entry = pending.get(exec.callId)
    if (entry) entry.observed = result.isError || result.value === SUCCESS
  })
  registerPreview(ctx, pending)
}

export const inject = ['tools']

/** 输入服务端 Cordis 上下文。默认无可信调用，拒绝执行。注册冲突抛出装配异常。 */
export function apply(ctx: Context): void {
  installGuard(ctx, new Map())
}

/**
 * 无参数。仅在隔离测试进程中装配 DSH 预览工具。
 * 返回的 Promise 成功时提供含 invoke 和 dispose 的驱动。调用方须在 finally 中执行
 * await driver.dispose()，清空待处理调用并释放上下文。
 * 插件装配或工具清单校验失败时，先释放上下文，再抛出工具初始化错误。
 * 创建或释放上下文时的异常会直接导致 Promise 拒绝。
 */
export async function createGuardDriver() {
  const ctx = new Context()
  const pending = new Map<string, Invocation>()
  await prepareDriver(ctx, pending)

  /** 输入工具、非可信参数和本次私有授权回调，返回脱敏调用证据。管线异常阻断验证。 */
  async function invoke(name: string, args: unknown, authorize?: Authorize) {
    const id = brandString<ToolCallId>(randomUUID())
    const entry: Invocation = {
      authorize,
      status: FORBIDDEN,
      guarded: false,
      postExecuted: false,
      observed: false,
    }
    pending.set(id, entry)
    try {
      const query = PREVIEW_QUERY.safeParse(args)
      const call = {
        id,
        type: 'tool-call' as const,
        name,
        arguments: JSON.stringify(query.success ? query.data : {}),
      }
      const batch = await ctx.tools.execute({ calls: [call], signal: AbortSignal.timeout(TIMEOUT_MS) })
      const { status, guarded, postExecuted, observed } = entry
      const allowed =
        guarded && postExecuted && observed && status === OK && batch.results[0]?.result.isError === false
      return { allowed, status, guarded, postExecuted, observed }
    } finally {
      pending.delete(id)
    }
  }
  return {
    invoke,
    dispose: async () => {
      pending.clear()
      await ctx.fiber.dispose()
    },
  }
}

/** 无参数，核对缺少可信来源时的真实守卫与结算事件。未阻断或无事件则抛错。 */
export async function checkGuard(): Promise<void> {
  const driver = await createGuardDriver()
  try {
    const evidence = await driver.invoke(TOOL, {
      projectId: 'project-01',
      anchorId: 'anchor-01',
      revision: 1,
    })
    if (evidence.allowed || !evidence.guarded || !evidence.observed) throw new Error('预览拒绝路径未生效。')
    console.log(JSON.stringify({ tool: TOOL, ...evidence }))
  } finally {
    await driver.dispose()
  }
}

const LOOPBACK = /^http:\/\/127\.0\.0\.1:([1-9]\d{0,4})$/
const NO_CONTENT = 204
const MAX_PORT = 65535
const PURPOSE = 'tender-clause-extract'
const SEGMENT = 'anchor-01'
const SCENARIOS = ['outbound_ok', 'no_key', 'offline', 'disconnected', 'ledger_failure'] as const
type Scenario = (typeof SCENARIOS)[number]

// 只由测试驱动设置隔离条件。没有密钥输入，也不读取真实网络状态或模型配置。
function enabledForProbe(scenario: Scenario) {
  const configured = scenario !== 'no_key'
  const onlineMode = scenario !== 'offline'
  const connected = scenario !== 'disconnected'
  return configured && onlineMode && connected
}

function postLocal(port: number, path: '/ledger' | '/outbound', payload: object): Promise<boolean> {
  return new Promise((resolve) => {
    const json = JSON.stringify(payload)
    const send = request(
      {
        hostname: '127.0.0.1',
        port,
        path,
        method: 'POST',
        agent: false,
        signal: AbortSignal.timeout(TIMEOUT_MS),
        headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(json) },
      },
      (response) => {
        response.on('error', () => resolve(false))
        response.on('end', () => resolve(response.statusCode === NO_CONTENT))
        response.resume()
      },
    )
    send.on('error', () => resolve(false))
    send.end(json)
  })
}

function receiverPort(): number {
  const port = Number(LOOPBACK.exec(process.env.M0_RECEIVER_URL ?? '')?.[1])
  if (!Number.isInteger(port) || port > MAX_PORT) throw new Error('请检查本地接收器配置。')
  return port
}

// 同轮调用共用一个熔断器，任务或驱动重建不能解开本轮的记账故障。
function createOutboundProbe() {
  const state = { ledgerStopped: false, sending: false }
  return async (scenario: Scenario) => {
    if (!SCENARIOS.includes(scenario) || state.ledgerStopped || state.sending)
      throw new Error('本地外发验证已阻断。')
    const port = receiverPort()
    const counts = { executed: 0, requests: 0 }
    if (!enabledForProbe(scenario)) return counts
    state.sending = true
    try {
      return await sendRecorded(port, counts, state)
    } catch {
      state.ledgerStopped = true
      throw new Error('本地记账异常，已停止外发。')
    } finally {
      state.sending = false
    }
  }
}

/** 输入固定情景，只向测试进程指定的回环接收器发送代号，返回实际成功和尝试数。非法配置或尾账失败抛错。 */
export const runOutboundProbe = createOutboundProbe()

async function sendRecorded(
  port: number,
  counts: { executed: number; requests: number },
  state: { ledgerStopped: boolean },
) {
  const requestId = randomUUID()
  const start = performance.now()
  const record = {
    requestId,
    purpose: PURPOSE,
    orgId: 'org-01',
    actorId: 'actor-01',
    projectId: 'project-01',
    documentId: 'doc-01',
    segmentId: SEGMENT,
    redacted: true,
  }
  const accepted = await postLocal(port, '/ledger', {
    ...record,
    phase: 'start',
    at: new Date().toISOString(),
  })
  if (!accepted) {
    state.ledgerStopped = true
    return counts
  }
  counts.requests++
  const success = await postLocal(port, '/outbound', {
    requestId,
    purpose: PURPOSE,
    category: 'clause',
    anchorId: SEGMENT,
  })
  const complete = await postLocal(port, '/ledger', {
    ...record,
    phase: 'end',
    at: new Date().toISOString(),
    status: success ? 'success' : 'failed',
    latencyMs: Math.round(performance.now() - start),
  })
  if (!complete) throw new Error('结束记录失败，已停止外发。')
  if (success) counts.executed++
  return counts
}

async function prepareDriver(ctx: Context, pending: Map<string, Invocation>) {
  try {
    await ctx.plugin(SessionData)
    await ctx.plugin(SessionProjection)
    await ctx.plugin(SystemPrompt)
    await ctx.plugin(Tools)
    await ctx.plugin(NativeRegistry, { allow: [TOOL] })
    installGuard(ctx, pending)
    const names = ctx.tools.getAll().map((tool) => tool.name)
    if (names.length !== 1 || names[0] !== TOOL) throw new Error(DENIAL)
  } catch {
    await ctx.fiber.dispose()
    throw new Error('工具初始化失败，请检查锁定的插件。')
  }
}
