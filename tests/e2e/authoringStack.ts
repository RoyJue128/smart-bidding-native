// 用限时匿名管道把隔离项目交给本轮页面，回退前由服务端按正式流程确认。
// 不回显身份、正文、草稿和原始错误，准备或清理失败均须报错。
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'

import { expect, type Page, type Response } from '@playwright/test'

const ROOT = resolve(process.cwd(), '../..')
const KEYS = ['origin', 'account', 'password', 'project'] as const
const WAIT = 360_000
const CLOSE = 90_000
const FAULT = /^\{"failure": "([a-z_]{1,30}:\d{1,3}(?:\/[a-z_]{1,30}:\d{1,3}){0,3})"\}$/
export type Trial = Record<(typeof KEYS)[number], string>
export type Prepare = (kind: 'unstarted' | 'active', requestId: string) => Promise<string>

function valid(value: unknown): value is Trial {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  return (
    Object.keys(value).length === KEYS.length &&
    KEYS.every((key) => {
      const entry: unknown = Object.getOwnPropertyDescriptor(value, key)?.value
      return typeof entry === 'string' && entry.length > 0
    })
  )
}

function parse(line: string): Trial {
  let trial: unknown
  try {
    trial = JSON.parse(line)
  } catch {
    throw Error('无法解析章节验收输入')
  }
  if (!valid(trial)) throw Error('临时项目字段不完整')
  if (
    !/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(trial.origin) ||
    new URL(trial.origin).origin !== trial.origin
  )
    throw Error('需要本机回环服务')
  if (
    !trial.account.endsWith('@example.com') ||
    trial.password.length < 12 ||
    !/^[1-9]\d*$/.test(trial.project)
  )
    throw Error('临时成员或项目无效')
  return trial
}

async function timeout(ms: number): Promise<never> {
  await once(AbortSignal.timeout(ms), 'abort')
  throw Error('临时栈等待超时')
}

async function read(lines: AsyncIterator<string>): Promise<string> {
  const line = await Promise.race([lines.next(), timeout(WAIT)])
  if (line.done || line.value.length > 1024) throw Error('管道已关闭或输入超限')
  const location = FAULT.exec(line.value)
  if (location) throw Error('章节验收失败 ' + location[1])
  return line.value
}

function start() {
  if (process.env.M5_LOCAL !== '1' || process.env.PLAYWRIGHT_NO_COPY_PROMPT !== '1')
    throw Error('请从 M5 本机入口运行')
  return spawn(resolve(ROOT, 'apps/api/.venv/bin/python'), ['-B', '-m', 'tests.m5.browser'], {
    cwd: ROOT,
    stdio: ['pipe', 'pipe', 'ignore'],
    env: {
      PATH: process.env.PATH,
      HOME: process.env.HOME,
      PYTHONPATH: ROOT,
      M5_LOCAL: '1',
      HF_HUB_OFFLINE: '1',
      TRANSFORMERS_OFFLINE: '1',
    },
  })
}

/** 依次准备未启动和已启动对照。页面失败时关闭管道，让临时服务完成清理。 */
export async function withAuthoring(run: (trial: Trial, prepare: Prepare) => Promise<string>) {
  const child = start()
  const closed = once(child, 'close')
  const stream = createInterface({ input: child.stdout })
  const lines = stream[Symbol.asyncIterator]()
  let location = ''
  stream.on('line', (line) => {
    const fault = FAULT.exec(line)
    if (fault?.[1]) location = fault[1]
  })
  let phase = 0
  try {
    const trial = parse(await read(lines))
    const prepare: Prepare = async (kind, requestId) => {
      expect(kind).toBe(['unstarted', 'active'][phase])
      phase += 1
      child.stdin.write(String(phase) + requestId)
      const entry = /^(unstarted|active):([1-9][0-9]*)$/.exec(await read(lines))
      if (!entry?.[2] || entry[1] !== kind) throw Error('未收到对应的临时项目')
      return entry[2]
    }
    const finalId = await run(trial, prepare)
    expect(phase).toBe(2)
    child.stdin.end('3' + finalId)
  } finally {
    if (!child.stdin.writableEnded) child.stdin.end()
    const [code] = await Promise.race([closed, timeout(CLOSE)])
    stream.close()
    if (location) throw Error('章节实库检查失败 ' + location)
    expect(code).toBe(0)
  }
}

/** 只观测本次 202 回执对应的真实任务，核对首次状态及轮询成功。 */
export async function trackJob(page: Page, timeout: number, run: () => Promise<Response>) {
  const polls: Response[] = []
  const capture = (r: Response) => {
    if (new URL(r.url()).pathname.startsWith('/api/jobs/')) polls.push(r)
  }
  page.on('response', capture)
  try {
    const receipt = await run()
    const payload: unknown = await receipt.json()
    if (!payload || typeof payload !== 'object' || !('job' in payload) || typeof payload.job !== 'number')
      throw Error('缺少持久任务回执')
    const path = '/api/jobs/' + payload.job
    const snapshots = () => polls.filter((r) => new URL(r.url()).pathname === path)
    await expect
      .poll(
        async () => {
          const last = snapshots().at(-1)
          if (!last) return false
          const state: unknown = await last.json()
          return !!state && typeof state === 'object' && 'status' in state && state.status === 'succeeded'
        },
        { timeout },
      )
      .toBe(true)
    expect(snapshots().length).toBeGreaterThanOrEqual(2)
    expect(await snapshots()[0]?.json()).toMatchObject({
      id: payload.job,
      status: expect.stringMatching(/^(queued|running)$/),
    })
  } finally {
    page.off('response', capture)
  }
}
