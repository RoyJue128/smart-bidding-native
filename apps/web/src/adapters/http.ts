// 将同源工作台接口与领域端口对接，逐次校验输入、成功状态和响应。
// 不允许传入外部 URL、凭证或组织标识，服务端消息和异常原文不外传。
import { z } from 'zod'

import { sensitive } from '../domain/assistant.ts'
import {
  INPUT_ERROR,
  type Login,
  type Project,
  PublicError,
  READ_FAILED,
  RequestError,
  STAGE_CONFLICT,
  type WorkbenchPort,
} from '../domain/viewState.ts'
import { ACTION, ID, JOB, RECEIPT, REQUEST, WRITE } from './jobs.ts'

z.config({ jitless: true })
const TIMEOUT = 5000
const CREATED = 202
const EMPTY = 204
const OK = 200
const UNAUTHORIZED = 401
const LOGIN = '/login'
const PROJECTS = '/api/projects'
const JOBS = '/api/jobs'
const MODE = '/api/settings/offline-modes'
const LIMIT = 120
const STAGE_COUNT = 6
const STAGE = z.int().min(1).max(STAGE_COUNT)
const MOMENT = z.iso.datetime({ offset: true })
const ACCOUNT = z.strictObject({
  account: z
    .string()
    .min(3)
    .max(254)
    .regex(/^[^@\s]+@[^@\s]+$/),
  password: z.string().min(1).max(256),
})
const MEMBER = z.strictObject({ id: z.uuid(), alias: z.string().min(1), expiresAt: MOMENT })
const SEARCH = z.strictObject({
  keyword: z.string().max(LIMIT),
  status: z.enum(['all', 'drafting', 'review']),
})
const TITLE = z
  .string()
  .trim()
  .min(1)
  .max(LIMIT)
  .refine((value) => Array.from(value).every((letter) => letter.charCodeAt(0) >= 32))
const CREATE = z.strictObject({ requestId: REQUEST, title: TITLE, deadline: MOMENT.nullable() })
const COUNT = z.int().nonnegative()
const PROJECT = z.strictObject({
  id: ID,
  title: TITLE,
  revision: ID,
  status: z.enum(['drafting', 'review', 'archived', 'abandoned']),
  stage: STAGE,
  deadline: MOMENT.nullable(),
  states: z
    .array(z.enum(['locked', 'not_started', 'in_progress', 'confirmed', 'needs_review']))
    .length(STAGE_COUNT),
  risks: z.tuple([COUNT, COUNT, COUNT]).nullable().default(null),
}) satisfies z.ZodType<Project>
const SETTINGS = z.strictObject({
  revision: COUNT,
  offline: z.boolean(),
  connected: z.boolean().default(false),
})
const ENTRY = z.strictObject({
  id: ID,
  at: MOMENT,
  alias: z.string().min(1),
  action: z.string(),
  target: z.string(),
  result: z.string(),
  model: z
    .string()
    .regex(/^[A-Za-z0-9._-]{1,96}$/)
    .refine((model) => !sensitive(model))
    .nullish(),
})
const RANGE = z.strictObject({ kind: z.enum(['audit', 'outbound']), days: z.int().min(1).max(365) })
const INVALID = '返回的数据不完整，请刷新后重试。'
const EXPIRED = '登录已失效，请重新登录。'
const ERRORS = {
  UNAUTHENTICATED: [UNAUTHORIZED, EXPIRED],
  LOGIN_FAILED: [UNAUTHORIZED, '登录失败，账号或密码不正确。请核对后重试，或联系管理员重置密码。'],
  FORBIDDEN: [403, '当前账号无权执行此操作，请核对项目归属或联系管理员。'],
  STALE_VERSION: [409, '项目已有更新，请刷新后核对改动。'],
  STAGE_CONFLICT: [409, STAGE_CONFLICT],
  REVIEW_CONFLICT: [409, '终审依据已变化或风险未处理，请核对并重新审查。'],
  EXPORT_CONFLICT: [409, '正式成品尚未就绪或校验未通过，请检查任务和文件。'],
  LAYOUT_CONFLICT: [409, '排版或复验证明未通过，请核对差异、附件和格式后重新排版。'],
  AUTHORING_CONFLICT: [409, '大纲或正文尚未就绪，请核对来源、评分项覆盖和逐章确认状态。'],
  MATCH_CONFLICT: [409, '匹配依据已变化或仍有未处理项，请重新核算并复核。'],
  TENDER_CONFLICT: [409, '招标文件或复核状态已变化，请刷新并核对标包、开标时间和待确认项。'],
  REQUEST_CONFLICT: [409, '提交内容已变化，请刷新后重新提交。'],
  JOB_CONFLICT: [409, '任务已变化，请刷新后核对进度。'],
  INVALID_REQUEST: [422, INPUT_ERROR],
  FILE_TOO_LARGE: [413, '文件过大，请将文档控制在 50 MB 以内，图片控制在 20 MB 以内。'],
  UNSUPPORTED_FILE: [415, '文件格式不符，请核对文件类型和内容后重试。'],
  RATE_LIMITED: [429, '尝试次数过多，请稍后重新登录。'],
  SERVICE_UNAVAILABLE: [503, '服务暂不可用，请稍后重试。'],
} as const
const COLUMNS = {
  header: '表头',
  row: '整行',
  itemName: '分项名称',
  qty: '数量',
  unitPriceWan: '单价（万元）',
  role: '分项类型',
  key: '参数名',
  value: '参数值',
  omittedWan: '缺漏金额（万元）',
  roundingAccepted: '舍入确认',
}
const POSITION = z.strictObject({
  row: ID,
  field: z.enum(Object.keys(COLUMNS) as (keyof typeof COLUMNS)[]),
})
const FAILURE = z.strictObject({
  code: z.enum(Object.keys(ERRORS) as (keyof typeof ERRORS)[]),
  message: z.string(),
  detail: z.union([POSITION, z.strictObject({})]),
})

