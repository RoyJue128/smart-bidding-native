// 逐次注入隔离传输，覆盖两库读写、版本绑定、确认和不可展示内容。
// 不持有会话，不启动外部连接，示例只含合成代号。
import { deepStrictEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createStorage } from '../../apps/web/src/adapters/uploads.ts'
import { createCatalog, resolveHit } from '../../apps/web/src/application/library.ts'
import { parseRules } from '../../apps/web/src/domain/rules.ts'
const RULES = {
  revision: 0,
  certWarnDays: 60,
  starSymbols: ['*', '★', '▲'],
  limitWarnPct: '95',
  requiredContractPages: ['stamp', 'date', 'scope'],
}
const FIELD = { name: 'code', value: 'CERT-01', confidence: '84.99', low: true, page: 1 }
const DOC = { id: 1, revision: 3, title: '示例', pages: 2, job: 5 }
const ASSET = {
  ...DOC,
  category: 'qualification',
  risk: 'review',
  expiry: 'valid',
  status: 'pending_review',
  missing: [],
  fields: [
    FIELD,
    { name: 'issuer', value: '示例机构', confidence: '85.00', page: 1, low: false },
    { name: 'expires', value: '2030-01-01', confidence: '95', page: 2, low: false },
  ],
}
const BID = {
  ...DOC,
  status: 'ready',
  source: 'system_archive',
  outcome: 'won',
  sanitized: true,
  bidCode: 'B-01',
  submittedAt: '2030-01-01',
  blocks: [{ chapter: '第一章', text: '【项目名称】', page: 1 }],
}
const FILE = new File(['PDF'], 'a.pdf', { type: 'application/pdf' })
const IMAGE = { id: 1, revision: 3, page: 2, imageBase64: 'iVBORw0KGgo=' }
const ADDRESS = { id: 1, revision: 3 }
function fixture() {
  const calls: { path: string; body: Record<string, unknown>; method: string }[] = []
  const replies: Response[] = []
  const send: typeof fetch = async (url, options) => {
    equal(options?.mode, 'same-origin')
    equal(options?.credentials, 'same-origin')
    equal(options?.redirect, 'error')
    equal(options?.cache, 'no-store')
    calls.push({
      path: String(url),
      method: options?.method ?? 'GET',
      body: JSON.parse(String(options?.body ?? '{}')),
    })
    const response = replies.shift()
    if (!response) throw new Error('未返回')
    return response
  }
  const queue = (body: unknown, status = 200) => replies.push(Response.json(body, { status }))
  const api = createStorage(() => {
    throw new Error('失效')
  }, send)
  return { catalog: createCatalog(api), api, calls, queue }
}

test('水印与对象版本和页码一致，错页、错版、额外地址和异常图片均拒绝', async () => {
  const { catalog, calls, queue } = fixture()
  const read = () => catalog.preview('library', DOC, 2)
  queue(IMAGE)
  equal((await read()).page, 2)
  equal(calls[0]?.path, '/api/knowledge-assets/1/previews?revision=3&page=2')
  for (const mismatch of [
    { page: 1 },
    { id: 2 },
    { revision: 2 },
    { url: '/file' },
    { imageBase64: 'YWJj' },
  ]) {
    queue({ ...IMAGE, ...mismatch })
    await rejects(read())
  }
  await rejects(catalog.preview('history', DOC, 3))
  equal(calls.length, 6)
})

test('OCR 全字段提交不夹带图像与置信度，错字段、未确认和版本错配拒绝', async () => {
  const { catalog, calls, queue } = fixture()
  queue(ASSET)
  const doc = await catalog.asset(ADDRESS)
  equal(doc.fields[0]?.label, '84.99%')
  equal(doc.fields[1]?.warn, false)
  const values = { code: 'CERT-02', issuer: '示例机构', expires: '2030-01-02' }
  await rejects(catalog.review(doc, { code: 'CERT-02' }, true))
  await rejects(catalog.review(doc, values, false))
  equal(calls.length, 1)
  queue({ id: 1, revision: 4, job: 9 }, 202)
  await catalog.review(doc, values, true)
  const call = calls.at(-1)
  equal(call?.method, 'PATCH')
  deepStrictEqual(call?.body, {
    requestId: call?.body.requestId,
    revision: 3,
    confirmed: true,
    fields: values,
  })
  queue({ ...ASSET, revision: 2 })
  await rejects(catalog.asset(ADDRESS))
})

test('同名文件内容变化不得重用上次请求号，网络失败重试仅提交本轮原件', async () => {
  const { catalog, calls, queue } = fixture()
  const form = { kind: 'library', file: FILE, title: '证件', category: '企业信息与证照' } as const
  await rejects(catalog.upload(form))
  await rejects(catalog.upload(form))
  const updated = new File(['XYZ'], 'a.pdf', { type: 'application/pdf' })
  queue({ id: 1, revision: 1, job: 2 }, 202)
  await catalog.upload({ ...form, file: updated })
  equal(calls[0]?.body.requestId, calls[1]?.body.requestId)
  equal(calls[2]?.body.requestId !== calls[1]?.body.requestId, true)
  deepStrictEqual(calls[2]?.body.file, { name: 'a.pdf', mime: 'application/pdf', contentBase64: 'WFla' })
  equal(calls[2]?.body.category, 'company')
})

