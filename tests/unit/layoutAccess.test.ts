// 使用合成版式回执验证附件空引用与分区禁览。直接调用正式排版编排，截获所有请求。
// 只验证读取与调用前拦截，不代替真实服务的私桶授权或水印测试。
import { deepEqual, equal, rejects, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { createApi } from '../../apps/web/src/adapters/http.ts'
import { LAYOUT } from '../../apps/web/src/adapters/layoutSchemas.ts'
import { createMatchPort } from '../../apps/web/src/adapters/matching.ts'
import { createTenderPort } from '../../apps/web/src/adapters/preview.ts'
import { createRender } from '../../apps/web/src/adapters/render.ts'
import { createStorage } from '../../apps/web/src/adapters/uploads.ts'
import { createWritingPort } from '../../apps/web/src/adapters/writing.ts'
import { createInterpret } from '../../apps/web/src/application/interpret.ts'
import { createLayout } from '../../apps/web/src/application/layout.ts'
import { createCatalog } from '../../apps/web/src/application/library.ts'
import { createMatching } from '../../apps/web/src/application/matching.ts'
import { createWriting } from '../../apps/web/src/application/outline.ts'
import { CHECKS, eligible } from '../../apps/web/src/domain/layout.ts'

const COVER = { number: 1, area: 'cover', section: '', asset: null, revision: null, sourcePage: null }
const BODY = { ...COVER, area: 'body', number: 2, section: 's1' }
const EMPTY = { ...COVER, area: 'attachment', number: 3 }
const BOUND = { ...EMPTY, section: 's2', asset: 7, revision: 2, sourcePage: 1 }
const LOCATOR = 'attachments:r-d1-4:5:2:1'
function result(failures: string[]) {
  const passed = !failures.length
  return {
    id: 1,
    revision: 31,
    package: '2',
    states: ['confirmed', 'confirmed', 'confirmed', 'confirmed', 'in_progress', 'locked'],
    status: passed ? 'ready' : 'blocked',
    job: null,
    config: { marginTop: '2.54', fontLabel: '宋体', lineHeight: '1.5', showSealBox: true },
    suggestion: null,
    font: { selected: '宋体', actual: '示例字体', substituted: true, required: [], message: '替代字体' },
    checks: Object.keys(CHECKS).map((key) => ({ key, passed: !failures.includes(key) })),
    proof: {
      proofId: 'a'.repeat(64),
      passed,
      added: 0,
      deleted: 0,
      failures,
      comparisons: [
        {
          section: 's1',
          kind: 'heading',
          row: 0,
          column: 0,
          before: 'b'.repeat(64),
          after: 'b'.repeat(64),
          added: 0,
          deleted: 0,
        },
      ],
    },
    pages: [COVER, BODY, BOUND],
  }
}
function receive() {
  const pages: number[] = []
  const send: typeof fetch = async (path) => {
    const page = Number(new URL(String(path), 'http://127.0.0.1').searchParams.get('page'))
    pages.push(page)
    return Response.json({ id: 1, revision: 31, page, imageBase64: 'iVBORw0KGgo=' })
  }
  const expired = () => {
    throw Error('意外会话失效')
  }
  const tender = createInterpret(createTenderPort(expired, send), createApi(expired, send).project)
  const catalog = createCatalog(createStorage(expired, send))
  const matching = createMatching(createMatchPort(expired, send), tender, catalog)
  const api = createLayout(
    createRender(expired, send),
    createWriting(createWritingPort(expired, send), matching),
  )
  return { api, pages }
}

test('六字段完整空引用仅在附件阻断时接受，不以冻结定位反填来源，有绑定的同组其他页也禁览', async () => {
  const { api, pages } = receive()
  const view = LAYOUT.parse({
    ...result(['attachments', LOCATOR]),
    pages: [COVER, BODY, EMPTY, { ...BOUND, number: 4 }],
  })
  deepEqual(view.pages[2], EMPTY)
  equal(eligible(view), false)
  await api.preview(view, 1)
  await api.preview(view, 2)
  for (const page of [3, 4]) await rejects(api.preview(view, page))
  deepEqual(pages, [1, 2])
})
test('缺字段、半空、混用成功、失败码缺失及检查矛盾均拒绝', () => {
  const blocked = result(['attachments'])
  const withEmpty = { ...blocked, pages: [COVER, BODY, EMPTY] }
  for (const field of Object.keys(EMPTY)) {
    const page = Object.fromEntries(Object.entries(EMPTY).filter(([name]) => name !== field))
    throws(() => LAYOUT.parse({ ...blocked, pages: [COVER, BODY, page] }))
  }
  for (const invalid of [
    { section: 's1' },
    { section: ' ' },
    { asset: 2 },
    { revision: 2 },
    { sourcePage: 2 },
    { section: '', asset: 2, revision: 2, sourcePage: 1 },
  ]) {
    throws(() => LAYOUT.parse({ ...blocked, pages: [COVER, BODY, { ...EMPTY, ...invalid }] }))
  }
  for (const patch of [
    { status: 'ready' },
    { status: 'confirmed' },
    { proof: null },
    { proof: { ...blocked.proof, passed: true } },
    { proof: { ...blocked.proof, failures: [] } },
    { checks: result([]).checks },
    { checks: [] },
    { checks: [...blocked.checks, { key: 'attachments', passed: true }] },
  ])
    throws(() => LAYOUT.parse({ ...withEmpty, ...patch }))
  throws(() => LAYOUT.parse({ ...result([]), pages: [COVER, BODY, EMPTY] }))
})
test('附件检查失败即便所有返回页都有来源，也不向端口发送附件请求，整页缺失不猜页', async () => {
  const { api, pages } = receive()
  const blocked = result(['attachments'])
  const view = LAYOUT.parse(blocked)
  await rejects(api.preview(view, 3))
  const missing = LAYOUT.parse({ ...blocked, pages: [COVER, BODY] })
  await rejects(api.preview(missing, 3))
  deepEqual(pages, [])
})
test('分页或水印失败禁止全部图片，附件失败不能覆盖全局禁览', async () => {
  const { api, pages } = receive()
  for (const failures of [
    ['pagination'],
    ['watermark'],
    ['watermark', 'attachments'],
    ['pagination', 'attachments'],
  ]) {
    const view = LAYOUT.parse(result(failures))
    for (const page of [1, 2, 3]) await rejects(api.preview(view, page))
  }
  deepEqual(pages, [])
})
test('正常版及仅字体阻断时仍按原权限请求带水印页', async () => {
  const { api, pages } = receive()
  for (const failures of [[], ['font']]) {
    const view = LAYOUT.parse(result(failures))
    for (const page of [1, 2, 3]) await api.preview(view, page)
  }
  deepEqual(pages, [1, 2, 3, 1, 2, 3])
})
