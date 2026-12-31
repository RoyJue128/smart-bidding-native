// 用限时匿名管道把隔离项目交给本轮页面，服务端核对真实下载与正式排版。
// 不回显身份、正文、草稿和原始错误，准备或清理失败均须报错。
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'

import { expect } from '@playwright/test'

const ROOT = resolve(process.cwd(), '../..')
const KEYS = ['origin', 'account', 'password', 'project', 'hard'] as const
const WAIT = 360_000
const CLOSE = 90_000
const FAULT = /^\{"failure": "([a-z_]{1,30}:\d{1,3}(?:\/[a-z_]{1,30}:\d{1,3}){0,3})"\}$/
export type Trial = Record<(typeof KEYS)[number], string>
export type Verify = (request: string, digest: string) => Promise<string>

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
    throw Error('无法解析排版验收输入')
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
    ![trial.project, trial.hard].every((value) => /^[1-9]\d*$/.test(value)) ||
    trial.project === trial.hard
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
  if (location) throw Error('排版验收失败 ' + location[1])
  return line.value
}

function start() {
  if (process.env.M6_LOCAL !== '1' || process.env.PLAYWRIGHT_NO_COPY_PROMPT !== '1')
    throw Error('请从 M6 本机入口运行')
  return spawn(resolve(ROOT, 'apps/api/.venv/bin/python'), ['-B', '-m', 'tests.m6.browser'], {
    cwd: ROOT,
    stdio: ['pipe', 'pipe', 'ignore'],
    env: {
      PATH: process.env.PATH,
      HOME: process.env.HOME,
      PYTHONPATH: ROOT,
      M6_LOCAL: '1',
      HF_HUB_OFFLINE: '1',
      TRANSFORMERS_OFFLINE: '1',
    },
  })
}

function evidence(frame: string, digest: string) {
  const pattern = /^([a-f0-9]{64}):([a-z0-9-]{1,64}):([1-9][0-9]*):([1-9][0-9]*):([1-9][0-9]*)$/
  const fields = pattern.exec(frame)
  if (!fields || fields[1] !== digest) throw Error('导出的草稿与复验版本不符')
  return (
    '缺少附件 · 章节 ' +
    fields[2] +
    ' · 资料 ' +
    fields[3] +
    ' · 版本 ' +
    fields[4] +
    ' · 原件第 ' +
    fields[5] +
    ' 页'
  )
}

/** 页面提交阶段确认后，使用当前授权项目的冻结清单核对漏页显示。 */
export async function withLayout(
  run: (trial: Trial, verify: Verify, change: (kind: 'image' | 'text') => Promise<string>) => Promise<void>,
) {
  const child = start()
  const closed = once(child, 'close')
  const stream = createInterface({ input: child.stdout })
  const lines = stream[Symbol.asyncIterator]()
  let location = ''
  stream.on('line', (line) => {
    const fault = FAULT.exec(line)
    if (fault?.[1]) location = fault[1]
  })
  let checked = false
  try {
    const trial = parse(await read(lines))
    const verify: Verify = async (request, digest) => {
      expect(checked).toBe(false)
      if (!/^[a-f0-9-]{36}$/.test(request)) throw Error('阶段确认缺少请求号')
      child.stdin.write('1' + request)
      const marker = evidence(await read(lines), digest)
      checked = true
      return marker
    }
    await run(trial, verify, async (kind) => {
      expect(checked).toBe(true)
      child.stdin.write(kind === 'image' ? '2' : '4')
      const result = await read(lines)
      if (kind === 'image') expect(result).toBe('changed')
      else expect(result).toMatch(/^[a-z0-9-]{1,64}$/)
      return result
    })
    expect(checked).toBe(true)
    child.stdin.end('3')
  } finally {
    if (!child.stdin.writableEnded) child.stdin.end()
    const [code] = await Promise.race([closed, timeout(CLOSE)])
    stream.close()
    if (location) throw Error('排版实物核对失败 ' + location)
    expect(code).toBe(0)
  }
}