test('替换与删除必须二次确认，删除带当前版本，拒绝错误回执', async () => {
  const { catalog, queue, calls } = fixture()
  queue(ASSET)
  const target = await catalog.asset(ADDRESS)
  const form = {
    kind: 'library',
    file: FILE,
    title: '更新证件',
    category: target.category,
    replace: target,
  } as const
  await rejects(catalog.upload(form, false))
  await rejects(catalog.remove('library', target, false))
  equal(calls.length, 1)
  queue({ id: 1, revision: 4, job: 9 }, 202)
  await catalog.upload(form, true)
  equal(calls[1]?.body.replaceId, 1)
  equal(calls[1]?.body.confirmed, true)
  equal(calls[1]?.body.revision, 3)
  queue({ id: 2, revision: 4 })
  await rejects(catalog.remove('library', target, true))
  equal(calls[2]?.method, 'DELETE')
  equal(calls[2]?.body.confirmed, true)
  equal(calls[2]?.body.revision, 3)
})

test('历史上传不传来源，未清洗或未就绪只显示摘要，结果更新校验版本与任务', async () => {
  const { catalog, queue, calls } = fixture()
  queue({ id: 1, revision: 1, job: 1 }, 202)
  await catalog.upload({
    kind: 'history',
    title: '合成成品',
    file: FILE,
    outcome: 'submitted',
    bidCode: 'B-01',
    submittedAt: '2030-01-01',
  })
  equal(Object.hasOwn(calls[0]?.body ?? {}, 'source'), false)
  for (const change of [{ status: 'indexing' }, { sanitized: false }]) {
    queue({ ...BID, ...change })
    deepStrictEqual((await catalog.bid(ADDRESS)).blocks, [])
  }
  queue(BID)
  const bid = await catalog.bid(ADDRESS)
  equal(bid.blocks.length, 1)
  queue({ id: 1, revision: 4, job: 6 }, 202)
  await catalog.outcome(bid, 'lost')
  equal(calls.at(-1)?.body.outcome, 'lost')
  equal(calls.at(-1)?.body.confirmed, true)
})

test('保存规则传十进制字符串和服务端版本，拒绝丢失重算回执', async () => {
  const { catalog, queue, calls } = fixture()
  const rules = parseRules(RULES)
  queue({ revision: 1 })
  await catalog.saveRules(rules)
  equal(calls[0]?.path, '/api/settings/rules')
  equal(calls[0]?.method, 'PUT')
  deepStrictEqual(calls[0]?.body, { ...RULES, requestId: calls[0]?.body.requestId })
  queue({ revision: 4 })
  await rejects(catalog.saveRules(rules))
})

test('检索须重验来源、当前版本、清洗与复核结论，未就绪或来源失效不呈现正文', async () => {
  const { catalog, queue, calls } = fixture()
  queue(BID)
  const bid = await catalog.bid(ADDRESS)
  queue(ASSET)
  const asset = await catalog.asset(ADDRESS)
  const item = { ...ADDRESS, kind: 'history' as const, text: '【项目名称】', page: 1 }
  queue([item])
  deepStrictEqual(await catalog.search('history', '方案'), [item])
  equal(calls.at(-1)?.path, '/api/retrievals?keyword=%E6%96%B9%E6%A1%88&kind=history&limit=10')
  queue([item])
  await rejects(catalog.search('library', '方案'))
  deepStrictEqual(resolveHit([bid], item), { doc: bid, page: 1 })
  for (const change of [{ id: 2 }, { revision: 4 }, { page: 3 }, { kind: 'asset' as const }])
    equal(resolveHit([bid], { ...item, ...change }), undefined)
  equal(resolveHit([{ ...bid, clean: false }], item), undefined)
  equal(resolveHit([{ ...bid, status: 'indexing' }], item), undefined)
  const hit = { ...item, kind: 'asset' as const }
  equal(resolveHit([asset], hit), undefined)
  equal(resolveHit([{ ...asset, status: 'ready' }], hit), undefined)
  equal(resolveHit([], item), undefined)
})

test('两库任务续读核验项目为空和任务编号，不接受项目任务或串号', async () => {
  const { catalog, queue, calls } = fixture()
  const job = {
    id: 23,
    revision: 2,
    kind: 'asset_parse',
    project: null,
    status: 'failed',
    progress: 30,
    step: '解析',
    expired: false,
    current: true,
  }
  queue(job)
  deepStrictEqual(await catalog.job(23), job)
  equal(calls[0]?.path, '/api/jobs/23')
  for (const change of [{ project: 1 }, { id: 24 }, { progress: 101 }]) {
    queue({ ...job, ...change })
    await rejects(catalog.job(23))
  }
})
