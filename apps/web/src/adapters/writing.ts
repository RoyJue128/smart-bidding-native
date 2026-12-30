// 只向当前项目的同源大纲和章节端口发送白名单参数，核对版本及回执。
// 不允许草稿入口提交正文，不把历史版本内容当作回退指令。
import { z } from 'zod'

import type { Receipt } from '../domain/viewState.ts'
import type { ChapterRef, WritingPort } from '../domain/writing.ts'
import { checked, transport } from './http.ts'
import { ID, JOB, RECEIPT, WRITE } from './jobs.ts'
import { VERSION } from './matchSchemas.ts'
import { BOOK, COVERAGE, EDIT, HISTORY, KEY, NODES, OUTLINE } from './writingSchemas.ts'

const ACCEPTED = 202
const QUEUED = RECEIPT.extend({ job: ID })
const OUTLINES = '/outlines/1'
const SECTIONS = '/sections'
const UPDATED = RECEIPT.extend({ coverage: COVERAGE })
const STAGE = z.union([z.literal(3), z.literal(4)])
const ADVANCED = RECEIPT.extend({ stage: z.union([z.literal(4), z.literal(5)]) })
type Read = ReturnType<typeof transport>
function path(ref: Pick<Receipt, 'id'>) {
  return '/api/projects/' + checked(ID, ref.id)
}
function chapter(ref: Pick<ChapterRef, 'id' | 'section'>) {
  return path(ref) + SECTIONS + '/' + checked(KEY, ref.section)
}
function query(ref: Receipt) {
  return '?revision=' + checked(ID, ref.revision)
}
function current(ref: Receipt, delta = 0) {
  return (row: Receipt) => row.id === ref.id && row.revision === ref.revision + delta
}
function write(ref: Receipt, requestId: string) {
  return checked(WRITE, { revision: checked(ID, ref.revision), requestId })
}
function body(ref: ChapterRef, key: string) {
  return { ...write(ref, key), version: checked(VERSION, ref.version) }
}
function saved(ref: ChapterRef, delta = 1) {
  return RECEIPT.extend({ version: VERSION })
    .refine(current(ref, 1))
    .refine((row) => row.version === ref.version + delta)
}
function post(body: object, status = 200) {
  return { method: 'POST' as const, body, status }
}
function chapters(
  read: Read,
): Pick<WritingPort, 'sections' | 'draft' | 'versions' | 'save' | 'restore' | 'confirm'> {
  return {
    async sections(ref) {
      return read(path(ref) + SECTIONS + query(ref), BOOK.refine(current(ref)))
    },
    async draft(ref, key) {
      return read(chapter(ref) + '/drafts', QUEUED.refine(current(ref, 1)), post(body(ref, key), ACCEPTED))
    },
    async versions(ref) {
      const schema = HISTORY.refine((row) => row.id === ref.section && row.revision === ref.revision)
      return read(chapter(ref) + '/versions' + query(ref), schema)
    },
    async save(ref, key) {
      const { id, section, ...edit } = ref
      const value = checked(EDIT, { ...edit, requestId: key })
      return read(chapter({ id, section }), saved(ref), { method: 'PUT', body: value })
    },
    async confirm(ref, key) {
      return read(
        chapter(ref) + '/confirmations',
        saved(ref, 0),
        post({ ...body(ref, key), confirmed: true }),
      )
    },
    async restore(ref, key) {
      const sourceVersion = checked(
        ID.refine((id) => id < ref.version),
        ref.sourceVersion,
      )
      const confirmed = checked(z.literal(true), ref.confirmed)
      return read(
        chapter(ref) + '/restorations',
        saved(ref),
        post({ ...body(ref, key), sourceVersion, confirmed }),
      )
    },
  }
}
/** 输入登录失效回调和传输，返回大纲与正文端口。参数、授权或回执不符抛公开异常。 */
export function createWritingPort(expired: () => void, send: typeof fetch = fetch): WritingPort {
  const read = transport(send, expired)
  return {
    ...chapters(read),
    async outline(ref) {
      return read(path(ref) + OUTLINES + query(ref), OUTLINE.refine(current(ref)))
    },
    async plan(ref, key) {
      return read(
        path(ref) + '/outline-plans',
        QUEUED.refine(current(ref, 1)),
        post(write(ref, key), ACCEPTED),
      )
    },
    async update(ref, key) {
      const body = {
        ...write(ref, key),
        nodes: checked(NODES, ref.nodes),
        confirmed: checked(z.boolean(), ref.confirmed),
      }
      return read(path(ref) + OUTLINES, UPDATED.refine(current(ref, 1)), { method: 'PUT', body })
    },
    async advance(ref, key) {
      const stage = checked(STAGE, ref.stage)
      const schema = ADVANCED.refine(current(ref, 1)).refine((row) => row.stage === stage + 1)
      return read(
        path(ref) + '/stages/' + stage + '/confirmations',
        schema,
        post({ ...write(ref, key), confirmed: true }),
      )
    },
    async job(id, project, kind) {
      const schema = JOB.refine((row) => row.id === id && row.project === project && row.kind === kind)
      return read('/api/jobs/' + checked(ID, id), schema)
    },
  }
}
