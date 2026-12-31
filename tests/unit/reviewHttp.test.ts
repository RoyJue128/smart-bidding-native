// 用进程内传输核验同源读写、任务隔离及正式文件验收。
// 不访问私桶或真实服务，校验下载之前必须拿到指定格式的完整成品。
import { deepEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createReviewPort } from '../../apps/web/src/adapters/review.ts'
const requestId = crypto.randomUUID()
const project = { id: 1, revision: 44 }
function port(path: string, result: object, body?: object, status = 200) {
  return createReviewPort(
    () => {},
    async (url, init) => {
      equal(url, '/api/projects/1/' + path)
      equal(init?.credentials, 'same-origin')
      equal(init?.redirect, 'error')
      equal(init?.cache, 'no-store')
      equal(init?.method, body ? 'POST' : 'GET')
      if (body) deepEqual(JSON.parse(String(init?.body)), { requestId, revision: 44, ...body })
      return Response.json(result, { status })
    },
  )
}
test('首扫使用确认排版证明，豁免与定稿按扫描号，导出另排队', async () => {
  const proofId = 'a'.repeat(64)
  const scan = { ...project, job: 63 }
  deepEqual(await port('reviews', scan, { proofId }, 202).scan({ ...project, proofId }, requestId), scan)
  const waive = { review: 63, issue: 'i-3', reason: '已确认接受此风险', confirmed: true as const }
  const decision = { ...project, review: 63, decision: 62 }
  deepEqual(await port('waivers', decision, waive).waive({ ...project, ...waive }, requestId), decision)
  await rejects(
    port('waivers', { ...decision, review: 64 }, waive).waive({ ...project, ...waive }, requestId),
  )
  const save = { review: 63, formats: ['pdf' as const], confirmed: true as const }
  const queued = { ...project, job: 64 }
  deepEqual(await port('exports', queued, save, 202).publish({ ...project, ...save }, requestId), queued)
  await rejects(port('exports', scan, save, 202).publish({ ...project, ...save }, requestId))
})
test('中止没有成品与历史，已投归档复核快照及下一版本', async () => {
  const stop = { mode: 'abandoned' as const, confirmed: true as const }
  const stopped = { id: 1, revision: 45, mode: 'abandoned', snapshot: null, history: null, job: null }
  deepEqual(await port('archives', stopped, stop).archive({ ...project, ...stop }, requestId), stopped)
  const sent = { mode: 'submitted' as const, confirmed: true as const, snapshot: 33 }
  const result = { id: 1, revision: 45, mode: 'submitted', snapshot: 33, history: 21, job: 65 }
  deepEqual(await port('archives', result, sent).archive({ ...project, ...sent }, requestId), result)
  for (const snapshot of [32, null])
    await rejects(
      port('archives', { ...result, snapshot }, sent).archive({ ...project, ...sent }, requestId),
    )
})
test('未发布、错版及冲突只显示本地提示', async () => {
  const response = { code: 'REVIEW_CONFLICT', message: '不可回显', detail: {} }
  await rejects(port('reviews?revision=44', response, undefined, 409).current(project), /终审依据已变化/)
})
test('同源指定格式成品检查长度、类型与摘要，拒绝替换和不完整文件', async () => {
  const data = '%PDF-example'
  const output = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(data))
  const file = { format: 'pdf' as const, size: data.length, digest: Buffer.from(output).toString('hex') }
  const api = createReviewPort(
    () => {},
    async (url, init) => {
      equal(url, '/api/projects/1/exports/33?format=pdf')
      equal(init?.mode, 'same-origin')
      return new Response(data, {
        headers: {
          'Content-Type': 'application/pdf',
          'Content-Disposition': 'attachment',
          'Cache-Control': 'no-store',
        },
      })
    },
  )
  equal(await (await api.download(1, 33, file)).text(), data)
  await rejects(api.download(1, 33, { ...file, size: 1 }))
  await rejects(api.download(1, 33, { ...file, digest: 'a'.repeat(64) }))
  await rejects(
    createReviewPort(
      () => {},
      async () => new Response(data),
    ).download(1, 33, file),
  )
})
