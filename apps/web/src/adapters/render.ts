// 只请求同源项目的本版排版、任务、授权页图和内部水印草稿。
// 逐项验证版本与回执，不访问制品地址，不向接口传入正文、报价金额或字体实测。
import { z } from 'zod'

import type { LayoutPort } from '../domain/layout.ts'
import { PublicError, type Receipt } from '../domain/viewState.ts'
import { checked, exchange, transport } from './http.ts'
import { ID, JOB, RECEIPT, WRITE } from './jobs.ts'
import { CONFIG, LAYOUT } from './layoutSchemas.ts'
import { HASH } from './matchSchemas.ts'

const DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
const FILE_TIMEOUT = 60000
const ACCEPTED = 202
const RENDER = WRITE.extend({ config: CONFIG, source: z.enum(['manual', 'suggestion']) })
const CONFIRM = WRITE.extend({ confirmed: z.literal(true) })
const PREVIEW = RECEIPT.extend({ page: ID, imageBase64: z.base64().startsWith('iVBORw0KGgo') })
function path(ref: Receipt) {
  return '/api/projects/' + checked(ID, ref.id)
}
function query(ref: Receipt) {
  return '?revision=' + checked(ID, ref.revision)
}
function matches(ref: Receipt, delta = 0) {
  return (row: Receipt) => ref.id === row.id && ref.revision + delta === row.revision
}
function post(body: object, status = 200) {
  return { method: 'POST' as const, body, status }
}
async function draft(response: Response) {
  const invalid = '草稿文件无效，请核对版次后重试。'
  if (response.headers.get('content-type')?.split(';')[0] !== DOCX) throw new PublicError(invalid)
  const file = await response.blob()
  if ((await file.slice(0, 4).text()) !== 'PK\u0003\u0004') throw new PublicError(invalid)
  return file
}
/** 输入会话失效回调及同源传输，返回排版端口。参数越界、任务错配或文件类型异常抛公开提示。 */
export function createRender(expired: () => void, send: typeof fetch = fetch): LayoutPort {
  const read = transport(send, expired)
  const receive = exchange(send, expired)
  return {
    current: async (ref) => read(path(ref) + '/layouts' + query(ref), LAYOUT.refine(matches(ref))),
    async render(ref, requestId) {
      const { config, source, revision } = ref
      const body = checked(RENDER, { config, source, revision, requestId })
      const queued = RECEIPT.extend({ job: ID }).refine(matches(ref, 1))
      return read(path(ref) + '/layouts', queued, post(body, ACCEPTED))
    },
    async ignore(ref, requestId) {
      const body = checked(WRITE, { requestId, revision: ref.revision })
      const ignored = RECEIPT.extend({ ignored: z.literal(true) }).refine(matches(ref))
      return read(path(ref) + '/layout-suggestions/ignore', ignored, post(body))
    },
    async job(id, project) {
      const schema = JOB.refine(
        (row) => row.id === id && row.project === project && row.kind === 'layout_render',
      )
      return read('/api/jobs/' + checked(ID, id), schema)
    },
    async preview(ref, page) {
      const schema = PREVIEW.refine(matches(ref)).refine((row) => row.page === page)
      const url = path(ref) + '/layout-previews' + query(ref) + '&page=' + checked(ID, page)
      return (await read(url, schema)).imageBase64
    },
    async draft(ref, requestId) {
      const { revision, proofId, confirmed } = ref
      const body = checked(CONFIRM.extend({ proofId: HASH }), { revision, proofId, confirmed, requestId })
      return receive(path(ref) + '/draft-exports', { ...post(body), timeout: FILE_TIMEOUT }, draft)
    },
    async advance(ref, requestId) {
      const body = checked(CONFIRM, { requestId, revision: ref.revision, confirmed: ref.confirmed })
      const schema = RECEIPT.extend({ stage: z.literal(6) }).refine(matches(ref, 1))
      return read(path(ref) + '/stages/5/confirmations', schema, post(body))
    },
  }
}
