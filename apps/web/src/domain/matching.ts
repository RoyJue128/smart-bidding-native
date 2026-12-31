// 限定当前项目、规则版本、人工绑定和证据定位的接口。
// 不携带原件地址、用户或凭据，不使用浏览器计算的金额和风险。
import type { Offer, Risk, TrialInput } from './priceInput.ts'
import type { Job, Receipt, Stage } from './viewState.ts'

export const GROUPS = {
  redlines: '废标红线',
  qualification: '资格与资质',
  scoring: '评分项',
  technical: '技术参数',
  pricing: '报价与零整比',
} as const
export type Group = keyof typeof GROUPS
export const PURPOSES = {
  certificate: '电磁兼容型式试验报告',
  contract: '业绩合同',
  catalog: '数据库目录',
  screenshot: '目录截图',
  commitment: '信创承诺',
  compatLetter: '监控兼容承诺',
  compatProof: '兼容测试证明',
} as const
export type Purpose = keyof typeof PURPOSES
export type Material = Receipt &
  (
    | { purpose: 'contract'; signedDate: string; voltageKv: string; scope: string }
    | { purpose: Exclude<Purpose, 'contract'> }
  )
export type Evidence = Receipt & { kind: 'asset' | 'history'; page: number }
export type DecisionInput =
  | { action: 'added_asset'; material: Material }
  | { action: 'referenced_history'; source: Evidence }
  | { action: 'deferred' | 'manual_note'; reason: string }
export type Decision = {
  finding: string
  action: DecisionInput['action']
  reason: string
  source: Evidence | null
  reviewStage: number
}
export interface Finding {
  readonly fallback?: boolean
  id: string
  anchorId: string
  group: Group
  rule: string
  risk: Risk
  reason: string
  missing: string[]
  evidence: Evidence[]
  candidates: Evidence[]
  advice: string
}
export interface Totals {
  subtotalsWan: string[]
  totalWan: string
  partsWan: string
  ratio: string | null
  limitWan: string | null
  roundingRequired: boolean
}
export interface Version extends Receipt {
  ruleVersion: number
}
export interface MatchSet extends Version {
  package: string
  status: 'empty' | 'processing' | 'ready' | 'confirmed' | 'stale'
  job: number | null
  states: Stage[]
  offer: Offer
  totals: Totals
  materials: Material[]
  findings: Finding[]
  decisions: Decision[]
  performanceScore: string
  deduction: string
}
export type ImportKind = 'prices' | 'parameters'
export type Sheet = Version & { kind: ImportKind; file: File }
export type Preview = {
  revision: number
  ruleVersion: number
  offer: Offer
  totals: Totals
  previewHash: string
}
export type Trial = { benchmarkWan: string; deviationPct: string; score: string; hypothetical: true }
export type Order = Version & { materials?: Material[] }
export type DecisionForm = Version & { finding: string } & DecisionInput
export type SavePrice = Version & Offer & { previewHash?: string }
type Send<Input, Output> = (input: Input, requestId: string) => Promise<Output>
export interface MatchPort {
  read: (ref: Receipt) => Promise<MatchSet>
  job: (id: number, owner: number) => Promise<Job>
  calculate: Send<Order, Receipt & { job: number }>
  preview: Send<Sheet, Preview>
  save: Send<SavePrice, Receipt & { totals: Totals }>
  trial: Send<Version & TrialInput, Trial>
  decide: Send<DecisionForm, Receipt & { risk: Risk; reviewStage: number }>
  advance: Send<Receipt, Receipt & { stage: 3 }>
}
