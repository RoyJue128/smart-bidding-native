// 两库使用相同的版本、预览和任务抽象。文件只在单次用户操作中传递。
// 不公开原件地址、组织身份、存储凭证或可执行内容。
import type { Bid, Outcome } from './history.ts'
import type { Asset, Category, Scope } from './library.ts'
import type { RuleInput } from './rules.ts'
import type { Job, Receipt, Write } from './viewState.ts'

interface Draft {
  file: File
  title: string
}
interface AssetInput extends Draft {
  kind: 'library'
  category: Category
  replace?: Receipt
}
interface BidInput extends Draft {
  kind: 'history'
  outcome: Outcome
  bidCode: string
  submittedAt: string
}
export type Upload = AssetInput | BidInput
export type Change = Receipt & { job: number }
export type Watermark = Receipt & { page: number; imageBase64: string }
export type List<T> = {
  items: T[]
  stats: { total: number; warnings: number; won: number; submitted: number; lost: number }
}
export interface Hit extends Receipt {
  kind: 'asset' | 'history'
  page: number
  text: string
}
export interface StoragePort {
  assets: () => Promise<List<Asset>>
  history: () => Promise<List<Bid>>
  asset: (ref: Receipt) => Promise<Asset>
  bid: (ref: Receipt) => Promise<Bid>
  preview: (kind: Scope, ref: Receipt, page: number) => Promise<Watermark>
  upload: (form: Upload, requestId: string) => Promise<Change>
  review: (ref: Receipt, fields: Record<string, string>, requestId: string) => Promise<Change>
  outcome: (ref: Receipt, value: Outcome, requestId: string) => Promise<Change>
  remove: (kind: Scope, ref: Receipt, requestId: string) => Promise<Receipt>
  rules: () => Promise<RuleInput>
  saveRules: (rules: RuleInput, requestId: string) => Promise<Pick<Write, 'revision'>>
  job: (id: number) => Promise<Job>
  search: (kind: Scope, keyword: string) => Promise<Hit[]>
}
