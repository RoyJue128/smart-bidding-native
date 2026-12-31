// 使用脱敏的同源收发器验证大纲、章节和回退白名单。
// 只校验前端的授权绑定和版本判定，不把合成回执当成服务端实测。
import { deepEqual, equal, rejects } from 'node:assert/strict'
import { test } from 'node:test'

import { createWritingPort } from '../../apps/web/src/adapters/writing.ts'
import { canAdvance, coveragePreview } from '../../apps/web/src/application/outline.ts'
import { canFinish, pendingText, sectionActions } from '../../apps/web/src/application/sections.ts'
import type { Book, Chapter, Outline, Section } from '../../apps/web/src/domain/writing.ts'

const KEY = '00000000-0000-4000-8000-000000000005'
const PROJECT = { id: 1, revision: 12 }
const CURRENT = { ...PROJECT, section: 'n-01', version: 2 }
const ROOT: Chapter = {
  id: 'r-d1-2',
  parent: '',
  title: '方案',
  scores: [],
  assets: [],
  anchor: 'd1-2',
  mode: 'text',
  mandatory: true,
}
const NODE: Chapter = {
  ...ROOT,
  id: 'n-01',
  parent: ROOT.id,
  mandatory: false,
  scores: ['d1-1'],
  title: '响应',
  anchor: '',
}
const ROW: Section = {
  ...NODE,
  version: 2,
  human: '  原文\n',
  draft: '建议\n【待补充：核对期限】',
  hints: ['期限冲突，请核对。'],
  confirmed: false,
  placeholders: [],
  fields: [],
  history: [],
}
const OUTLINE: Outline = {
  ...PROJECT,
  package: '2',
  states: ['confirmed', 'confirmed', 'in_progress', 'locked', 'locked', 'locked'],
  status: 'ready',
  job: null,
  nodes: [ROOT, NODE],
  scores: [{ anchorId: 'd1-1', title: '评分项' }],
  assets: [],
  coverage: {
    total: 1,
    covered: 1,
    percent: '100.00',
    missing: [],
    emptyTitles: [],
    mandatoryMissing: [],
    ready: true,
  },
}
const BOOK: Book = {
  ...PROJECT,
  package: '2',
  status: 'ready',
  job: null,
  states: ['confirmed', 'confirmed', 'confirmed', 'in_progress', 'locked', 'locked'],
  sections: [ROW],
  totalWan: '1.20',
  rmbUpper: '人民币壹万贰仟元整',
}
const VERSION = { version: 1, text: '既有内容', digest: 'a'.repeat(64) }
function endpoint(value: unknown, status = 200) {
  const calls: { url: string; body: Record<string, unknown>; options: RequestInit }[] = []
  const port = createWritingPort(
    () => {
      throw Error('意外失效')
    },
    async (url, options = {}) => {
      calls.push({ url: String(url), body: JSON.parse(String(options.body ?? '{}')), options })
      return Response.json(value, { status })
    },
  )
  return { port, calls, app: sectionActions(port) }
}
test('只有服务端就绪且实际评分项、必答与标题都齐全才可推进', async () => {
  const { port, calls } = endpoint(OUTLINE)
  const outline = await port.outline(PROJECT)
  equal(calls[0]?.url, '/api/projects/1/outlines/1?revision=12')
  equal(canAdvance(outline), true)
  for (const change of [
    { mandatoryMissing: ['r-d1-2'] },
    { missing: ['d1-1'] },
    { emptyTitles: ['n-01'] },
    { ready: false },
    { percent: '99.99' },
  ])
    equal(canAdvance({ ...outline, coverage: { ...outline.coverage, ...change } }), false)
  equal(canAdvance({ ...outline, scores: [] }), false)
  equal(canAdvance({ ...outline, nodes: [ROOT, { ...NODE, scores: [] }] }), false)
  equal(canAdvance({ ...outline, nodes: [ROOT, { ...NODE, title: ' ' }] }), false)
  equal(canAdvance({ ...outline, status: 'stale' }), false)
})
test('草稿任务不携人工内容，处理中的章保留正文且禁止确认', async () => {
  const { port, calls } = endpoint({ id: 1, revision: 13, job: 31 }, 202)
  await port.draft(CURRENT, KEY)
  const call = calls[0]
  equal(call?.url, '/api/projects/1/sections/n-01/drafts')
  equal(call?.options.credentials, 'same-origin')
  equal(call?.options.mode, 'same-origin')
  equal(call?.options.redirect, 'error')
  deepEqual(call?.body, { revision: 12, requestId: KEY, version: 2 })
  const pending = await endpoint({ ...BOOK, status: 'processing', job: 31 }).port.sections(PROJECT)
  equal(pending.sections[0]?.human, ROW.human)
  equal(canFinish(pending), false)
  equal(canFinish(BOOK), false)
  equal(canFinish({ ...BOOK, sections: [] }), false)
  equal(canFinish({ ...BOOK, sections: [{ ...ROW, confirmed: true }] }), true)
})
test('只接受本章本项目的版本、顺序与任务归属', async () => {
  const valid = { id: 'n-01', revision: 12, versions: [VERSION] }
  const { port, calls } = endpoint(valid)
  deepEqual(await port.versions(CURRENT), valid)
  equal(calls[0]?.url, '/api/projects/1/sections/n-01/versions?revision=12')
  for (const change of [
    { id: 'other' },
    { revision: 13 },
    { versions: [VERSION, VERSION] },
    { url: '非法字段' },
  ])
    await rejects(endpoint({ ...valid, ...change }).port.versions(CURRENT))
  const job = {
    id: 5,
    project: 1,
    kind: 'chapter_draft',
    status: 'queued',
    revision: 1,
    step: '排队中',
    progress: 0,
    expired: false,
    current: true,
  }
  const queue = endpoint(job).port
  await rejects(queue.job(5, 2, 'chapter_draft'))
  await rejects(queue.job(5, 1, 'outline_plan'))
  equal((await queue.job(5, 1, 'chapter_draft')).id, 5)
  await rejects(port.versions({ ...CURRENT, section: '../其他' }))
  equal(calls.length, 1)
})
test('逐段追加与整篇替换分开，未选、越界和未确认替换不能送出', async () => {
  const { app, calls } = endpoint({ id: 1, revision: 13, version: 3 })
  await rejects(app.adopt(BOOK, ROW, 0, false, false))
  await rejects(app.adopt(BOOK, ROW, 3, false, false))
  await rejects(app.adopt(BOOK, ROW, 1, true, false))
  equal(calls.length, 0)
  await app.adopt(BOOK, ROW, 2, false, false)
  await app.adopt(BOOK, ROW, 1, true, true)
  equal(calls[0]?.body.action, 'append')
  equal(calls[0]?.body.paragraph, 2)
  equal(calls[0]?.body.text, undefined)
  equal(calls[0]?.body.confirmed, undefined)
  equal(calls[1]?.body.action, 'replace')
  equal(calls[1]?.body.confirmed, true)
})
test('正文保留人工空白，拒绝旧版与静默覆盖。409 不回显服务端内容或改写输入', async () => {
  const local = pendingText(BOOK, ROW, '  手改\n')
  const { app, calls } = endpoint({ id: 1, revision: 13, version: 3 })
  await rejects(app.save(BOOK, ROW, local, false))
  await rejects(app.save({ ...BOOK, revision: 13 }, ROW, local, true))
  equal(calls.length, 0)
  const stale = endpoint({ code: 'STALE_VERSION', message: '未知内部内容', detail: {} }, 409)
  await rejects(stale.app.save(BOOK, ROW, local, true), /项目已有更新，请刷新后核对改动。/)
  equal(local.text, '  手改\n')
  await app.save(BOOK, ROW, local, true)
  equal(calls[0]?.options.method, 'PUT')
  equal(calls[0]?.body.text, local.text)
  equal(calls[0]?.body.draft, undefined)
})
test('范本和固定表禁止手改、生成和回退，逐章确认不增加正文版本', async () => {
  const { app, calls } = endpoint({ id: 1, revision: 13, version: 2 })
  for (const mode of ['template', 'opening', 'details', 'business', 'technical', 'key'] as const) {
    const row = { ...ROW, mode }
    const book = { ...BOOK, sections: [row] }
    await rejects(app.draft(book, row))
    await rejects(app.save(book, row, pendingText(book, row, '手写金额'), true))
    await rejects(app.restore(book, row, VERSION, true))
    equal((await app.confirm(book, row)).version, 2)
  }
  equal(calls.length, 6)
})
test('回退只送源版本号并追加新版本，拒绝当前版、未确认或错版回执', async () => {
  const { app, calls } = endpoint({ id: 1, revision: 13, version: 3 })
  await rejects(app.restore(BOOK, ROW, VERSION, false))
  await rejects(app.restore(BOOK, ROW, { ...VERSION, version: 2 }, true))
  equal(calls.length, 0)
  equal((await app.restore(BOOK, ROW, VERSION, true)).version, 3)
  equal(calls[0]?.url, '/api/projects/1/sections/n-01/restorations')
  deepEqual(calls[0]?.body, {
    requestId: calls[0]?.body.requestId,
    revision: 12,
    version: 2,
    sourceVersion: 1,
    confirmed: true,
  })
  for (const ack of [
    { id: 1, revision: 13, version: 1 },
    { id: 1, revision: 12, version: 3 },
    { id: 2, revision: 13, version: 3 },
  ])
    await rejects(endpoint(ack).app.restore(BOOK, ROW, VERSION, true))
})

