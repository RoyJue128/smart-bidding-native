// 截获本机同源端口验证步骤、绑定与失败关闭，禁止商业文件、远端请求和原件地址。
// 模拟响应只用于传输边界，不作为真实排版或水印检查证据。
import { deepEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createRender } from '../../apps/web/src/adapters/render.ts'

const REF = { id: 1, revision: 9 }
const KEY = '00000000-0000-4000-8000-000000000123'
const CONFIG = { marginTop: '2.54', fontLabel: '宋体', lineHeight: '1.5', showSealBox: true } as const
const PROOF = 'a'.repeat(64)
const TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
function receive(answer: Response) {
  const calls: { path: string; body: unknown }[] = []
  const port = createRender(
    () => {},
    async (path, options) => {
      equal(options?.credentials, 'same-origin')
      equal(options?.mode, 'same-origin')
      equal(options?.redirect, 'error')
      equal(options?.cache, 'no-store')
      calls.push({ path: String(path), body: options?.body ? JSON.parse(String(options.body)) : null })
      return answer
    },
  )
  return { port, calls }
}
test('采纳只发本版样式，忽略只审计，排版回执必须推进一版，任务须同项目同类型', async () => {
  const response = { id: 1, revision: 10, job: 32 }
  const { port, calls } = receive(Response.json(response, { status: 202 }))
  const data = { ...REF, source: 'suggestion' as const, config: CONFIG }
  deepEqual(await port.render(data, KEY), response)
  deepEqual(calls, [
    {
      path: '/api/projects/1/layouts',
      body: { requestId: KEY, revision: 9, source: 'suggestion', config: CONFIG },
    },
  ])
  await rejects(
    receive(Response.json({ ...response, revision: 9 }, { status: 202 })).port.render(data, KEY),
  )
  const ignored = receive(Response.json({ ...REF, ignored: true }))
  await ignored.port.ignore(REF, KEY)
  deepEqual(ignored.calls, [
    { path: '/api/projects/1/layout-suggestions/ignore', body: { requestId: KEY, revision: 9 } },
  ])
  const job = {
    id: 32,
    revision: 2,
    kind: 'layout_render',
    status: 'running',
    step: '排版',
    progress: 1,
    expired: false,
    current: true,
    project: 1,
  }
  deepEqual(await receive(Response.json(job)).port.job(32, 1), job)
  for (const change of [{ kind: 'chapter_draft' }, { project: 2 }, { id: 33 }])
    await rejects(receive(Response.json({ ...job, ...change })).port.job(32, 1))
})
test('水印页须绑定项目、版次、实页，拒绝错页与原件地址', async () => {
  const input = { ...REF, page: 3, imageBase64: 'iVBORw0KGgo=' }
  const { port, calls } = receive(Response.json(input))
  equal(await port.preview(REF, 3), input.imageBase64)
  deepEqual(calls, [{ path: '/api/projects/1/layout-previews?revision=9&page=3', body: null }])
  for (const change of [
    { page: 2 },
    { id: 2 },
    { revision: 8 },
    { url: '原件' },
    { imageBase64: 'bm90cG5n' },
  ])
    await rejects(receive(Response.json({ ...input, ...change })).port.preview(REF, 3))
})
test('草稿二次确认后仅接收指定二进制格式，拒绝空文件及错误媒体类型', async () => {
  const draft = { ...REF, confirmed: true as const, proofId: PROOF }
  const file = new Uint8Array([80, 75, 3, 4, 1])
  const { port, calls } = receive(new Response(file, { headers: { 'Content-Type': TYPE } }))
  equal((await port.draft(draft, KEY)).size, file.length)
  deepEqual(calls, [
    {
      path: '/api/projects/1/draft-exports',
      body: { revision: 9, requestId: KEY, confirmed: true, proofId: PROOF },
    },
  ])
  for (const bad of [
    new Response(file),
    new Response(null, { headers: { 'Content-Type': TYPE } }),
    Response.json({ url: '原件' }),
  ])
    await rejects(receive(bad).port.draft(draft, KEY))
})
test('确认遇 409 只出本地指引，禁止错版与越级回执', async () => {
  const input = { ...REF, confirmed: true as const }
  const conflict = Response.json(
    { code: 'LAYOUT_CONFLICT', message: '不可展示', detail: {} },
    { status: 409 },
  )
  const { port, calls } = receive(conflict)
  await rejects(port.advance(input, KEY), {
    message: '排版或复验证明未通过，请核对差异、附件和格式后重新排版。',
  })
  deepEqual(calls, [
    {
      path: '/api/projects/1/stages/5/confirmations',
      body: { revision: 9, requestId: KEY, confirmed: true },
    },
  ])
  for (const invalid of [
    { stage: 5, revision: 10 },
    { stage: 6, revision: 9 },
  ])
    await rejects(receive(Response.json({ id: 1, ...invalid })).port.advance(input, KEY))
})
