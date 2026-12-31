// 工作台的展示契约和无副作用的显示规则，时间由调用者传入。
// 状态仅来自服务器快照，不在客户端推断审批、阶段准入或业务风险。
export const STAGES = ['招标解读', '材料匹配', '大纲生成', '内容填充', '格式排版', '合规审查'] as const
const STAGE_NAMES = {
  locked: '锁定',
  not_started: '未开始',
  in_progress: '进行中',
  confirmed: '已确认',
  needs_review: '待复核',
}
export type Stage = keyof typeof STAGE_NAMES
export type Filter = 'all' | 'drafting' | 'review'
export type Ledger = 'audit' | 'outbound'
export type Action = 'retries' | 'cancellations'
export type Route =
  | { page: 'projects' }
  | { page: 'settings' }
  | { page: 'library' }
  | { page: 'history' }
  | { page: 'workspace'; id: number; stage?: number }
export interface Project {
  id: number
  title: string
  revision: number
  stage: number
  states: Stage[]
  deadline: string | null
  risks: [number, number, number] | null
  status: 'drafting' | 'review' | 'archived' | 'abandoned'
}
export interface Job {
  id: number
  project: number | null
  revision: number
  kind: string
  step: string
  progress: number
  current: boolean
  expired: boolean
  status: 'queued' | 'running' | 'succeeded' | 'cancelled' | 'failed'
}
export interface Entry {
  model?: string | null | undefined
  id: number
  at: string
  alias: string
  action: string
  target: string
  result: string
}
export interface Mode {
  offline: boolean
  connected: boolean
  revision: number
}
export interface Member {
  id: string
  alias: string
  expiresAt: string
}
export interface Login {
  account: string
  password: string
}
export interface Write {
  requestId: string
  revision: number
}
export interface Draft {
  title: string
  deadline: string | null
  requestId: string
}
export interface Receipt {
  id: number
  revision: number
}
export interface ProjectsPort {
  list: (keyword: string, status: Filter) => Promise<Project[]>
  create: (draft: Draft) => Promise<Receipt & { job: number }>
  project: (id: number, stage?: number) => Promise<Project>
}
export interface JobsPort {
  jobs: () => Promise<Job[]>
  control: (id: number, action: Action, write: Write) => Promise<Receipt>
}
export interface WorkbenchPort extends ProjectsPort, JobsPort {
  current: () => Promise<Member>
  logout: (id: string) => Promise<void>
  mode: () => Promise<Mode>
  save: (change: Write & { offline: boolean }) => Promise<{ revision: number }>
  records: (kind: Ledger, days: number) => Promise<Entry[]>
}
export const STAGE_CONFLICT = '当前阶段尚未开放，请先完成前置步骤。'
export const READ_FAILED = '服务暂时无法连接，请检查网络后重新加载。'
export const INPUT_ERROR = '提交内容不完整或格式有误，请核对后重试。'
export class PublicError extends Error {}
/** 仅保留已校验的错误码和本地提示，供业务区分失效与可重试错误。 */
export class RequestError extends PublicError {
  readonly code: string
  constructor(code: string, copy: string) {
    super(copy)
    this.code = code
  }
}

/** 只接受工作台已注册路径，返回数值化标识，未知或越界地址抛公开错误。 */
export function parseRoute(path: string): Route {
  if (path === '/kb') return { page: 'library' }
  if (path === '/history-bids') return { page: 'history' }
  if (path === '/settings') return { page: 'settings' }
  if (path === '/projects') return { page: 'projects' }
  const match = /^\/projects\/([1-9]\d*)(?:\/stages\/([1-6]))?$/.exec(path)
  const id = Number(match?.[1])
  if (!match || !Number.isSafeInteger(id)) throw new PublicError('项目地址有误，请返回项目空间。')
  return match[2] ? { page: 'workspace', id, stage: Number(match[2]) } : { page: 'workspace', id }
}

/** 输入经校验的阶段序号，返回可访问标题，无业务异常。 */
export function stageLabel(number: number) {
  return '阶段 ' + number + ' · ' + STAGES[number - 1]
}

/** 输入已校验状态，返回中文标签，不抛异常。 */
export function stageState(stage: Stage) {
  return STAGE_NAMES[stage]
}

/** 输入服务器偏好和连接快照，返回是否显示离线提示，无异常。 */
export function isOffline(mode: Mode) {
  return mode.offline || !mode.connected
}

/** 输入当前任务快照，仅返回按钮可见性，无异常。执行仍须服务端复核。 */
export function controls(job: Job) {
  const running = job.status === 'running'
  return {
    cancel: job.current && (running || job.status === 'queued'),
    retry:
      job.current && (job.status === 'failed' || job.status === 'cancelled' || (running && job.expired)),
  }
}

const MINUTE = 60_000
const HOUR = 60
const DAY = 24
/** 输入可空的合规开标时间及当前毫秒，返回剩余完整时间的中文提示，无异常。 */
export function countdown(deadline: string | null, now: number) {
  if (!deadline) return '开标时间待定'
  const remaining = Date.parse(deadline) - now
  if (remaining <= 0) return '已到开标时间'
  if (remaining < MINUTE) return '距开标不足 1 分钟'
  const minutes = Math.floor(remaining / MINUTE)
  const hours = Math.floor(minutes / HOUR)
  if (hours >= DAY) return '距开标 ' + Math.floor(hours / DAY) + ' 天 ' + (hours % DAY) + ' 小时'
  return '距开标 ' + (hours ? hours + ' 小时 ' : '') + (minutes % HOUR) + ' 分钟'
}
