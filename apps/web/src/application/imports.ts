// 报价预览绑定项目、标包和规则。预览的原始内容仅供当前实例读取。
// 不将试算结果写入报价，确认请求不携带表格原件，不推测服务端舍入。
import type { ImportKind, MatchPort, MatchSet, Totals, Version } from '../domain/matching.ts'
import { draftOffer, type Offer, sheetMime, trialInput } from '../domain/priceInput.ts'
import { PublicError } from '../domain/viewState.ts'
import { submission } from './projects.ts'
import { fileSubmission } from './tenderFiles.ts'
export type { ImportKind, Totals, Trial } from '../domain/matching.ts'
export { type Offer, PARAMS, type PriceRow, ROLES } from '../domain/priceInput.ts'
export interface Review {
  offer: Offer
  totals?: Totals
  previewHash?: string
}

/** 输入当前匹配快照，返回写入所需项目与规则代号。任务执行中拒绝并发变更。 */
export function version(doc: MatchSet): Version {
  if (doc.status === 'processing') throw new PublicError('匹配尚未结束，请等待任务完成后重试。')
  return { id: doc.id, revision: doc.revision, ruleVersion: doc.ruleVersion }
}
function signature(doc: MatchSet, review: Review) {
  return JSON.stringify([version(doc), doc.package, review])
}

/** 输入受保护端口，返回手编、导入预检、确认和试算动作。非法输入、改变后的预览或版本冲突拒绝。 */
export function createImports(port: MatchPort) {
  const preview = fileSubmission(port.preview)
  const save = submission(port.save)
  const trial = submission(port.trial)
  const snapshots = new WeakMap<Review, string>()
  function ready(doc: MatchSet, review: Review) {
    snapshots.set(review, signature(doc, review))
    return review
  }
  return {
    manual(doc: MatchSet, offer: Offer) {
      return ready(doc, { offer: draftOffer(offer) })
    },
    async preview(doc: MatchSet, file: File, kind: ImportKind) {
      sheetMime(file)
      const { offer, totals, previewHash } = await preview({ ...version(doc), file, kind })
      return ready(doc, { offer, totals, previewHash })
    },
    async save(doc: MatchSet, review: Review, roundingAccepted: boolean) {
      if (snapshots.get(review) !== signature(doc, review))
        throw new PublicError('输入或版本已变化，请重新校验并预览。')
      if (review.totals?.roundingRequired && !roundingAccepted)
        throw new PublicError('本次报价需要舍入，请先明确接受舍入规则。')
      const proof = review.previewHash ? { previewHash: review.previewHash } : {}
      const result = await save({ ...version(doc), ...review.offer, roundingAccepted, ...proof })
      snapshots.delete(review)
      return result
    },
    async trial(doc: MatchSet, mode: 'benchmark' | 'bids', text: string) {
      if (!doc.offer.rows.length || doc.status === 'stale')
        throw new PublicError('请先保存报价并完成当前版本的匹配。')
      return trial({ ...version(doc), ...trialInput(mode, text) })
    },
  }
}
