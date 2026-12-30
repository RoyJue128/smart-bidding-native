// 同源前端接入回归。使用合成标识和隔离传输复现版本错配、锚点错配和补遗重放。
// 不依赖真实项目、不生成原件或任务状态，不替代服务端和浏览器联调。
import { deepStrictEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createTenderPort } from '../../apps/web/src/adapters/preview.ts'
import { createInterpret } from '../../apps/web/src/application/interpret.ts'
import type { Clause, Tender } from '../../apps/web/src/domain/tenders.ts'

const BOX = { x0: 0.1, y0: 0.2, x1: 0.9, y1: 0.3 }
const ROW: Clause = {
  id: 'id-1',
  anchorId: 'd1-1',
  document: 1,
  chapter: '第一章',
  number: '2.5',
  page: 3,
  bbox: BOX,
  uncertain: false,
  package: '2',
  table: 'redlines',
  section: 'sec-02',
  confidence: '84.99',
  risk: 'red',
  critical: true,
  star: true,
  source: 'rule',
  text: '★最高投标限价 165.00 万元',
  original: '★最高投标限价 165.00 万元',
  confirmed: false,
  template: '',
  fields: [],
}
const SAFE: Clause = {
  ...ROW,
  id: 'safe',
  anchorId: 'd1-2',
  number: '3',
  package: '',
  risk: 'green',
  table: 'metadata',
  confidence: '85.00',
  star: false,
  critical: false,
  text: '公告',
  original: '公告',
}
const REF = { id: 1, revision: 2 }
const SNAP: Tender = {
  ...REF,
  status: 'ready',
  job: 12,
  packages: [
    { ref: '1', name: '标包 1' },
    { ref: '2', name: '标包 2' },
  ],
  package: '2',
  tenderCode: 'DEMO-01',
  maxBidLimitWan: '165.00',
  states: ['not_started', 'locked', 'locked', 'locked', 'locked', 'locked'],
  tables: { metadata: [SAFE], redlines: [ROW], scoring: [], qualification: [], supply: [], templates: [] },
  changes: [],
}
const IMAGE = { anchorId: 'd1-1', revision: 2, page: 3, bbox: BOX, imageBase64: 'iVBORw0KGgo=' }
const FILE = new File(['PDF'], 'sample.pdf', { type: 'application/pdf' })
const PAYLOAD = { name: 'sample.pdf', mime: 'application/pdf', contentBase64: 'UERG' }
const INFO = { limit: '165.00', tenderCode: 'DEMO-01' }

function fixture() {
  const calls: { path: string; body: Record<string, unknown> }[] = []
  const responses: Response[] = []
  const send: typeof fetch = async (path, options) => {
    equal(options?.mode, 'same-origin')
    equal(options?.redirect, 'error')
    equal(options?.credentials, 'same-origin')
    equal(options?.cache, 'no-store')
    calls.push({ path: String(path), body: JSON.parse(String(options?.body ?? '{}')) })
    const response = responses.shift()
    if (!response) throw new Error('没有设置响应')
    return response
  }
  const queue = (json: unknown, status = 200) => responses.push(Response.json(json, { status }))
  const port = createTenderPort(() => {
    throw new Error('失效')
  }, send)
  const api = createInterpret(port, async () => ({
    ...REF,
    states: SNAP.states,
    stage: 1,
    title: '样例',
    status: 'drafting',
    risks: null,
    deadline: null,
  }))
  return { api, queue, calls, port }
}

test('新建、空项目补传和选包按版本顺序写入，不传账号、路径或其他包', async () => {
  const { api, calls, queue } = fixture()
  queue({ id: 1, revision: 1, job: 11 }, 202)
  await api.create(FILE, { ...INFO, title: '', deadline: '' })
  deepStrictEqual(calls[0]?.body, {
    requestId: calls[0]?.body.requestId,
    revision: 0,
    file: PAYLOAD,
    tenderCode: 'DEMO-01',
    maxBidLimitWan: '165.00',
  })
  const empty: Tender = { ...SNAP, status: 'empty', package: '', revision: 1 }
  await rejects(api.select(empty, '1'))
  queue({ ...REF, job: 12 }, 202)
  await api.attach(empty, FILE, INFO)
  equal(calls[1]?.path, '/api/projects/1/tender-documents')
  equal(calls[1]?.body.maxBidLimitWan, '165.00')
  const choose: Tender = { ...SNAP, status: 'choose_package', package: '' }
  await rejects(api.select(choose, '3'))
  queue({ id: 1, revision: 3, job: 13 }, 202)
  await api.select(choose, '2')
  equal(calls[2]?.path, '/api/projects/1/packages')
  deepStrictEqual(calls[2]?.body, { requestId: calls[2]?.body.requestId, revision: 2, package: '2' })
})

test('六表核对项目、状态、包号、底表归属及定位信息；未知字段不穿透', async () => {
  const { api, queue, calls } = fixture()
  queue(SNAP)
  deepStrictEqual((await api.load(1)).doc, SNAP)
  equal(calls[0]?.path, '/api/projects/1/tables?revision=2')
  for (const change of [
    { revision: 1 },
    { id: 2 },
    { package: '1' },
    { url: '/origin' },
    { states: Array(6).fill('locked') },
  ]) {
    queue({ ...SNAP, ...change })
    await rejects(api.load(1))
  }
  for (const change of [
    { package: '1' },
    { table: 'supply' },
    { page: null },
    { bbox: { ...BOX, y1: 0 } },
    { section: 'sec-13' },
    { confidence: '101' },
  ]) {
    queue({ ...SNAP, tables: { ...SNAP.tables, redlines: [{ ...ROW, ...change }] } })
    await rejects(api.load(1))
  }
})