test('推进只接受相邻阶段回执，待复核不代表跳过前置确认', async () => {
  const request = { ...PROJECT, stage: 3 as const }
  const { port, calls } = endpoint({ id: 1, revision: 13, stage: 4 })
  equal((await port.advance(request, KEY)).stage, 4)
  equal(calls[0]?.url, '/api/projects/1/stages/3/confirmations')
  deepEqual(calls[0]?.body, { requestId: KEY, revision: 12, confirmed: true })
  await rejects(endpoint({ id: 1, revision: 13, stage: 5 }).port.advance(request, KEY))
  const denied = endpoint({ code: 'STAGE_CONFLICT', message: '未知内部信息', detail: {} }, 409)
  await rejects(denied.port.advance({ ...PROJECT, stage: 4 }, KEY), /当前阶段尚未开放，请先完成前置步骤。/)
})
test('发布中缺少任务、项目错版、跨页额外字段及浮点金额不进入正文', async () => {
  for (const fields of [
    { revision: 11 },
    { status: 'processing', job: null },
    { totalWan: 1.2 },
    { sections: [{ ...ROW, url: '未授权' }] },
  ])
    await rejects(endpoint({ ...BOOK, ...fields }).port.sections(PROJECT))
  const states: Book['states'] = [
    'confirmed',
    'confirmed',
    'confirmed',
    'in_progress',
    'needs_review',
    'needs_review',
  ]
  const view = await endpoint({ ...BOOK, states }).port.sections(PROJECT)
  deepEqual(view.states, states)
  equal(canFinish(view), false)
})

test('缺少本包映射时即使旧摘要报满也明确指出漏项', () => {
  const preview = coveragePreview(OUTLINE, [ROOT, { ...NODE, scores: [] }], false)
  deepEqual([...preview.missing], ['d1-1'])
  equal(preview.summary, '待核对')
  equal(preview.valid, false)
  equal(preview.count, 0)
})
