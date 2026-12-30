// 终审读写固定到当前同源项目。写入只组装协议允许的字段，不传身份、实体或外部地址。
// 正式文件按清单验收后才交给下载入口，拒绝草稿替代和格式混用。
import { z } from 'zod'

import type { FinalFile, ReviewPort } from '../domain/reviewReport.ts'
import { PublicError, type Receipt } from '../domain/viewState.ts'
import { checked, exchange, transport } from './http.ts'
import { ID, JOB, RECEIPT, WRITE } from './jobs.ts'
import { HASH } from './matchSchemas.ts'
import { ARCHIVE, FORMAT, FORMATS_BODY, REPORT, WAIVER_REASON } from './reviewSchemas.ts'

const MIME = {
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  pdf: 'application/pdf',
}
const MAGIC = { docx: 'PK\u0003\u0004', pdf: '%PDF-' }
const ACCEPTED = 202
const FINAL = WRITE.extend({ confirmed: z.literal(true) })
const ACTIVE = FINAL.extend({ review: ID })
const WAIVE = ACTIVE.extend({
  issue: z.string().min(1),
  reason: z.string().trim().pipe(WAIVER_REASON),
})
const QUEUE = RECEIPT.extend({ job: ID })
const STOP = FINAL.extend({ mode: z.literal('abandoned') })
const SUBMIT = FINAL.extend({ mode: z.literal('submitted'), snapshot: ID })

function path(id: number) {
  return '/api/projects/' + checked(ID, id)
}
function matches(ref: Receipt, delta = 0) {
  return (result: Receipt) => result.id === ref.id && result.revision === ref.revision + delta
}
function post(body: object, status = 200) {
  return { method: 'POST' as const, status, body }
}
async function verify(response: Response, { format, size, digest }: FinalFile) {
  const error = new PublicError('成品校验失败，已停止下载。请刷新终审后重试。')
  if (response.headers.get('content-type')?.split(';')[0] !== MIME[format]) throw error
  if (!/^attachment(?:;|$)/i.test(response.headers.get('content-disposition') ?? '')) throw error
  if (!response.headers.get('cache-control')?.includes('no-store')) throw error
  const file = await response.blob()
  if (file.size !== size || (await file.slice(0, MAGIC[format].length).text()) !== MAGIC[format])
    throw error
  const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  const hex = Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, '0')).join('')
  if (hex !== digest) throw error
  return file
}
function writes(
  read: ReturnType<typeof transport>,
): Pick<ReviewPort, 'scan' | 'waive' | 'publish' | 'archive'> {
  return {
    async scan(ref, requestId) {
      const { revision, proofId } = ref
      const body = checked(WRITE.extend({ proofId: HASH }), { revision, proofId, requestId })
      return read(path(ref.id) + '/reviews', QUEUE.refine(matches(ref)), post(body, ACCEPTED))
    },
    async waive(ref, requestId) {
      const { revision, review, issue, reason, confirmed } = ref
      const body = checked(WAIVE, { revision, review, issue, reason, confirmed, requestId })
      const receipt = RECEIPT.extend({ review: ID, decision: ID })
        .refine(matches(ref))
        .refine((item) => item.review === review)
      return read(path(ref.id) + '/waivers', receipt, post(body))
    },
    async publish(ref, requestId) {
      const { revision, review, formats, confirmed } = ref
      const body = checked(ACTIVE.extend({ formats: FORMATS_BODY }), {
        revision,
        review,
        formats,
        confirmed,
        requestId,
      })
      const receipt = QUEUE.refine(matches(ref)).refine((result) => result.job !== review)
      return read(path(ref.id) + '/exports', receipt, post(body, ACCEPTED))
    },
    async archive(ref, requestId) {
      const { revision, mode, confirmed } = ref
      const input = { revision, mode, confirmed, requestId }
      const body =
        mode === 'submitted' ? checked(SUBMIT, { ...input, snapshot: ref.snapshot }) : checked(STOP, input)
      const receipt = ARCHIVE.refine(matches(ref, 1)).refine(
        (item) => item.mode === mode && (ref.mode === 'abandoned' || item.snapshot === ref.snapshot),
      )
      return read(path(ref.id) + '/archives', receipt, post(body))
    },
  }
}
/** 输入登录失效回调与受限传输，返回终审端口。错版、越权、任务和文件校验异常抛公开提示。 */
export function createReviewPort(expired: () => void, send: typeof fetch = fetch): ReviewPort {
  const read = transport(send, expired)
  const receive = exchange(send, expired)
  return {
    ...writes(read),
    async current(ref) {
      const url = path(ref.id) + '/reviews?revision=' + checked(ID, ref.revision)
      return read(url, REPORT.refine(matches(ref)))
    },
    async job(id, project, kind) {
      const row = JOB.refine((item) => item.id === id && item.project === project && item.kind === kind)
      return read('/api/jobs/' + checked(ID, id), row)
    },
    async download(id, snapshot, file) {
      const url = path(id) + '/exports/' + checked(ID, snapshot) + '?format=' + checked(FORMAT, file.format)
      return receive(url, undefined, (response) => verify(response, file))
    },
  }
}