test('预览按独立锚点编号精确核对项目版本和行框；旧锚点仅限当前补遗对照', async () => {
  const { api, queue, calls } = fixture()
  for (const change of [
    { anchorId: ROW.id },
    { page: 4 },
    { revision: 1 },
    { bbox: { ...BOX, y0: 0.1 } },
    { imageBase64: 'YWJj' },
  ]) {
    queue({ ...IMAGE, ...change })
    await rejects(api.view(SNAP, ROW))
  }
  equal(calls[0]?.path, '/api/projects/1/previews?revision=2&anchorId=d1-1')
  const previous = { ...ROW, id: 'before', anchorId: 'd0-1' }
  await rejects(api.view(SNAP, previous))
  const delta: Tender = { ...SNAP, changes: [{ action: 'replace', before: previous, after: ROW }] }
  queue({ ...IMAGE, anchorId: 'd0-1' })
  equal((await api.view(delta, previous)).anchorId, 'd0-1')
  equal(calls.length, 6)
})

test('单项只提交当前条款校正，批量完全排除人工项并报告跳过，待处理不能前进', async () => {
  const { api, calls, queue } = fixture()
  const ack = { id: 1, revision: 3, accepted: 1, skipped: 0 }
  queue(ack)
  deepStrictEqual(await api.batch(SNAP), { ...ack, skipped: 1 })
  deepStrictEqual(calls[0]?.body, {
    requestId: calls[0]?.body.requestId,
    revision: 2,
    mode: 'batch',
    items: ['safe'],
  })
  await rejects(api.advance(SNAP))
  await rejects(api.review(SNAP, ROW, 'revoke', '校正'))
  await rejects(api.review(SNAP, { ...ROW }, 'single'))
  queue(ack)
  await api.review(SNAP, ROW, 'single', '限价 165 万元')
  deepStrictEqual(calls[1]?.body, {
    requestId: calls[1]?.body.requestId,
    revision: 2,
    mode: 'single',
    items: ['id-1'],
    edits: { 'id-1': '限价 165 万元' },
  })
  const confirmed = { ...SNAP, tables: { ...SNAP.tables, redlines: [{ ...ROW, confirmed: true }] } }
  queue({ id: 1, revision: 3, stage: 2 })
  await api.advance(confirmed)
  equal(calls[2]?.path, '/api/projects/1/stages/1/confirmations')
  equal(calls[2]?.body.confirmed, true)
})

test('补遗允许同一项目原始回执，禁止未来版本、串号及无目标替换', async () => {
  const { api, queue, calls } = fixture()
  queue({ id: 1, revision: 2, job: 10 }, 202)
  equal((await api.add(SNAP, FILE)).revision, 2)
  equal(calls[0]?.path, '/api/projects/1/addenda')
  for (const data of [
    { id: 2, revision: 3, job: 11 },
    { id: 1, revision: 4, job: 12 },
  ]) {
    queue(data, 202)
    await rejects(api.add(SNAP, FILE))
  }
  const delta = { action: 'uncertain' as const, before: null, after: { ...ROW, id: 'changed' } }
  const review: Tender = { ...SNAP, status: 'review_delta', changes: [delta] }
  await rejects(api.resolve(review, delta, 'replace', 'other'))
  await rejects(api.batch(review))
  queue({ id: 1, revision: 3 })
  await api.resolve(review, delta, 'replace', ROW.id)
  deepStrictEqual(calls[3]?.body, {
    requestId: calls[3]?.body.requestId,
    revision: 2,
    anchorId: 'changed',
    target: ROW.id,
    action: 'replace',
  })
})

test('任务绑定编号、所属项目和类型。存疑且缺页框时不请求、不确认；冲突文案只取本地', async () => {
  const { api, calls, queue } = fixture()
  const job = {
    id: 12,
    project: 1,
    kind: 'tender_package',
    status: 'running',
    step: '索引',
    progress: 10,
    revision: 4,
    expired: false,
    current: true,
  }
  for (const change of [{ kind: 'asset_parse' }, { project: 2 }, { id: 13 }]) {
    queue({ ...job, ...change })
    await rejects(api.job(12, 1))
  }
  queue(job)
  equal((await api.job(12, 1)).revision, 4)
  const lost = { ...ROW, page: null, bbox: null, uncertain: true }
  const doc = { ...SNAP, tables: { ...SNAP.tables, redlines: [lost] } }
  await rejects(api.view(doc, lost))
  await rejects(api.review(doc, lost, 'single'))
  equal(calls.length, 4)
  queue({ code: 'TENDER_CONFLICT', message: '不可直接显示', detail: {} }, 409)
  await rejects(api.load(1), /请刷新并核对标包、开标时间和待确认项。/)
})

test('任务在项目和六表读取之间同版发布时复核一次项目，跨版仍然拒绝', async () => {
  const { port, queue } = fixture()
  for (const revision of [2, 3]) {
    let reads = 0
    const api = createInterpret(port, async () => ({
      id: REF.id,
      revision: ++reads === 1 ? REF.revision : revision,
      states: reads === 1 ? SNAP.states.map(() => 'locked' as const) : SNAP.states,
      stage: 1,
      title: '样例',
      status: 'drafting',
      risks: null,
      deadline: null,
    }))
    queue(SNAP)
    if (revision === 2) deepStrictEqual((await api.load(1)).project.states, SNAP.states)
    else await rejects(api.load(1), /项目阶段已更新/)
    equal(reads, 2)
  }
})
