// 描述拆解、确认、补遗及原文核对的唯一当前快照与持久化端口。
// 不持有文件地址、账号或模型配置，不把任务版本作为项目版本。
import type { BoundingBox, WatermarkedPage } from './anchor.ts'
import type { Candidate, Table } from './interpret.ts'
import type { Job, Receipt, Stage } from './viewState.ts'

export interface Clause extends Candidate {
  anchorId: string
  document: number
  chapter: string
  number: string
  page: number | null
  bbox: BoundingBox | null
  table: Table
  section: string
  source: 'rule' | 'ai'
  text: string
  original: string
  template: string
  fields: string[]
}
export type Resolution = 'add' | 'delete' | 'replace'
export interface Delta {
  action: Resolution | 'uncertain'
  before: Clause | null
  after: Clause | null
}
export type Progress =
  'empty' | 'scanning' | 'choose_package' | 'decomposing' | 'ready' | 'updating' | 'review_delta'
export interface Tender extends Receipt {
  status: Progress
  job: number | null
  packages: { ref: string; name: string }[]
  package: string
  tenderCode: string
  maxBidLimitWan: string | null
  states: Stage[]
  tables: Record<Table, Clause[]>
  changes: Delta[]
}
export interface MainFile {
  file: File
  tenderCode?: string
  maxBidLimitWan?: string
}
export interface Creation extends MainFile {
  title?: string
  deadline?: string
}
export interface Attachment extends MainFile, Receipt {}
export interface Selection extends Receipt {
  package: string
}
export interface Confirmation extends Receipt {
  mode: 'single' | 'batch' | 'revoke'
  items: string[]
  edits?: Record<string, string>
}
export interface Review extends Receipt {
  accepted: number
  skipped: number
}
export interface Resolve extends Receipt {
  anchorId: string
  action: Resolution
  target?: string
}
export interface Operation extends Receipt {
  job: number
}
type Send<Input, Output = Operation> = (input: Input, requestId: string) => Promise<Output>
export interface TenderPort {
  create: Send<Creation>
  attach: Send<Attachment>
  select: Send<Selection>
  addendum: Send<Receipt & { file: File }>
  confirm: Send<Confirmation, Review>
  resolve: Send<Resolve, Receipt>
  advance: Send<Receipt, Receipt & { stage: 2 }>
  read: (project: Receipt) => Promise<Tender>
  preview: (project: Receipt, clause: Clause) => Promise<WatermarkedPage>
  job: (id: number, project: number) => Promise<Job>
}
