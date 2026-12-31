// 组织设置只接受两种精确型号。模型和旁路共享版本，但分别提交、分别核对。
// 受控响应模拟并发、换组织、授权失败和旧台账，不访问真实配置。
import { deepStrictEqual, equal, match, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createAssistantPort } from '../../apps/web/src/adapters/assistant.ts'
import { createApi } from '../../apps/web/src/adapters/http.ts'
import { createEngine, type Model, MODELS } from '../../apps/web/src/application/engine.ts'

const MEMBER = crypto.randomUUID()
const AT = '2099-01-01T00:00:00Z'
const MODEL = '/api/settings/ai-model'
const MODE = '/api/settings/offline-modes'
const TEST = { id: MEMBER, alias: '测试', expiresAt: AT }
const FORM = { model: 'deepseek-v4-pro' } as const
const expired = () => {
  throw Error('意外失效')
}

function simulate(status = 200, code = '') {
  const state = {
    member: MEMBER,
    model: 'deepseek-flash',
    revision: 2,
    offline: true,
    source: 'server',
    ignore: false,
    split: false,
  }
  const writes: string[] = []
  const reads: string[] = []
  function write(path: string, options: RequestInit) {
    const body = JSON.parse(String(options.body)) as Record<string, string>
    match(String(body.requestId), /^[\da-f-]{36}$/)
    delete body.requestId
    writes.push(path)
    deepStrictEqual(body, path === MODEL ? { revision: 2, ...FORM } : { revision: 3, offline: false })
    if (status !== 200) return Response.json({ code, message: 'PRIVATE', detail: {} }, { status })
    if (path === MODE) state.offline = false
    else if (!state.ignore) {
      state.model = FORM.model
      state.source = 'organization'
    }
    return Response.json({ revision: ++state.revision })
  }
  const send: typeof fetch = async (input, options) => {
    const path = String(input)
    if (path === '/api/sessions/current') return Response.json({ ...TEST, id: state.member })
    if (path !== MODEL && path !== MODE) throw Error('不允许其他请求')
    if (options?.method === 'PUT') return write(path, options)
    reads.push(path)
    const { revision, model, source, offline } = state
    return Response.json(
      path === MODEL
        ? { revision, model, source }
        : { revision: state.split ? revision + 1 : revision, offline, connected: false },
    )
  }
  const engine = createEngine(createAssistantPort(expired, send), createApi(expired, send))
  return { state, engine, writes, reads }
}

test('服务器默认允许显式保存。离线也可预选，开关与型号互不代写，任一写入后重读两项', async () => {
  const { engine, reads, writes } = simulate()
  const initial = await engine.load(MEMBER)
  equal(initial.selection.source, 'server')
  const chosen = await engine.save(MEMBER, 2, FORM)
  deepStrictEqual(chosen.selection, { revision: 3, source: 'organization', ...FORM })
  equal(chosen.mode.offline, true)
  const next = await engine.save(MEMBER, 3, { offline: false })
  equal(next.selection.model, FORM.model)
  equal(next.mode.revision, 4)
  equal(next.mode.offline, false)
  deepStrictEqual(writes, [MODEL, MODE])
  deepStrictEqual(reads, [MODEL, MODE, MODEL, MODE, MODEL, MODE])
})

test('模型值不裁空格、拒绝非白名单及附加字段，旧模式字段仍可读', async () => {
  deepStrictEqual(MODELS, ['deepseek-flash', 'deepseek-v4-pro'])
  let count = 0
  const send: typeof fetch = async () => {
    count++
    return Response.json({ revision: 3 })
  }
  const port = createAssistantPort(expired, send)
  const write = { requestId: crypto.randomUUID(), revision: 2, ...FORM }
  for (const model of ['deepseek-chat', 'deepseek-flash ', ' deepseek-v4-pro', 'DEEPSEEK-FLASH', '']) {
    await rejects(port.saveModel({ ...write, model: model as Model }))
    const read = createAssistantPort(expired, async () =>
      Response.json({ revision: 2, model, source: 'server' }),
    )
    await rejects(read.selection())
  }
  const unknown = { ...write, baseUrl: 'invalid' }
  await rejects(port.saveModel(unknown))
  equal(count, 0)
  const api = createApi(expired, async () => Response.json({ offline: false, revision: 1 }))
  equal((await api.mode()).connected, false)
})
test('回读错版、写入未生效、跨会话及 403/409/422/503 不得显示成功或自动重放', async () => {
  const trial = simulate()
  trial.state.split = true
  await rejects(trial.engine.load(MEMBER), /刷新设置/)
  trial.state.split = false
  trial.state.ignore = true
  await rejects(trial.engine.save(MEMBER, 2, FORM), /未能核实/)
  trial.state.member = crypto.randomUUID()
  await rejects(trial.engine.save(MEMBER, 3, FORM), /会话/)
  equal(trial.writes.length, 1)
  const cases: [number, string, RegExp][] = [
    [403, 'FORBIDDEN', /无权/],
    [409, 'STALE_VERSION', /刷新设置/],
    [409, 'REQUEST_CONFLICT', /刷新设置/],
    [422, 'INVALID_REQUEST', /核对/],
    [503, 'SERVICE_UNAVAILABLE', /稍后/],
  ]
  for (const [status, code, hint] of cases) {
    const { engine, writes } = simulate(status, code)
    await rejects(engine.save(MEMBER, 2, FORM), hint)
    deepStrictEqual(writes, [MODEL])
  }
})
test('台账保留实际型号，缺列与空值不回填', async () => {
  const row = { id: 1, alias: '测试', at: AT, action: '合成', target: '项目', result: '完成' }
  const entries = [row, { ...row, id: 2, model: null }, { ...row, id: 3, ...FORM }]
  const api = createApi(expired, async () => Response.json(entries))
  deepStrictEqual(await api.records('outbound', 30), entries)
})
