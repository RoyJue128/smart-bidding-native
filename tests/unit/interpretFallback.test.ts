// 以合成项目验证当前六表、补遗两侧和原任务的兜底投影。
// 只使用内存传输，确认和原文读取均走实际适配器，不接触原件或外部模型。
import { deepStrictEqual, equal, ok, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createTenderPort } from '../../apps/web/src/adapters/preview.ts'
import {
  batchPlan,
  type Clause,
  createInterpret,
  type Tender,
} from '../../apps/web/src/application/interpret.ts'
import { controls } from '../../apps/web/src/application/jobs.ts'

const REF = { id: 1, revision: 7 }
const NORMAL: Clause = {
  id: 'd1-1',
  anchorId: 'd1-1',
  document: 1,
  chapter: '第一章',
  number: '1.1',
  page: 1,
  bbox: { x0: 0, y0: 0, x1: 1, y1: 0.3 },
  uncertain: false,
  package: '2',
  table: 'metadata',
  section: 'sec-01',
  confidence: '85',
  risk: 'green',
  star: false,
  critical: false,
  confirmed: false,
  source: 'rule',
  original: '合成供货要求',
  text: '合成供货要求',
  template: '',
  fields: [],
}
const FALLBACK = {
  ...NORMAL,
  id: 'd2-1',
  anchorId: 'd2-1',
  document: 2,
  number: '1.2',
  package: '',
  risk: 'amber' as const,
  confidence: null,
  isolated: false,
  fallback: true,
}
const NOTICE = '部分批次已由本机规则兜底，请重点核对'
function snapshot(...rows: Clause[]): Tender {
  return {
    ...REF,
    job: null,
    package: '2',
    packages: [{ ref: '2', name: '标包 2' }],
    status: 'ready',
    states: ['in_progress', 'locked', 'locked', 'locked', 'locked', 'locked'],
    maxBidLimitWan: null,
    tenderCode: '',
    tables: { metadata: rows, redlines: [], templates: [], scoring: [], qualification: [], supply: [] },
    changes: [],
  }
}

function fixture() {
  const responses: Response[] = []
  const paths: string[] = []
  const writes: Record<string, unknown>[] = []
  const send: typeof fetch = async (path, options) => {
    equal(options?.mode, 'same-origin')
    equal(options?.cache, 'no-store')
    paths.push(String(path))
    if (options?.body) writes.push(JSON.parse(String(options.body)))
    const response = responses.shift()
    if (!response) throw new Error('非预期调用')
    return response
  }
  const unused = (): never => {
    throw new Error('不应调用')
  }
  const port = createTenderPort(unused, send)
  return {
    port,
    api: createInterpret(port, async () => unused()),
    paths,
    writes,
    queue: (value: unknown, status = 200) => responses.push(Response.json(value, { status })),
  }
}

test('六表及补遗保留当前和历史兜底标志、风险、原件位置和确认状态', async () => {
  const { port, queue, writes } = fixture()
  const red = { ...FALLBACK, critical: true, risk: 'red' as const, confirmed: true }
  const current = { ...NORMAL, fallback: false, source: 'ai' as const, confidence: null }
  const doc = snapshot(current, red)
  doc.changes = [
    { action: 'replace', before: FALLBACK, after: current },
    { action: 'add', before: null, after: red },
  ]
  for (let read = 0; read < 2; read++) {
    queue(doc)
    deepStrictEqual(await port.read(REF), doc)
  }
  equal(writes.length, 0)
})

test('缺标志的旧数据、缺置信度和隔离提示不产生兜底标志', async () => {
  const { port, queue } = fixture()
  const text = '仅本机处理，请对照原文单条复核。'
  const isolated = {
    ...NORMAL,
    isolated: true,
    risk: 'amber' as const,
    confidence: null,
    text,
    original: text,
  }
  for (const row of [NORMAL, { ...NORMAL, confidence: null }, isolated]) {
    const doc = snapshot(row)
    queue(doc)
    deepStrictEqual(await port.read(REF), doc)
  }
})

test('拒绝错型、跨包、虚构置信度和额外载荷，补遗两侧沿用严格校验', async () => {
  const { port, queue } = fixture()
  const base = snapshot()
  for (const change of [
    { fallback: 1 },
    { fallback: 'false' },
    { fallback: null },
    { package: '1' },
    { confidence: '85' },
    { source: 'ai' },
    { risk: 'green' },
    { star: true },
    { critical: true },
    { raw: true },
  ]) {
    const bad = { ...FALLBACK, ...change }
    queue({ ...base, tables: { ...base.tables, metadata: [bad] } })
    await rejects(port.read(REF))
    for (const side of ['before', 'after']) {
      queue({ ...base, changes: [{ action: 'replace', before: NORMAL, after: NORMAL, [side]: bad }] })
      await rejects(port.read(REF))
    }
  }
})

