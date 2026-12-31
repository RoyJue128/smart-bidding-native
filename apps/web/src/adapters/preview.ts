// 将同源工作台接口绑定到招标文件、补遗、条款及带水印预览端口。
// 不上传路径或身份，不信任过期任务和错配回执，文件载荷仅存在于当前请求。
import { z } from 'zod'

import { checkTender } from '../domain/interpret.ts'
import type { MainFile, TenderPort } from '../domain/tenders.ts'
import { PublicError, type Receipt } from '../domain/viewState.ts'
import { checked, transport } from './http.ts'
import { ID, JOB, RECEIPT, REQUEST, WRITE } from './jobs.ts'
import { AMOUNT, bindTables, boundPage, TENDER, TOKEN } from './tenderSchemas.ts'
import { encode } from './uploads.ts'

const PROJECTS = '/api/projects'
const TIMEOUT = 60_000
const ACCEPTED = 202
const OPERATION = RECEIPT.extend({ job: ID })
const STAGE = RECEIPT.extend({ stage: z.literal(2) })
const COUNT = z.int().nonnegative()
const REVIEW = RECEIPT.extend({ accepted: COUNT, skipped: COUNT })
const MODES = z.enum(['batch', 'single', 'revoke'])
const NAME = z.string().trim().min(1).max(120)
const RESOLUTION = z.enum(['add', 'replace', 'delete'])
const FILE_JOB = z.enum(['tender_scan', 'tender_package', 'tender_addendum'])
type Read = ReturnType<typeof transport>
function project(id: number) {
  return PROJECTS + '/' + checked(ID, id)
}
function write(ref: Receipt, requestId: string) {
  return checked(WRITE, { requestId, revision: checked(ID, ref.revision) })
}
function next(ref: Receipt) {
  return (value: Receipt) => value.id === ref.id && value.revision === ref.revision + 1
}
function post(body: object, status = 200) {
  return { method: 'POST' as const, status, body, timeout: TIMEOUT }
}
async function upload({ file, tenderCode, maxBidLimitWan }: MainFile) {
  const hint = checkTender(file)
  if (hint) throw new PublicError(hint)
  return {
    ...(tenderCode ? { tenderCode: checked(NAME, tenderCode) } : {}),
    ...(maxBidLimitWan ? { maxBidLimitWan: checked(AMOUNT, maxBidLimitWan) } : {}),
    file: await encode(file),
  }
}

function documents(read: Read): Pick<TenderPort, 'create' | 'attach' | 'select' | 'addendum'> {
  return {
    async create(input, key) {
      const body = {
        requestId: checked(REQUEST, key),
        revision: 0,
        ...(input.title ? { title: checked(NAME, input.title) } : {}),
        ...(input.deadline ? { deadline: checked(z.iso.datetime({ offset: true }), input.deadline) } : {}),
        ...(await upload(input)),
      }
      return read(
        PROJECTS,
        OPERATION.refine((row) => row.revision === 1),
        post(body, ACCEPTED),
      )
    },
    async attach(ref, key) {
      const body = { ...write(ref, key), ...(await upload(ref)) }
      return read(project(ref.id) + '/tender-documents', OPERATION.refine(next(ref)), post(body, ACCEPTED))
    },
    async select(ref, key) {
      const body = { ...write(ref, key), package: checked(TOKEN, ref.package) }
      return read(project(ref.id) + '/packages', OPERATION.refine(next(ref)), post(body, ACCEPTED))
    },
    async addendum(ref, key) {
      const body = { ...write(ref, key), ...(await upload({ file: ref.file })) }
      // 同内容补遗只回原任务号。不得用旧回执回退工作台版本。
      const ack = OPERATION.refine((row) => row.id === ref.id && row.revision <= ref.revision + 1)
      return read(project(ref.id) + '/addenda', ack, post(body, ACCEPTED))
    },
  }
}

function revisions(read: Read): Pick<TenderPort, 'confirm' | 'resolve' | 'advance'> {
  return {
    async confirm(ref, key) {
      const mode = checked(MODES, ref.mode)
      const items = checked(z.array(TOKEN).min(1), ref.items)
      const body = {
        ...write(ref, key),
        mode,
        items,
        ...(ref.edits ? { edits: checked(z.record(TOKEN, TOKEN), ref.edits) } : {}),
      }
      const ack = REVIEW.refine(
        (row) =>
          row.id === ref.id &&
          row.accepted + row.skipped === items.length &&
          row.revision === ref.revision + (row.accepted ? 1 : 0),
      )
      return read(project(ref.id) + '/clause-confirmations', ack, post(body))
    },
    async resolve(ref, key) {
      const action = checked(RESOLUTION, ref.action)
      const body = {
        ...write(ref, key),
        anchorId: checked(TOKEN, ref.anchorId),
        action,
        ...(action === 'add' ? {} : { target: checked(TOKEN, ref.target) }),
      }
      return read(project(ref.id) + '/addendum-resolutions', RECEIPT.refine(next(ref)), post(body))
    },
    async advance(ref, key) {
      return read(
        project(ref.id) + '/stages/1/confirmations',
        STAGE.refine(next(ref)),
        post({ ...write(ref, key), confirmed: true }),
      )
    },
  }
}

/** 输入会话失效回调和传输，返回招标端口。协议异常、越权和版本冲突均转为脱敏提示。 */
export function createTenderPort(expired: () => void, send: typeof fetch = fetch): TenderPort {
  const read = transport(send, expired)
  return {
    ...documents(read),
    ...revisions(read),
    async read(ref) {
      const path = project(ref.id) + '/tables?revision=' + checked(ID, ref.revision)
      return bindTables(ref, await read(path, TENDER))
    },
    async job(id, owner) {
      const expected = JOB.refine(
        (row) => row.id === id && row.project === owner && FILE_JOB.safeParse(row.kind).success,
      )
      return read('/api/jobs/' + checked(ID, id), expected)
    },
    async preview(ref, clause) {
      if (!clause.page || !clause.bbox) throw new PublicError('此处尚无可靠定位，请先核对原文来源。')
      const query = new URLSearchParams({
        revision: String(checked(ID, ref.revision)),
        anchorId: checked(TOKEN, clause.anchorId),
      })
      return read(project(ref.id) + '/previews?' + query, boundPage(ref, clause))
    },
  }
}
