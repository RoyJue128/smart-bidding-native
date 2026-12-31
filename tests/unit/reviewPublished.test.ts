// 使用冻结输入 65、发布 66、归档 67 的脱敏关系驱动实际用例及同源适配器。
// 仅注入本机合成响应，不访问真实项目、文件或凭据。
import { deepEqual, equal, rejects } from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { test } from 'node:test'

import { createApi } from '../../apps/web/src/adapters/http.ts'
import { createMatchPort } from '../../apps/web/src/adapters/matching.ts'
import { createTenderPort } from '../../apps/web/src/adapters/preview.ts'
import { createRender } from '../../apps/web/src/adapters/render.ts'
import { createReviewPort } from '../../apps/web/src/adapters/review.ts'
import { createStorage } from '../../apps/web/src/adapters/uploads.ts'
import { createWritingPort } from '../../apps/web/src/adapters/writing.ts'
import { createInterpret } from '../../apps/web/src/application/interpret.ts'
import { createLayout } from '../../apps/web/src/application/layout.ts'
import { createCatalog } from '../../apps/web/src/application/library.ts'
import { createMatching } from '../../apps/web/src/application/matching.ts'
import { createWriting } from '../../apps/web/src/application/outline.ts'
import { createReview, type Report } from '../../apps/web/src/application/review.ts'

