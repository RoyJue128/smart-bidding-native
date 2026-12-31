// 以合成响应核对真实工作台适配器的同源、DTO 和错误边界。
// 仅截断网络发送，不直接调用服务、登录真实账号或读取凭据。
import { deepStrictEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createApi, createLogin } from '../../apps/web/src/adapters/http.ts'
import { parsePreview } from '../../apps/web/src/adapters/schemas.ts'
import { createSession, message, signIn } from '../../apps/web/src/application/session.ts'
import { STAGE_CONFLICT } from '../../apps/web/src/domain/viewState.ts'

const PROJECT = {
  id: 1,
  title: '合成项目',
  revision: 1,
  status: 'drafting',
  deadline: null,
  stage: 1,
  states: Array(6).fill('locked'),
  risks: null,
}
const MEMBER = {
  id: crypto.randomUUID(),
  alias: '内部成员',
  expiresAt: '2030-12-31T00:00:00Z',
}
const MODE = { revision: 0, offline: true, connected: false }
const JOB = {
  id: 1,
  project: 1,
  revision: 2,
  kind: 'project_init',
  status: 'queued',
  progress: 0,
  step: '等待',
  expired: false,
  current: true,
}
const REQUEST = { requestId: crypto.randomUUID(), revision: 2 }
const conflict = { code: 'STAGE_CONFLICT', message: '不可转述', detail: {} }

function fixture() {
  const calls: { path: string; method: string; body: unknown }[] = []
  const replies: Response[] = []
  let expired = 0
  const send: typeof fetch = async (path, options) => {
    equal(options?.mode, 'same-origin')
    equal(options?.credentials, 'same-origin')
    equal(options?.redirect, 'error')
    equal(options?.cache, 'no-store')
    calls.push({
      path: String(path),
      method: options?.method ?? 'GET',
      body: options?.body ? JSON.parse(String(options.body)) : null,
    })
    const response = replies.shift()
    if (!response) throw new Error('不可转述')
    return response
  }
  const queue = (body: unknown, status = 200) => replies.push(Response.json(body, { status }))
  const api = createApi(() => {
    expired++
  }, send)
  return {
    api,
    login: signIn(createLogin(send)),
    queue,
    calls,
    replies,
    expired: () => expired,
  }
}

test('登录失败留在表单，重试成功进入项目空间。受保护接口失效才触发跳转', async () => {
  const { queue, api, login, calls, expired } = fixture()
  queue({ code: 'LOGIN_FAILED', message: '内部详情', detail: {} }, 401)
  await rejects(login('a@example.com', '合成输入'), /登录失败，账号或密码不正确/)
  equal(expired(), 0)
  queue(MEMBER)
  equal(await login(' a@example.com ', '重试'), '/projects')
  deepStrictEqual(calls[1], {
    path: '/login',
    method: 'POST',
    body: { account: 'a@example.com', password: '重试' },
  })
  queue({ code: 'UNAUTHENTICATED', message: '内部详情', detail: {} }, 401)
  await rejects(api.current(), /登录已失效/)
  equal(expired(), 1)
})

test('读取工作区时仅请求同源路径，阶段冲突拒绝进入，预览同文案', async () => {
  const { api, calls, queue } = fixture()
  const session = createSession(api, '/projects/1')
  for (const body of [MEMBER, MODE, [PROJECT], PROJECT]) queue(body)
  deepStrictEqual((await session.load()).project, PROJECT)
  deepStrictEqual(
    calls.map((row) => row.path),
    [
      '/api/sessions/current',
      '/api/settings/offline-modes',
      '/api/projects?keyword=&status=all',
      '/api/projects/1',
    ],
  )
  queue(conflict, 409)
  await rejects(session.projects.enter(1, 2), { message: STAGE_CONFLICT })
  equal(calls.at(-1)?.path, '/api/projects/1/stages/2')
  deepStrictEqual(
    parsePreview(409, conflict, {
      projectId: 'project-01',
      anchorId: 'anchor-01',
      revision: 1,
    }),
    { kind: 'error', message: STAGE_CONFLICT },
  )
})

test('搜索编码与建项回执，拒绝额外身份字段、越界标识及错误对象', async () => {
  const { api, calls, queue } = fixture()
  queue([])
  await api.list('甲&乙', 'review')
  equal(calls[0]?.path, '/api/projects?keyword=%E7%94%B2%26%E4%B9%99&status=review')
  const form = { requestId: REQUEST.requestId, title: '项目', deadline: null }
  queue({ id: 4, revision: 1, job: 3 }, 202)
  equal((await api.create(form)).id, 4)
  deepStrictEqual(calls[1]?.body, form)
  const bad = { ...form, org: 1 }
  await rejects(api.create(bad))
  await rejects(api.create({ ...form, title: ' ' }))
  await rejects(api.project(0))
  await rejects(api.project(1, 7))
  equal(calls.length, 2)
  for (const field of [
    { id: 2 },
    { stage: 0 },
    { states: ['locked'] },
    { risks: [0, -1, 1] },
    { states: Array(6).fill('bad') },
    { deadline: '过期' },
    { extra: 1 },
  ]) {
    queue({ ...PROJECT, ...field })
    await rejects(api.project(1))
  }
})

test('任务进度、版本、动作路径与回执绑定，错误不泄露响应', async () => {
  const { api, queue, calls } = fixture()
  queue([JOB, { ...JOB, id: 2, progress: 100 }])
  equal((await api.jobs()).length, 2)
  queue([{ ...JOB, progress: 101 }])
  await rejects(api.jobs())
  queue({ id: 1, revision: 3 })
  await api.control(1, 'cancellations', REQUEST)
  deepStrictEqual(calls.at(-1), {
    path: '/api/jobs/1/cancellations',
    method: 'POST',
    body: REQUEST,
  })
  queue({ id: 2, revision: 3 }, 202)
  await rejects(api.control(1, 'retries', REQUEST))
  queue({ code: 'unknown', message: '不可转述', detail: {} }, 500)
  await rejects(api.jobs(), (error) => !message(error).includes('不可转述'))
  await rejects(api.jobs(), (error) => !message(error).includes('不可转述'))
})

test('设置按当前版本写入，读取实际模式，台账限 1 至 365 日，退出使用非凭证代号', async () => {
  const { api, queue, calls, replies } = fixture()
  queue({ revision: 1 })
  queue({ ...MODE, offline: false, revision: 1 })
  equal((await createSession(api, '/settings').toggle(MODE)).connected, false)
  equal(calls[0]?.method, 'PUT')
  deepStrictEqual(Object.keys(calls[0]?.body as object).sort(), ['offline', 'requestId', 'revision'])
  for (const days of [0, 366]) await rejects(api.records('audit', days))
  for (const days of [1, 365]) {
    queue([])
    await api.records('outbound', days)
  }
  equal(calls.at(-1)?.path, '/api/settings/records?kind=outbound&days=365')
  replies.push(new Response(null, { status: 204 }))
  await api.logout(MEMBER.id)
  equal(calls.at(-1)?.path, '/api/sessions/' + MEMBER.id)
  equal(calls.at(-1)?.method, 'DELETE')
})
