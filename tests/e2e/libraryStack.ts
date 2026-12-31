// 仅为本地资料验收创建受控进程，临时身份和内存样本走匿名管道。
// 失败只保留已知用例位置，不转发进程日志或原始输入。
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'

import { type BrowserContext, expect } from '@playwright/test'

const ROOT = resolve(process.cwd(), '../..')
const PYTHON = resolve(ROOT, 'apps/api/.venv/bin/python')
const STARTUP_MS = 900_000
const CLEANUP_MS = 100_000
const UI_MS = 420_000
const FAILURE = /^\{"failure": "([a-z_]{1,24}:\d{1,3})"\}$/
const FIELDS = ['origin', 'account', 'password', 'scan', 'legacy'] as const

export type Run = Record<(typeof FIELDS)[number], string>

function valid(value: unknown): value is Run {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  return (
    Object.keys(value).length === FIELDS.length &&
    FIELDS.every((key) => {
      const field: unknown = Object.getOwnPropertyDescriptor(value, key)?.value
      return typeof field === 'string' && field.length > 0
    })
  )
}

function parseRun(line: unknown): Run {
  if (typeof line !== 'string') throw Error('未收到本轮验收输入')
  let run: unknown
  try {
    run = JSON.parse(line)
  } catch {
    throw Error('无法解析验收输入')
  }
  if (!valid(run)) throw Error('本轮资料验收参数不完整')
  if (!/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(run.origin) || new URL(run.origin).origin !== run.origin)
    throw Error('请使用本机临时栈')
  if (!run.account.endsWith('@example.com') || run.password.length < 12)
    throw Error('请使用本轮专用临时身份')
  if (!run.scan.startsWith('iVBOR') || !run.legacy.startsWith('UEsD')) throw Error('样本格式错误')
  return run
}

/** 在登录前限制浏览器只使用本轮同源 HTTP，返回结束时的零外联核对。 */
export async function localOnly(context: BrowserContext, origin: string) {
  let blocked = 0
  await context.route('**/*', async (route) => {
    if (new URL(route.request().url()).origin === origin) return route.continue()
    blocked++
    await route.abort()
  })
  await context.routeWebSocket('**/*', async (socket) => {
    blocked++
    await socket.close()
  })
  return () => expect(blocked).toBe(0)
}

async function timeout(ms: number, message: string): Promise<never> {
  await once(AbortSignal.timeout(ms), 'abort')
  throw Error(message)
}

const PHASES = [
  ['isolation', '实库双组织、私桶、有效来源及版本隔离'],
  ['limits', '解析端口 84.99% 与 85.00%，解码原件 20 MiB 和 50 MiB 边界'],
  ['expiry', '实库到期边界、日期前移、物理索引清理与首条有效命中'],
  ['leases', '实库跨租期、失租、等锁过期与停止续租'],
  ['documents', '本机识别、五类复核、页码水印和规则重算'],
  ['vectors', '本机向量、混合召回、组织隔离与旧版撤销'],
  ['history', '历史双来源、旧实体清洗、三种结果与离线审计'],
] as const

function firstFrame(reader: ReturnType<typeof createInterface>) {
  let index = 0
  return new Promise<Run>((resolve, reject) => {
    const receive = (line: string) => {
      const phase = PHASES[index]
      if (phase && phase[0] === line) {
        console.log('M2 接口已核验', phase[1])
        index++
        return
      }
      reader.off('line', receive)
      if (phase) return reject(Error('前置验收未完成'))
      try {
        resolve(parseRun(line))
      } catch {
        reject(Error('未收到完整的本轮浏览器参数'))
      }
    }
    reader.on('line', receive)
  })
}

/** 完成真实接口验收后交给页面操作，退出时回收隔离栈。任一环节失败即报错。 */
export async function withLibrary(run: (input: Run) => Promise<void>) {
  if (process.env.M2_LOCAL !== '1' || process.env.PLAYWRIGHT_NO_COPY_PROMPT !== '1')
    throw Error('请从本机 M2 联调入口运行')
  const child = spawn(PYTHON, ['-B', '-m', 'tests.m2.live'], {
    cwd: ROOT,
    detached: true,
    stdio: ['pipe', 'pipe', 'ignore'],
    env: { PATH: process.env.PATH, HOME: process.env.HOME, PYTHONPATH: ROOT, M2_LOCAL: '1' },
  })
  const stopped = once(child, 'close')
  const reader = createInterface({ input: child.stdout })
  let failure = ''
  reader.on('line', (line) => {
    const match = FAILURE.exec(line)
    if (match?.[1]) failure = match[1]
  })
  try {
    const input = await Promise.race([
      firstFrame(reader),
      timeout(STARTUP_MS, '本地栈或接口验收超时'),
      stopped.then(() => {
        throw Error('本地栈或接口验收失败')
      }),
    ])
    await Promise.race([run(input), timeout(UI_MS, '资料库页面操作超时')])
  } finally {
    child.stdin.end()
    const [status] = await Promise.race([stopped, timeout(CLEANUP_MS, '隔离栈清理超时')])
    reader.close()
    if (failure) throw Error('本地联调未通过 ' + failure)
    expect(status).toBe(0)
  }
}