/** 输入固定结构及未知参数，返回已校验值，不匹配时抛本地提示。 */
export function checked<T>(schema: z.ZodType<T>, value: unknown, failure = INPUT_ERROR): T {
  const result = schema.safeParse(value)
  if (!result.success) throw new PublicError(failure)
  return result.data
}

type Options = {
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: object
  status?: number
  timeout?: number
}
/** 输入同源请求和成功解码器，返回已核验的响应内容。失效、错误状态及传输异常沿用统一公开提示。 */
export function exchange(send: typeof fetch, expired: () => void) {
  return async function receive<T>(
    path: string,
    options: Options | undefined,
    parse: (response: Response) => Promise<T>,
  ): Promise<T> {
    try {
      const response = await send(path, requestOptions(options))
      if (response.status === UNAUTHORIZED && path !== LOGIN) {
        expired()
        throw new RequestError('UNAUTHENTICATED', EXPIRED)
      }
      if (response.status !== (options?.status ?? OK)) return await rejectResponse(response)
      return await parse(response)
    } catch (error) {
      if (error instanceof PublicError) throw error
      throw new PublicError(READ_FAILED)
    }
  }
}

/** 输入传输与会话失效回调，返回同源读取器。协议异常和失效响应转换为公开错误。 */
export function transport(send: typeof fetch, expired: () => void) {
  const receive = exchange(send, expired)
  return async function read<T>(path: string, schema: z.ZodType<T>, options?: Options): Promise<T> {
    return receive(path, options, async (response) =>
      checked(schema, response.status === EMPTY ? undefined : await json(response), INVALID),
    )
  }
}

async function json(response: Response): Promise<unknown> {
  if (response.headers.get('content-type')?.split(';')[0] !== 'application/json')
    throw new PublicError(INVALID)
  return response.json()
}

async function rejectResponse(response: Response): Promise<never> {
  const body = await json(response)
  const failure = checked(FAILURE, body, INVALID)
  const [expected, copy] = ERRORS[failure.code]
  if (failure.code === 'INVALID_REQUEST' && response.status === expected && 'row' in failure.detail) {
    const { row, field } = failure.detail
    throw new PublicError('第 ' + row + ' 行「' + COLUMNS[field] + '」未通过校验，请核对后重新提交。')
  }
  if (expected !== response.status) throw new PublicError(INVALID)
  throw new RequestError(failure.code, copy)
}

/** 输入传输实现，返回公开登录调用。无效表单、限流或认证失败抛脱敏异常。 */
export function createLogin(send: typeof fetch = fetch) {
  const read = transport(send, () => {
    throw new PublicError(EXPIRED)
  })
  return async (form: Login) => read(LOGIN, MEMBER, { method: 'POST', body: checked(ACCOUNT, form) })
}

/** 输入会话失效回调及同源传输，返回受保护端口。参数不合规、访问失败或回执错配抛公开异常。 */
export function createApi(expired: () => void, send: typeof fetch = fetch): WorkbenchPort {
  const read = transport(send, expired)
  return {
    current: () => read('/api/sessions/current', MEMBER),
    logout: async (handle) =>
      read('/api/sessions/' + checked(z.uuid(), handle), z.undefined(), {
        method: 'DELETE',
        status: EMPTY,
      }),
    mode: () => read(MODE, SETTINGS),
    save: async (value) =>
      read(MODE, z.strictObject({ revision: ID.refine((next) => next === value.revision + 1) }), {
        method: 'PUT',
        body: checked(WRITE.extend({ offline: z.boolean() }), value),
      }),
    records: async (kind, days) => {
      checked(RANGE, { kind, days })
      return read('/api/settings/records?kind=' + kind + '&days=' + days, z.array(ENTRY))
    },
    list: async (keyword, status) => {
      const query = new URLSearchParams(checked(SEARCH, { keyword, status }))
      return read(PROJECTS + '?' + query, z.array(PROJECT))
    },
    project: async (id, stage) => {
      const path =
        PROJECTS + '/' + checked(ID, id) + (stage === undefined ? '' : '/stages/' + checked(STAGE, stage))
      return read(
        path,
        PROJECT.refine((row) => row.id === id),
      )
    },
    create: async (form) =>
      read(PROJECTS, RECEIPT.extend({ job: ID }), {
        method: 'POST',
        body: checked(CREATE, form),
        status: CREATED,
      }),
    jobs: () => read(JOBS, z.array(JOB)),
    control: async (id, action, write) => {
      const path = JOBS + '/' + checked(ID, id) + '/' + checked(ACTION, action)
      const receipt = RECEIPT.refine((row) => row.id === id && row.revision === write.revision + 1)
      return read(path, receipt, {
        method: 'POST',
        body: checked(WRITE, write),
        status: action === 'retries' ? CREATED : OK,
      })
    },
  }
}

function requestOptions(options?: Options): RequestInit {
  return {
    method: options?.method ?? 'GET',
    credentials: 'same-origin',
    mode: 'same-origin',
    redirect: 'error',
    cache: 'no-store',
    referrerPolicy: 'no-referrer',
    signal: AbortSignal.timeout(options?.timeout ?? TIMEOUT),
    ...(options?.body
      ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(options.body) }
      : {}),
  }
}
