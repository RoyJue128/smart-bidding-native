// 校验持久队列与写入回执的线协议，阶段和租约只取服务端值。
// 仅接收绑定任务的进度摘要，不接收检查点正文或执行参数。
import { z } from 'zod'

import type { Job } from '../domain/viewState.ts'

z.config({ jitless: true })
export const ID = z.int().positive()
export const REQUEST = z.uuid()
export const WRITE = z.strictObject({ requestId: REQUEST, revision: z.int().nonnegative() })
export const RECEIPT = z.strictObject({ id: ID, revision: ID })
export const ACTION = z.enum(['retries', 'cancellations'])
export const JOB = z.strictObject({
  id: ID,
  project: ID.nullable(),
  revision: ID,
  kind: z.string().min(1),
  status: z.enum(['queued', 'running', 'succeeded', 'failed', 'cancelled']),
  progress: z.int().min(0).max(100),
  step: z.string(),
  expired: z.boolean(),
  current: z.boolean(),
}) satisfies z.ZodType<Job>