const files = { pdf: '%PDF-synthetic', docx: 'PK\u0003\u0004synthetic' }
const mime = {
  pdf: 'application/pdf',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
const path = '/api/projects/12'
const job = {
  id: 33,
  project: 12,
  kind: 'final_export',
  revision: 4,
  status: 'succeeded',
  current: false,
  expired: false,
  step: '完成',
  progress: 100,
}
const issues: Report['issues'] = [
  {
    id: 'i-1',
    title: '已核对',
    rule: 'DIFF',
    kind: 'diff',
    stage: 5,
    state: 'closed',
    risk: 'green',
    section: '',
    row: 0,
    column: 0,
    anchorId: '',
    hint: '',
    finding: '',
    waiver: null,
  },
]
function receipt(revision: number): Report {
  const published = revision > 65
  const formats: Report['formats'] = ['docx', 'pdf']
  const kinds: Report['checks'][number]['kind'][] = [
    'redlines',
    'placeholders',
    'consistency',
    'deferred',
    'diff',
  ]
  return {
    id: 12,
    revision,
    inputRevision: 65,
    package: '2',
    proofId: 'a'.repeat(64),
    review: 30,
    states: [
      'confirmed',
      'confirmed',
      'confirmed',
      'confirmed',
      'confirmed',
      published ? 'confirmed' : 'in_progress',
    ],
    status: published ? 'published' : 'exporting',
    job: published ? null : 33,
    canExport: false,
    brief: '',
    summary: { open: 0, closed: 1, red: 0, legacy: 0 },
    checks: kinds.map((kind) => ({ kind, open: 0, red: 0, closed: kind === 'diff' ? 1 : 0 })),
    issues,
    snapshot: published ? 17 : null,
    formats,
    files: published
      ? formats.map((format) => ({
          format,
          size: files[format].length,
          digest: createHash('sha256').update(files[format]).digest('hex'),
        }))
      : [],
  }
}
function stale() {
  return Response.json({ code: 'STALE_VERSION', message: '版本过期', detail: {} }, { status: 409 })
}
function build(send: typeof fetch) {
  const expired = () => {
    throw Error('unexpected sign out')
  }
  const api = createApi(expired, send)
  const tender = createInterpret(createTenderPort(expired, send), api.project)
  const catalog = createCatalog(createStorage(expired, send))
  const matching = createMatching(createMatchPort(expired, send), tender, catalog)
  const writing = createWriting(createWritingPort(expired, send), matching)
  return createReview(
    createReviewPort(expired, send),
    createLayout(createRender(expired, send), writing),
    api.project,
  )
}
function tables(state: { version: number; lot: string }) {
  const { revision, id, states } = receipt(state.version)
  if (revision === 67)
    return Response.json({ code: 'FORBIDDEN', message: '无权访问', detail: {} }, { status: 403 })
  if (revision !== 65) return stale()
  return Response.json({
    id,
    revision,
    states,
    package: state.lot,
    status: 'ready',
    packages: [{ ref: state.lot, name: '合成包' }],
    job: null,
    tenderCode: '',
    maxBidLimitWan: null,
    tables: { metadata: [], redlines: [], scoring: [], qualification: [], supply: [], templates: [] },
    changes: [],
  })
}
function exportResponse(url: string, unselected: boolean) {
  if (unselected)
    return Response.json({ code: 'EXPORT_CONFLICT', message: '未选该格式', detail: {} }, { status: 409 })
  for (const format of ['docx', 'pdf'] as const) {
    if (url === path + '/exports/17?format=' + format)
      return new Response(files[format], {
        headers: {
          'Content-Type': mime[format],
          'Content-Disposition': 'attachment',
          'Cache-Control': 'no-store',
        },
      })
  }
  return stale()
}
function fixture(version: number) {
  const calls: string[] = []
  const state = {
    version,
    override: {} as Partial<Report>,
    denied: false,
    conflict: false,
    lot: '2',
    unselected: false,
  }
  function response(url: string) {
    const { revision, id, states } = receipt(state.version)
    if (state.denied)
      return Response.json({ code: 'FORBIDDEN', message: '无权访问', detail: {} }, { status: 403 })
    if (url === path || url === path + '/stages/6')
      return Response.json({
        revision,
        id,
        states,
        status: revision === 67 ? 'archived' : 'review',
        title: '合成项目',
        stage: 6,
        deadline: null,
        risks: null,
      })
    if (url === path + '/reviews?revision=' + revision)
      return state.conflict ? stale() : Response.json({ ...receipt(revision), ...state.override })
    if (url === path + '/tables?revision=' + revision) return tables(state)
    if (url === '/api/jobs/33') return Response.json(job)
    return exportResponse(url, state.unselected)
  }
  const api = build(async (url, init) => {
    equal(init?.mode, 'same-origin')
    calls.push(String(url))
    return response(String(url))
  })
  return { api, state, calls }
}
test('直接进入与刷新正式成品只核对当前阶段和报告，按快照下载已核验二进制', async () => {
  for (const version of [66, 67]) {
    const { api, calls } = fixture(version)
    const current = await api.load(12)
    const refreshed = await api.load(12, current.report)
    deepEqual(refreshed.report, receipt(version))
    deepEqual(calls, [
      path + '/stages/6',
      path + '/reviews?revision=' + version,
      path + '/stages/6',
      path + '/reviews?revision=' + version,
    ])
    for (const format of ['pdf', 'docx'] as const)
      equal(await (await api.download(refreshed.report, format)).text(), files[format])
  }
})
test('终审处于 review 仍须核对未发布六表，完成任务后重取当前版本，归档再推进一版', async () => {
  const { api, calls, state } = fixture(65)
  const active = await api.load(12)
  equal(active.report.status, 'exporting')
  equal(calls.includes(path + '/tables?revision=65'), true)
  state.version = 66
  deepEqual(await api.job(active.report), job)
  const done = await api.load(12, active.report)
  equal(done.report.snapshot, 17)
  state.version = 67
  equal((await api.load(12, done.report)).project.status, 'archived')
  deepEqual(
    calls.filter((url) => url.includes('/tables?')),
    [path + '/tables?revision=65'],
  )
})
test('拒绝错包、换版、证明或扫描变化、错配快照与不完整文件，禁止尝试其他版六表', async () => {
  const { api, calls, state } = fixture(66)
  for (const change of [
    { id: 9 },
    { revision: 65 },
    { inputRevision: 64 },
    { package: '3' },
    { proofId: 'b'.repeat(64) },
    { review: 31 },
    { snapshot: null },
    { snapshot: 19 },
    { files: receipt(66).files.map((row) => ({ ...row, digest: 'd'.repeat(64) })) },
    { files: [] },
    { status: 'ready' as const },
  ]) {
    state.override = change
    await rejects(api.load(12, receipt(66)))
  }
  equal(
    calls.some((url) => url.includes('/tables?')),
    false,
  )
  const pending = fixture(65)
  pending.state.lot = 'other'
  await rejects(pending.api.load(12))
})
test('授权拒绝与版本冲突原样传递，不请求其他入口', async () => {
  const { api, calls, state } = fixture(66)
  state.denied = true
  await rejects(api.load(12), /无权/)
  deepEqual(calls, [path + '/stages/6'])
  state.denied = false
  state.conflict = true
  await rejects(api.load(12), /已有更新/)
  deepEqual(calls.slice(1), [path + '/stages/6', path + '/reviews?revision=66'])
})

test('归档后同组织另一已授权会话可读；拒绝跨组织、未选格式和服务端拒绝的下载', async () => {
  const owner = fixture(67)
  const { report } = await owner.api.load(12)
  const peer = fixture(67)
  const copy = await peer.api.load(12)
  deepEqual(copy.report.files, report.files)
  equal(await (await peer.api.download(copy.report, 'pdf')).text(), files.pdf)
  const other = fixture(67)
  other.state.denied = true
  await rejects(other.api.load(12), /无权/)
  await rejects(other.api.download(report, 'docx'), /无权/)
  const single: Report = {
    ...report,
    formats: ['pdf'],
    files: report.files.filter((file) => file.format === 'pdf'),
  }
  const before = peer.calls.length
  await rejects(peer.api.download(single, 'docx'))
  equal(peer.calls.length, before)
  peer.state.unselected = true
  await rejects(peer.api.download(copy.report, 'docx'), /正式成品尚未就绪/)
})
test('同一页发布后拒绝晚到的低版本或换包回执，不把历史状态覆盖到当前清单', async () => {
  const { api, state } = fixture(67)
  const latest = await api.load(12)
  state.version = 66
  await rejects(api.load(12, latest.report))
  state.version = 65
  await rejects(api.load(12, latest.report))
  state.version = 66
  state.override = { package: 'other' }
  await rejects(api.load(12, receipt(65)))
})