test('兜底独立于置信度阻止批量和阶段推进，确认后不再计待核', async () => {
  const { api, paths } = fixture()
  const high = { ...FALLBACK, confidence: '100' }
  deepStrictEqual(batchPlan([NORMAL, high]), { eligible: [NORMAL.id], manual: [high.id] })
  deepStrictEqual(batchPlan([{ ...high, confirmed: true }]), { eligible: [], manual: [] })
  await rejects(api.advance(snapshot(high)))
  await rejects(api.batch(snapshot(high)))
  equal(paths.length, 0)
})

test('原文拒绝越权及错锚点，补遗可回看，单条和批量均不回写只读字段', async () => {
  const { api, port, queue, paths, writes } = fixture()
  const doc = snapshot(NORMAL)
  doc.changes = [{ action: 'add', before: null, after: FALLBACK }]
  const page = {
    revision: 7,
    page: 1,
    bbox: FALLBACK.bbox,
    anchorId: FALLBACK.anchorId,
    imageBase64: 'iVBORw0KGgo=',
  }
  queue({ code: 'FORBIDDEN', message: '非公开', detail: {} }, 403)
  await rejects(api.view(doc, FALLBACK), /无权/)
  queue({ ...page, anchorId: NORMAL.anchorId })
  await rejects(api.view(doc, FALLBACK))
  queue(page)
  equal((await api.view(doc, FALLBACK)).anchorId, FALLBACK.anchorId)
  equal(paths[0], '/api/projects/1/previews?revision=7&anchorId=d2-1')
  equal(writes.length, 0)
  queue(snapshot(FALLBACK, NORMAL))
  const current = await port.read(REF)
  const row = current.tables.metadata[0]
  ok(row)
  const receipt = { id: 1, revision: 8, accepted: 1, skipped: 0 }
  queue(receipt)
  equal((await api.batch(current)).skipped, 1)
  queue({ ...receipt, revision: 9 })
  await api.review({ ...current, revision: 8 }, row, 'single')
  equal(writes.length, 2)
  deepStrictEqual(writes[0], {
    requestId: writes[0]?.requestId,
    revision: 7,
    mode: 'batch',
    items: [NORMAL.id],
  })
  deepStrictEqual(writes[1], {
    requestId: writes[1]?.requestId,
    revision: 8,
    mode: 'single',
    items: [FALLBACK.id],
  })
})

test('任务完成仍可读取兜底提示，无自动重试；硬失败只在当前任务开放手动重试', async () => {
  const { api, queue, writes } = fixture()
  const job = {
    id: 31,
    project: 1,
    revision: 4,
    kind: 'tender_package',
    status: 'succeeded',
    progress: 100,
    current: true,
    expired: false,
    step: NOTICE,
  }
  for (const kind of ['tender_package', 'tender_addendum']) {
    queue({ ...job, kind })
    const finished = await api.job(31, 1)
    equal(finished.step, NOTICE)
    deepStrictEqual(controls(finished), { cancel: false, retry: false })
  }
  for (const current of [true, false]) {
    queue({ ...job, current, status: 'failed', progress: 10, step: '任务未完成，请核对权限。' })
    const failed = await api.job(31, 1)
    equal(failed.step, '任务未完成，请核对权限。')
    equal(controls(failed).retry, current)
  }
  equal(writes.length, 0)
})

test('仅兜底允许人工校正，异常双标志服从隔离限制，均不得批确', async () => {
  const { port, queue, api, writes } = fixture()
  const text = '仅本机处理，请对照原文单条复核。'
  const both = { ...FALLBACK, isolated: true, text, original: text }
  queue(snapshot(both))
  const protectedDoc = await port.read(REF)
  const row = protectedDoc.tables.metadata[0]
  ok(row)
  await rejects(api.review(protectedDoc, row, 'single', '人工校正'))
  await rejects(api.batch(protectedDoc))
  equal(writes.length, 0)
  queue(snapshot(FALLBACK))
  const normalDoc = await port.read(REF)
  const current = normalDoc.tables.metadata[0]
  ok(current)
  queue({ id: 1, revision: 8, accepted: 1, skipped: 0 })
  await api.review(normalDoc, current, 'single', '核对后的合成供货要求')
  equal(writes.length, 1)
  deepStrictEqual(writes[0], {
    revision: 7,
    requestId: writes[0]?.requestId,
    items: [current.id],
    mode: 'single',
    edits: { [current.id]: '核对后的合成供货要求' },
  })
})
