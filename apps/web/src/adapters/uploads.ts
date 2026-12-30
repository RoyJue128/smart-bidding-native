// 封装两库的同源 JSON 接口。只在显式提交时读取选中文件，不持久化编码载荷。
// 禁止传入原件地址、身份和历史来源，预览响应同时核对对象、版本、页码。
import { z } from 'zod'

import type { StoragePort, Upload } from '../domain/catalog.ts'
import { CATEGORY_CODES, fileHint, mediaType, type Scope } from '../domain/library.ts'
import { PublicError, type Receipt } from '../domain/viewState.ts'
import {
  ASSET,
  ASSETS,
  BID,
  BIDS,
  CATEGORY,
  HIT,
  IMAGE,
  KIND,
  OUTCOME,
  RULE_INPUT,
  RULES,
  TITLE,
} from './catalogSchemas.ts'
import { checked, transport } from './http.ts'
import { ID, JOB, RECEIPT, REQUEST, WRITE } from './jobs.ts'

const ROOT = { library: '/api/knowledge-assets', history: '/api/history-bids' }
const SETTINGS = '/api/settings/rules'
const LONG_REQUEST = 60_000
const ACCEPTED = 202
const CHANGE = RECEIPT.extend({ job: ID })
const CONFIRM = WRITE.extend({ confirmed: z.literal(true) })
const FIELD_SET = z.record(z.string(), z.string())
const SEARCH_LIMIT = 10
const CHUNK = 16384

function resource(kind: Scope, id: number) {
  return ROOT[checked(KIND, kind)] + '/' + checked(ID, id)
}
function matches(ref: Receipt, row: Receipt) {
  return row.id === ref.id && row.revision === ref.revision
}
function next(ref: Receipt) {
  return (row: Receipt) => row.id === ref.id && row.revision === ref.revision + 1
}
function approval(ref: Receipt, requestId: string) {
  return checked(CONFIRM, { revision: ref.revision, requestId, confirmed: true })
}

/** 输入已通过类型和大小预检的文件，返回本次请求的名称、媒体类型与纯编码。读取异常原位拒绝。 */
export async function encode(file: File, mime = mediaType(file.name)) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  if (bytes.length !== file.size) throw new PublicError('读取文件失败，请重新选择。')
  // 分片转换避免将大型数组一次展开为函数实参。编码只存在于本次请求中。
  const parts: string[] = []
  for (let offset = 0; offset < bytes.length; offset += CHUNK)
    parts.push(String.fromCharCode(...bytes.subarray(offset, offset + CHUNK)))
  return { name: file.name, mime, contentBase64: btoa(parts.join('')) }
}

function uploadInfo(form: Upload, requestId: string) {
  const hint = fileHint(form.file, form.kind)
  if (hint) throw new PublicError(hint)
  const base = { requestId: checked(REQUEST, requestId), title: checked(TITLE, form.title), revision: 0 }
  if (form.kind === 'history') {
    return {
      ...base,
      outcome: checked(OUTCOME, form.outcome),
      ...(form.bidCode ? { bidCode: checked(TITLE, form.bidCode) } : {}),
      ...(form.submittedAt ? { submittedAt: checked(z.iso.date(), form.submittedAt) } : {}),
    }
  }
  const category = checked(
    CATEGORY,
    Object.keys(CATEGORY_CODES).find((key) => CATEGORY_CODES[checked(CATEGORY, key)] === form.category),
  )
  const target = form.replace
  return {
    ...base,
    category,
    ...(target
      ? { replaceId: checked(ID, target.id), revision: checked(ID, target.revision), confirmed: true }
      : {}),
  }
}

function writeApi(
  read: ReturnType<typeof transport>,
): Pick<StoragePort, 'upload' | 'review' | 'outcome' | 'remove' | 'saveRules'> {
  return {
    async upload(form, requestId) {
      const path = ROOT[checked(KIND, form.kind)]
      const body = { ...uploadInfo(form, requestId), file: await encode(form.file) }
      const target = form.kind === 'library' ? form.replace : undefined
      return read(path, CHANGE.refine(target ? next(target) : (row) => row.revision === 1), {
        method: 'POST',
        status: ACCEPTED,
        body,
        timeout: LONG_REQUEST,
      })
    },
    async review(ref, fields, key) {
      return read(resource('library', ref.id), CHANGE.refine(next(ref)), {
        method: 'PATCH',
        status: ACCEPTED,
        body: { ...approval(ref, key), fields: checked(FIELD_SET, fields) },
      })
    },
    async outcome(ref, value, key) {
      return read(resource('history', ref.id), CHANGE.refine(next(ref)), {
        method: 'PATCH',
        status: ACCEPTED,
        body: { ...approval(ref, key), outcome: checked(OUTCOME, value) },
      })
    },
    async remove(kind, ref, key) {
      return read(resource(kind, ref.id), RECEIPT.refine(next(ref)), {
        method: 'DELETE',
        body: approval(ref, key),
      })
    },
    async saveRules(rules, key) {
      return read(
        SETTINGS,
        z.strictObject({ revision: ID.refine((next) => next === rules.revision + 1) }),
        {
          method: 'PUT',
          body: { ...checked(RULE_INPUT, rules), requestId: checked(REQUEST, key) },
          timeout: LONG_REQUEST,
        },
      )
    },
  }
}

/** 输入会话失效回调及传输，返回受保护的资料端口。越界数据、版本不符与服务异常均拒绝。 */
export function createStorage(expired: () => void, send: typeof fetch = fetch): StoragePort {
  const read = transport(send, expired)
  return {
    ...writeApi(read),
    assets: () => read(ROOT.library + '?keyword=&category=all', ASSETS),
    history: () => read(ROOT.history + '?keyword=&source=all&outcome=all', BIDS),
    asset: async (ref) =>
      read(
        resource('library', ref.id),
        ASSET.refine((row) => matches(ref, row)),
      ),
    bid: async (ref) =>
      read(
        resource('history', ref.id),
        BID.refine((row) => matches(ref, row)),
      ),
    rules: () => read(SETTINGS, RULES),
    async job(id) {
      return read(
        '/api/jobs/' + checked(ID, id),
        JOB.refine((row) => row.project === null && row.id === id),
      )
    },
    async preview(kind, ref, page) {
      const path =
        resource(kind, ref.id) +
        '/previews?revision=' +
        checked(ID, ref.revision) +
        '&page=' +
        checked(ID, page)
      return read(
        path,
        IMAGE.refine((row) => matches(ref, row) && row.page === page),
      )
    },
    async search(scope, keyword) {
      const kind = checked(KIND, scope) === 'library' ? 'asset' : 'history'
      const query = new URLSearchParams({
        keyword: checked(TITLE, keyword),
        kind,
        limit: String(SEARCH_LIMIT),
      })
      return read(
        '/api/retrievals?' + query,
        z.array(HIT.refine((hit) => hit.kind === kind)).max(SEARCH_LIMIT),
      )
    },
  }
}
