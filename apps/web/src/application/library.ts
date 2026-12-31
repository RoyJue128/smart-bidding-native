// 只编排当前用户触发的资料写入、预览与任务续读。复用同一次写入的请求号。
// 不以浏览器状态代替后端权限，不缓存文件内容、原件地址或模型信息。
import type { Hit, StoragePort, Upload } from '../domain/catalog.ts'
import type { Bid } from '../domain/history.ts'
import { type Asset, fileHint, type Scope } from '../domain/library.ts'
import { parseRules, type RuleInput } from '../domain/rules.ts'
import { PublicError, type Receipt } from '../domain/viewState.ts'
import { createHistory } from './history.ts'
import { submission } from './projects.ts'
import { fileSubmission } from './tenderFiles.ts'

export type { Change, Hit, List, Upload, Watermark } from '../domain/catalog.ts'
export type { Asset, Category, Field, Original, Scope, Status, Warning } from '../domain/library.ts'
export { assetMatches, assetTotals, CATEGORIES, FIELDS, fileHint, selectedRow } from '../domain/library.ts'
export type { RuleInput } from '../domain/rules.ts'
export { PAGES, SYMBOLS, warningDays } from '../domain/rules.ts'
export type { Bid, Outcome, Source } from './history.ts'
export { historyMatches, historyTotals, OUTCOMES, SOURCES } from './history.ts'

function identity({ id, revision }: Receipt) {
  return { id, revision }
}
function confirmWrite(confirmed: boolean) {
  if (!confirmed) throw new PublicError('请核对目标和版本后再次确认。')
}
function uploads(api: StoragePort) {
  const send = fileSubmission(api.upload)
  return async (form: Upload, confirmed = false) => {
    const hint = fileHint(form.file, form.kind)
    if (hint) throw new PublicError(hint)
    if (form.kind === 'library' && form.replace) confirmWrite(confirmed)
    return send(form)
  }
}

function invalidPage(value: string, pages: number) {
  return !!value && (!/^[1-9]\d*$/.test(value) || Number(value) > pages)
}

/** 输入复核快照和全量字段，只保留服务端已声明的名称，拒绝缺项、额外参数和越界页码。 */
export function reviewedFields(doc: Asset, fields: Record<string, string>) {
  const names = doc.fields.map((item) => item.name)
  if (
    !names.length ||
    names.length !== Object.keys(fields).length ||
    !names.every((key) => Object.hasOwn(fields, key))
  )
    throw new PublicError('复核字段已变化，请刷新资料并逐项核对。')
  const result: Record<string, string> = {}
  for (const key of names) {
    const text = fields[key]?.trim() ?? ''
    if (['stamp', 'date', 'scope'].includes(key) && invalidPage(text, doc.pages))
      throw new PublicError('关键页须填写原件中的实际页码，缺页时请留空。')
    result[key] = text
  }
  return result
}

/** 输入同源资料端口，返回本页用例。拒绝越界预览、未确认变更及服务端冲突。 */
export function createCatalog(api: StoragePort) {
  const review = submission(({ ref, fields }: { ref: Receipt; fields: Record<string, string> }, key) =>
    api.review(ref, fields, key),
  )
  const remove = submission(({ kind, ref }: { kind: Scope; ref: Receipt }, key) =>
    api.remove(kind, ref, key),
  )
  const save = submission((input: RuleInput, key) => api.saveRules(input, key))
  return {
    assets: api.assets,
    ...createHistory(api),
    asset: api.asset,
    rules: api.rules,
    job: api.job,
    search: api.search,
    upload: uploads(api),
    async review(doc: Asset, fields: Record<string, string>, confirmed: boolean) {
      confirmWrite(confirmed)
      return review({ ref: identity(doc), fields: reviewedFields(doc, fields) })
    },
    async remove(kind: Scope, ref: Receipt, confirmed: boolean) {
      confirmWrite(confirmed)
      return remove({ kind, ref: identity(ref) })
    },
    async preview(kind: Scope, doc: Receipt & { pages: number }, page: number) {
      if (!Number.isSafeInteger(page) || page < 1 || page > doc.pages)
        throw new PublicError('预览页码无效，请重新选择。')
      return api.preview(kind, identity(doc), page)
    },
    async saveRules(input: RuleInput) {
      return save(parseRules(input))
    },
  }
}
export type Catalog = ReturnType<typeof createCatalog>

/** 输入已授权的最新摘要和检索结果，返回可预览的出处。未就绪、未清洗或版本不符返回空。 */
export function resolveHit(rows: Asset[] | Bid[], hit: Hit) {
  const doc = rows.find((row) => row.id === hit.id && row.revision === hit.revision)
  if (!doc || doc.status !== 'ready' || hit.page > doc.pages) return
  if ('clean' in doc) {
    if (hit.kind !== 'history' || !doc.clean) return
  } else if (hit.kind !== 'asset' || doc.review) return
  return { doc, page: hit.page }
}
