// 用虚构条款核对六表和补遗中的隔离标志、人工复核与原任务续接。
// 传输只在内存中记录合成请求，不读取文件、模型或实际任务。
import { deepStrictEqual, equal, notEqual, ok, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createApi } from '../../apps/web/src/adapters/http.ts'
import { createTenderPort } from '../../apps/web/src/adapters/preview.ts'
import {
  batchPlan,
  type Clause,
  createInterpret,
  type Tender,
} from '../../apps/web/src/application/interpret.ts'
import { createJobs } from '../../apps/web/src/application/jobs.ts'

const NOTICE = '仅本机处理，请对照原文单条复核。'
const REF = { id: 1, revision: 7 }
const ORDINARY: Clause = {
  id: 'normal',
  anchorId: 'd2-1',
  document: 2,
  number: '1',
  chapter: '第一章',
  page: 1,
  bbox: { x0: 0, y0: 0.1, x1: 1, y1: 0.2 },
  uncertain: false,
  package: '2',
  table: 'metadata',
  section: 'sec-01',
  confidence: '90',
  risk: 'green',
  star: false,
  critical: false,
  confirmed: false,
  source: 'rule',
  original: '保证金缴纳凭据',
  text: '保证金缴纳凭据',
  template: '',
  fields: [],
}
const LOCAL = {
  ...ORDINARY,
  id: 'local',
  anchorId: 'd1-1',
  document: 1,
  number: '2',
  isolated: true,
  package: '',
  text: NOTICE,
  original: NOTICE,
  confidence: null,
  risk: 'amber' as const,
}
function snapshot(...rows: Clause[]): Tender {
  return {
    ...REF,
    status: 'ready',
    job: 31,
    packages: [{ ref: '2', name: '标包 2' }],
    package: '2',
    tenderCode: '',
    maxBidLimitWan: null,
    states: ['in_progress', 'locked', 'locked', 'locked', 'locked', 'locked'],
    tables: { metadata: rows, redlines: [], scoring: [], qualification: [], supply: [], templates: [] },
    changes: [],
  }
}

function fixture() {
  const calls: { path: string; body: Record<string, unknown> }[] = []
  const responses: Response[] = []
  const send: typeof fetch = async (path, options) => {
    calls.push({ path: String(path), body: JSON.parse(String(options?.body ?? '{}')) })
    const response = responses.shift()
    if (!response) throw new Error('意外请求')
    return response
  }
  const unused = (): never => {
    throw new Error('非预期调用')
  }
  const port = createTenderPort(unused, send)
  return {
    calls,
    port,
    api: createInterpret(port, async () => unused()),
    jobs: createJobs(createApi(unused, send)),
    queue: (value: unknown, status = 200) => responses.push(Response.json(value, { status })),
  }
}

test('隔离标志贯穿六表与补遗。既有空置信度不推断隔离，红线及已确认状态不变', async () => {
  const { port, queue } = fixture()
  const red = { ...LOCAL, risk: 'red' as const, confirmed: true }
  const legacy = { ...ORDINARY, confidence: null }
  const current = { ...ORDINARY, isolated: false }
  for (const normal of [legacy, current]) {
    const doc = snapshot(normal, red)
    doc.changes = [{ action: 'replace', before: LOCAL, after: red }]
    queue(doc)
    deepStrictEqual(await port.read(REF), doc)
  }
})

test('隔离行拒绝错型、非固定提示、伪装 AI、绿色、虚构置信度、跨包与额外字段', async () => {
  const { port, queue } = fixture()
  for (const change of [
    { isolated: 'true' },
    { isolated: null },
    { text: '不可显示' },
    { original: '不可显示' },
    { source: 'ai' },
    { risk: 'green' },
    { confidence: '99' },
    { package: '1' },
    { raw: '不可显示' },
  ]) {
    const doc = snapshot()
    queue({ ...doc, tables: { ...doc.tables, metadata: [{ ...LOCAL, ...change }] } })
    await rejects(port.read(REF))
  }
  queue({
    ...snapshot(),
    changes: [{ action: 'delete', before: { ...LOCAL, original: '不可显示' }, after: null }],
  })
  await rejects(port.read(REF))
})

