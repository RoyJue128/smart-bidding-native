// 使用假会话、同源模拟传输与延迟回执验证会话隔离和重试。
// 只传入合成代号，验证来源由当前对话产生且迟到的回答不能重新出现。
import { deepStrictEqual, equal, match, notEqual, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createAssistantPort } from '../../apps/web/src/adapters/assistant.ts'
import { createApi } from '../../apps/web/src/adapters/http.ts'
import {
  createAssistant,
  LABEL,
  OFFLINE,
  type Transcript,
} from '../../apps/web/src/application/assistant.ts'
const TARGET = { id: 1, revision: 7, stage: 2 }
const MEMBER = crypto.randomUUID()
const SOURCE = { ref: 's1', anchorId: 'd2-19', page: 2, table: 'qualification' } as const
const ANSWER = {
  ...TARGET,
  mode: 'online',
  label: LABEL,
  sources: [SOURCE],
  answer: '<button>命令</button>',
}
const PROJECT = {
  ...TARGET,
  status: 'drafting',
  title: '测试项目',
  deadline: null,
  states: ['confirmed', 'in_progress', 'locked', 'locked', 'locked', 'locked'],
}
const MSG = '需要核对哪些条款？'

function setup(respond: () => Promise<Response>) {
  const state = { member: MEMBER, project: structuredClone(PROJECT) }
  const events: Transcript[] = []
  const ids: string[] = []
  const signals: AbortSignal[] = []
  const send: typeof fetch = async (path, options) => {
    if (path === '/api/sessions/current')
      return Response.json({ id: state.member, alias: '合成', expiresAt: '2099-01-01T00:00:00Z' })
    if (path === '/api/projects/1/stages/2') return Response.json(state.project)
    equal(path, '/api/projects/1/assistant-messages')
    const body = JSON.parse(String(options?.body)) as Record<string, string>
    equal(body.message, MSG)
    if (!options?.signal || !body.requestId) throw Error('缺少中止信号或请求号')
    signals.push(options.signal)
    ids.push(body.requestId)
    return respond()
  }
  const expired = () => {
    throw Error('意外失效')
  }
  const api = createAssistant(createAssistantPort(expired, send), createApi(expired, send))
  const thread = api.open({ target: TARGET, member: MEMBER }, (next) => events.push(next))
  return { state, events, ids, signals, thread }
}
test('并发发送只接受一次，手动重试用新请求号。服务原文不会成为错误提示', async () => {
  let first = true
  const chat = setup(async () => {
    if (!first) return Response.json(ANSWER)
    first = false
    throw new Error('PRIVATE')
  })
  const request = chat.thread.send(MSG)
  deepStrictEqual(chat.events[0], { turns: [], pending: MSG })
  await chat.thread.send(MSG)
  await request
  equal(chat.ids.length, 1)
  equal(chat.events.at(-1)?.failed, MSG)
  equal(chat.events.at(-1)?.error?.includes('PRIVATE'), false)
  await chat.thread.send(MSG)
  equal(chat.ids.length, 2)
  notEqual(chat.ids[0], chat.ids[1])
  deepStrictEqual(chat.events.at(-1), { turns: [{ question: MSG, answer: ANSWER }] })
  await rejects(chat.thread.preview({ ...SOURCE }, new AbortController().signal), /来源已失效/)
})
test('关闭当前页即取消请求，迟到响应不能回流', async () => {
  let start: () => void
  let finish: (value: Response) => void
  const started = new Promise<void>((resolve) => {
    start = resolve
  })
  const delay = new Promise<Response>((resolve) => {
    finish = resolve
  })
  const chat = setup(() => {
    start()
    return delay
  })
  const pending = chat.thread.send(MSG)
  await started
  chat.thread.close()
  equal(chat.signals[0]?.aborted, true)
  finish!(Response.json(ANSWER))
  await pending
  await chat.thread.send(MSG)
  equal(chat.ids.length, 1)
  equal(chat.events.length, 1)
})
test('切换会话、前置失效或换版时清空已读记录，禁止再次发送', async () => {
  for (const change of ['member', 'version', 'stage']) {
    const chat = setup(async () => Response.json(ANSWER))
    await chat.thread.send(MSG)
    if (change === 'member') chat.state.member = crypto.randomUUID()
    if (change === 'version') chat.state.project.revision++
    if (change === 'stage') chat.state.project.states[0] = 'needs_review'
    await chat.thread.send(MSG)
    await chat.thread.send(MSG)
    equal(chat.events.at(-1)?.expired, true)
    deepStrictEqual(chat.events.at(-1)?.turns, [])
    equal(chat.ids.length, 1)
  }
})
test('请求期间成员切换或访问被拒均清空历史和错误草稿', async () => {
  for (const change of ['member', 'permission']) {
    const chat = setup(async () => {
      if (change === 'permission')
        return Response.json({ code: 'FORBIDDEN', message: 'PRIVATE', detail: {} }, { status: 403 })
      chat.state.member = crypto.randomUUID()
      return Response.json(ANSWER)
    })
    await chat.thread.send(MSG)
    const final = chat.events.at(-1)
    equal(final?.expired, true)
    match(final?.error ?? '', /无权|会话/)
    equal(final?.failed, undefined)
    deepStrictEqual(final?.turns, [])
  }
})
test('在线配置收到离线回执只给出离线解释，不重试', async () => {
  const answer = { ...TARGET, label: '离线模式', mode: 'offline', sources: [], answer: OFFLINE }
  const chat = setup(async () => Response.json(answer))
  await chat.thread.send(MSG)
  deepStrictEqual(chat.events.at(-1), { turns: [{ question: MSG, answer }] })
  equal(chat.ids.length, 1)
})
