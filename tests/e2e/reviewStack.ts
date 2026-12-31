// 用限时匿名管道把隔离项目交给本轮页面，服务端核对真实下载与正式终审。
// 不回显身份、正文、草稿和原始错误，准备或清理失败均须报错。
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'

import { expect, type Locator, type Page } from '@playwright/test'

const ROOT = resolve(process.cwd(), '../..')
const KEYS = ['origin', 'account', 'password', 'project', 'control', 'clean'] as const
const WAIT = 360_000
const CLOSE = 90_000
const FAULT = /^\{"failure": "([a-z_]{1,30}:\d{1,3}(?:\/[a-z_]{1,30}:\d{1,3}){0,3})"\}$/
export type Trial = Record<(typeof KEYS)[number], string>
type Scene = 'review' | 'offline' | 'visual' | 'controls'
export type Verify = (command: 'B' | 'R' | 'P' | 'A' | 'S' | 'C' | 'Z' | 'M' | 'T') => Promise<string>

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
    throw Error('无法解析终审验收输入')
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
    !/^\d+$/.test(trial.clean) ||
    ![trial.project, trial.control].every((value) => /^[1-9]\d*$/.test(value)) ||
    trial.project === trial.control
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
  if (location) throw Error('终审验收失败 ' + location[1])
  return line.value
}

function start(scene: Scene) {
  if (process.env.M7_LOCAL !== '1' || process.env.PLAYWRIGHT_NO_COPY_PROMPT !== '1')
    throw Error('请从 M7 本机入口运行')
  return spawn(resolve(ROOT, 'apps/api/.venv/bin/python'), ['-B', '-m', 'tests.m7.browser'], {
    cwd: ROOT,
    stdio: ['pipe', 'pipe', 'ignore'],
    env: {
      PATH: process.env.PATH,
      HOME: process.env.HOME,
      PYTHONPATH: ROOT,
      M7_LOCAL: '1',
      M7_SCENE: scene,
      HF_HUB_OFFLINE: '1',
      TRANSFORMERS_OFFLINE: '1',
    },
  })
}

/** 保持同一浏览器和服务，逐个屏障等候第二会话的实库核验。 */
export async function withReview(scene: Scene, run: (trial: Trial, verify: Verify) => Promise<void>) {
  const child = start(scene)
  const closed = once(child, 'close')
  const stream = createInterface({ input: child.stdout })
  const lines = stream[Symbol.asyncIterator]()
  let fault = ''
  stream.on('line', (line) => {
    const match = FAULT.exec(line)
    if (match?.[1]) fault = match[1]
  })
  let failure: unknown
  try {
    const trial = parse(await read(lines))
    await run(trial, async (command) => {
      child.stdin.write(command)
      return read(lines)
    })
    child.stdin.end('X')
  } catch (error) {
    failure = error
  } finally {
    if (!child.stdin.writableEnded) child.stdin.end()
    const [code] = await Promise.race([closed, timeout(CLOSE)])
    stream.close()
    if (failure) throw failure
    if (code !== 0 && fault) throw Error('终审核对失败 ' + fault)
    expect(code).toBe(0)
  }
}

/** 按可访问名称限定唯一按钮，排除助手或隐藏对话框内的同名控件。 */
export function button(host: Page | Locator, name: string) {
  return host.getByRole('button', { name, exact: true })
}

/** 仅提交临时成员。定位失败时不得把输入内容带入测试输出。 */
export async function login(page: Page, trial: Trial) {
  await page.goto(trial.origin + '/login')
  try {
    await page.getByLabel('内部工作账号').fill(trial.account)
    await page.getByLabel('登录密码').fill(trial.password)
    await button(page, '登录工作台').click()
  } catch {
    throw Error('临时成员登录失败')
  }
  await expect(page).toHaveURL(trial.origin + '/projects')
}