test('隔离单独阻断批量，人工确认后不再占用待核数，也不进入批量', () => {
  const high = { ...LOCAL, confidence: '100' }
  deepStrictEqual(batchPlan([high, ORDINARY]), { eligible: ['normal'], manual: ['local'] })
  deepStrictEqual(batchPlan([{ ...high, confirmed: true }, ORDINARY]), { eligible: ['normal'], manual: [] })
})

test('隔离行拒绝将提示或人工输入写入 edits，缺定位、未核对时仍有门禁', async () => {
  const { api, calls } = fixture()
  const doc = snapshot(LOCAL)
  for (const text of [NOTICE, '人工输入']) await rejects(api.review(doc, LOCAL, 'single', text))
  const lost = { ...LOCAL, bbox: null, uncertain: true }
  await rejects(api.view(snapshot(lost), lost))
  await rejects(api.review(snapshot(lost), lost, 'single'))
  await rejects(api.advance(doc))
  equal(calls.length, 0)
})

test('按授权版次、文档锚点和页框回看。仅单条确认或撤销，写请求不携带隔离标志和提示', async () => {
  const { api, queue, calls } = fixture()
  const doc = snapshot(LOCAL, ORDINARY)
  const page = {
    anchorId: LOCAL.anchorId,
    revision: 7,
    page: 1,
    bbox: LOCAL.bbox,
    imageBase64: 'iVBORw0KGgo=',
  }
  queue({ ...page, anchorId: ORDINARY.anchorId })
  await rejects(api.view(doc, LOCAL))
  queue(page)
  deepStrictEqual(await api.view(doc, LOCAL), page)
  equal(calls[1]?.path, '/api/projects/1/previews?revision=7&anchorId=d1-1')
  const ack = { id: 1, revision: 8, accepted: 1, skipped: 0 }
  queue(ack)
  await api.review(doc, LOCAL, 'single')
  const done = { ...LOCAL, confirmed: true }
  queue({ ...ack, revision: 9 })
  await api.review({ ...snapshot(done), revision: 8 }, done, 'revoke')
  queue({ ...ack, revision: 10 })
  equal((await api.batch({ ...doc, revision: 9 })).skipped, 1)
  for (const [index, mode] of ['single', 'revoke', 'batch'].entries()) {
    const call = calls[index + 2]
    ok(call)
    equal(call.path, '/api/projects/1/clause-confirmations')
    deepStrictEqual(call.body, {
      revision: 7 + index,
      requestId: call.body.requestId,
      mode,
      items: [mode === 'batch' ? 'normal' : 'local'],
    })
  }
})

test('原拆解任务只读服务提示，手动重试绑定任务当前版本，其他失败提示保持原意', async () => {
  const { api, jobs, queue, calls } = fixture()
  const job = {
    id: 31,
    revision: 4,
    project: 1,
    kind: 'tender_package',
    status: 'failed',
    progress: 10,
    current: true,
    expired: false,
    step: '部分条款未能安全处理，请重试原任务并核对待复核条款。',
  }
  const other = { ...job, id: 32, step: '文件格式无法解析。' }
  queue([job, other])
  deepStrictEqual(await jobs.list(1), [job, other])
  queue(job)
  const failed = await api.job(31, 1)
  equal(failed.step, job.step)
  await rejects(jobs.change({ ...failed, current: false }, 'retries'))
  equal(calls.length, 2)
  for (const revision of [4, 6]) {
    queue({ id: 31, revision: revision + 1 }, 202)
    await jobs.change({ ...failed, revision }, 'retries')
    const call = calls.at(-1)
    ok(call)
    equal(call.path, '/api/jobs/31/retries')
    deepStrictEqual(call.body, { revision, requestId: call.body.requestId })
  }
  notEqual(calls[2]?.body.requestId, calls[3]?.body.requestId)
  equal(calls.length, 4)
})
