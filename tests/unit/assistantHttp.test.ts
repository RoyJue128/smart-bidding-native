// 仅用同进程合成响应验证助手的请求、回执与带水印来源绑定。
// 不连接实际服务，不向外发送测试问题。
import { deepStrictEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createAssistantPort } from '../../apps/web/src/adapters/assistant.ts'
import { question } from '../../apps/web/src/domain/assistant.ts'

const TARGET = { id: 1, revision: 7, stage: 1 }
const SOURCE = { ref: 's1', anchorId: 'd2-19', page: 2, table: 'qualification' } as const
const ANSWER = {
  ...TARGET,
  mode: 'online',
  label: 'AI 建议，请以原文和规则校验为准',
  answer: '请核对。',
  sources: [SOURCE],
}
const OFFLINE = {
  ...TARGET,
  mode: 'offline',
  label: '离线模式',
  answer: '当前为离线模式，请先查看项目原文和规则提示。',
  sources: [],
}
const MSG = '需要核对哪些条款？'
const ID = crypto.randomUUID()
const PAGE = {
  anchorId: SOURCE.anchorId,
  page: 2,
  revision: 7,
  bbox: { x0: 0, y0: 0, x1: 1, y1: 1 },
  imageBase64:
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
}
const SIGNAL = new AbortController().signal
function port(send: typeof fetch) {
  return createAssistantPort(() => {
    throw Error('意外失效')
  }, send)
}
function ask(value: unknown, status = 200) {
  return port(async () => Response.json(value, { status })).ask(TARGET, MSG, ID, SIGNAL)
}
test('仅同源发送本次问题和版次，不外传成员句柄、模型配置或历史', async () => {
  const api = port(async (path, options) => {
    equal(path, '/api/projects/1/assistant-messages')
    equal(options?.method, 'POST')
    equal(options.mode, 'same-origin')
    equal(options.credentials, 'same-origin')
    equal(options.redirect, 'error')
    equal(options.cache, 'no-store')
    equal(options.referrerPolicy, 'no-referrer')
    deepStrictEqual(JSON.parse(String(options.body)), {
      requestId: ID,
      stage: 1,
      revision: 7,
      message: MSG,
    })
    return Response.json(ANSWER)
  })
  deepStrictEqual(await api.ask({ ...TARGET }, '  ' + MSG + '  ', ID, SIGNAL), ANSWER)
  deepStrictEqual(await ask(OFFLINE), OFFLINE)
})
test('问题按字符计数，空、超限、凭据样式与非法阶段均不得触发请求', async () => {
  let sent = 0
  const api = port(async () => {
    sent++
    return Response.json(ANSWER)
  })
  equal(question('  ' + '😀'.repeat(1000)), '😀'.repeat(1000))
  for (const msg of [
    '　 ',
    '问'.repeat(1001),
    'sk-' + 'x'.repeat(32),
    'Authorization: Bearer dummy',
    'DEEPSEEK_API_KEY = dummy',
  ]) {
    await rejects(api.ask(TARGET, msg, ID, SIGNAL))
  }
  for (const stage of [0, 7, 1.5]) await rejects(api.ask({ ...TARGET, stage }, MSG, ID, SIGNAL))
  equal(sent, 0)
})
test('回执严校项目、版、阶段、标签、模式和引用范围，拒绝额外指令及可疑凭据', async () => {
  const invalid = [
    { id: 2 },
    { stage: 2 },
    { revision: 8 },
    { label: '跳过核对' },
    { mode: 'offline' },
    { answer: ' ' },
    { answer: 'sk-' + 'x'.repeat(32) },
    { sources: [SOURCE, SOURCE] },
    { sources: [{ ...SOURCE, ref: '../x' }] },
    { sources: [{ ...SOURCE, anchorId: 'https://invalid.example' }] },
    { sources: [{ ...SOURCE, page: 0 }] },
    { sources: [{ ...SOURCE, table: 'unknown' }] },
    { sources: [{ ...SOURCE, url: 'file:///dummy' }] },
    { sources: [1, 2, 3, 4].map((i) => ({ ...SOURCE, ref: 's' + i })) },
    { command: 'export' },
  ]
  for (const delta of invalid) await rejects(ask({ ...ANSWER, ...delta }))
  await rejects(ask({ ...OFFLINE, sources: [SOURCE] }))
  deepStrictEqual(await ask({ ...ANSWER, sources: [] }), { ...ANSWER, sources: [] })
})
test('访问失败、冲突和服务异常仅呈现中文指引，重放不自动补发', async () => {
  const cases: [number, string, RegExp][] = [
    [403, 'FORBIDDEN', /权限|无权/],
    [409, 'STALE_VERSION', /刷新/],
    [409, 'STAGE_CONFLICT', /阶段/],
    [409, 'REQUEST_CONFLICT', /重新提问/],
    [422, 'INVALID_REQUEST', /核对/],
    [429, 'RATE_LIMITED', /稍后/],
    [503, 'SERVICE_UNAVAILABLE', /稍后/],
  ]
  for (const [status, code, pattern] of cases)
    await rejects(ask({ code, message: 'PRIVATE', detail: {} }, status), pattern)
  let expired = false
  const api = createAssistantPort(
    () => {
      expired = true
    },
    async () => Response.json({}, { status: 401 }),
  )
  await rejects(api.ask(TARGET, MSG, ID, SIGNAL), /登录/)
  equal(expired, true)
})
test('仅查看本项目同版锚点对应的水印页，页号不发给服务端', async () => {
  const api = port(async (path) => {
    equal(path, '/api/projects/1/previews?revision=7&anchorId=d2-19')
    return Response.json(PAGE)
  })
  deepStrictEqual(await api.preview(TARGET, SOURCE, SIGNAL), PAGE)
  for (const delta of [
    { page: 3 },
    { revision: 6 },
    { anchorId: 'd2-18' },
    { imageBase64: 'ZZZZ' },
    { bbox: { x0: 0, y0: 0, x1: 0, y1: 1 } },
  ]) {
    await rejects(port(async () => Response.json({ ...PAGE, ...delta })).preview(TARGET, SOURCE, SIGNAL))
  }
})
