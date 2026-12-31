// 大纲、正文与版本快照的受控数据结构。金额保留服务端定点字符串。
// 不接收模型参数、外部地址或账号，章节写入始终带项目和正文版本。
import type { Evidence } from './matching.ts'
import type { Job, Receipt, Stage } from './viewState.ts'

export const MODES = {
  text: '文字章',
  template: '官方范本',
  opening: '开标一览表',
  details: '分项报价表',
  business: '商务偏离表',
  technical: '技术偏离表',
  key: '关键指标',
} as const
export interface Chapter {
  id: string
  parent: string
  title: string
  scores: string[]
  assets: Evidence[]
  anchor: string
  mode: keyof typeof MODES
  mandatory: boolean
}
export interface Section extends Chapter {
  readonly fallback?: boolean
  version: number
  human: string
  draft: string
  confirmed: boolean
  history: Evidence[]
  hints: string[]
  placeholders: string[]
  fields: string[]
}
export interface Coverage {
  total: number
  covered: number
  percent: string
  missing: string[]
  mandatoryMissing: string[]
  emptyTitles: string[]
  ready: boolean
}
interface Status extends Receipt {
  package: string
  states: Stage[]
  status: 'empty' | 'processing' | 'ready' | 'confirmed' | 'stale'
  job: number | null
}
export interface Outline extends Status {
  readonly fallback?: boolean
  nodes: Chapter[]
  scores: { anchorId: string; title: string }[]
  assets: Evidence[]
  coverage: Coverage
}
export interface Book extends Status {
  sections: Section[]
  totalWan: string
  rmbUpper: string
}
export type Version = { version: number; text: string; digest: string }
export type ChapterRef = Receipt & { section: string; version: number }
export type Edit =
  | { action: 'save'; text: string; confirmed?: true }
  | { action: 'append'; paragraph: number }
  | { action: 'replace'; paragraph: number; confirmed: true }
export type WritingStage = 3 | 4
export type Task = 'outline_plan' | 'chapter_draft'
type Send<T, R> = (value: T, requestId: string) => Promise<Receipt & R>
type Saved = { version: number }
export interface WritingPort {
  outline: (project: Receipt) => Promise<Outline>
  sections: (project: Receipt) => Promise<Book>
  versions: (ref: ChapterRef) => Promise<{ id: string; revision: number; versions: Version[] }>
  job: (id: number, project: number, kind: Task) => Promise<Job>
  plan: Send<Receipt, { job: number }>
  update: Send<Receipt & { nodes: Chapter[]; confirmed: boolean }, { coverage: Coverage }>
  draft: Send<ChapterRef, { job: number }>
  save: Send<ChapterRef & Edit, Saved>
  restore: Send<ChapterRef & { sourceVersion: number; confirmed: true }, Saved>
  confirm: Send<ChapterRef, Saved>
  advance: Send<Receipt & { stage: WritingStage }, { stage: 4 | 5 }>
}
