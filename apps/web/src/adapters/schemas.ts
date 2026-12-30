// 在浏览器与工具入口校验查询和响应，只接受冻结契约的字段。
// 拒绝不一致或越界的预览，不向界面转发外部错误文本。
import { z } from 'zod'

import { type Anchor, isPageBox, type WatermarkedPage } from '../domain/anchor.ts'
import type { PreviewResult } from '../domain/ports.ts'
import { STAGE_CONFLICT } from '../domain/viewState.ts'
import type { components } from './apiTypes.ts'

// 严格同源脚本策略不允许动态求值，包括功能检测。
z.config({ jitless: true })
const IDENTIFIER = z.string().regex(/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/)
const REVISION = z.int().min(1).max(2147483647)
const PNG_SIGNATURE = 'iVBORw0KGgo'
export const PREVIEW_QUERY = z.strictObject({
  projectId: IDENTIFIER,
  anchorId: IDENTIFIER,
  revision: REVISION,
}) satisfies z.ZodType<Anchor>

const BOX = z
  .strictObject({
    x0: z.number(),
    y0: z.number(),
    x1: z.number(),
    y1: z.number(),
  })
  .refine(isPageBox)

const PAGE = z.strictObject({
  anchorId: IDENTIFIER,
  revision: REVISION,
  page: z.int().positive(),
  bbox: BOX,
  imageBase64: z.base64().startsWith(PNG_SIGNATURE),
}) satisfies z.ZodType<components['schemas']['WatermarkedPage'] & WatermarkedPage>

const ERRORS = {
  UNAUTHENTICATED: [401, '登录已失效，请重新登录。'],
  FORBIDDEN: [403, '无权查看此页，请联系项目负责人。'],
  STALE_VERSION: [409, '项目已有更新，请刷新后核对改动。'],
  STAGE_CONFLICT: [409, STAGE_CONFLICT],
  INVALID_REQUEST: [422, '预览参数有误，请从条款重新打开。'],
  SERVICE_UNAVAILABLE: [503, '服务暂不可用，请稍后重试。'],
} as const satisfies Record<components['schemas']['ErrorResponse']['code'], readonly [number, string]>

const FAILURE = z.strictObject({
  code: z.enum(Object.keys(ERRORS) as (keyof typeof ERRORS)[]),
  message: z.string().min(1),
  detail: z.strictObject({ field: z.enum(['id', 'anchorId', 'revision']).optional() }),
})

export const INVALID_PAGE = { kind: 'error', message: '预览内容无效，请刷新后重新打开。' } as const

/** 输入响应状态、未知 JSON 和原请求，返回绑定本次锚点的页面或本地错误。异常数据返回错误态。 */
export function parsePreview(status: number, body: unknown, request: Anchor): PreviewResult {
  if (status !== 200) {
    const error = FAILURE.safeParse(body)
    if (!error.success) return INVALID_PAGE
    const [expected, message] = ERRORS[error.data.code]
    return status === expected ? { kind: 'error', message } : INVALID_PAGE
  }
  const page = PAGE.safeParse(body)
  if (!page.success || page.data.revision !== request.revision || page.data.anchorId !== request.anchorId)
    return INVALID_PAGE
  return { kind: 'success', page: page.data }
}
