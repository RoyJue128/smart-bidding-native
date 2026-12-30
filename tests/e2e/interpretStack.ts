// 以匿名管道收集同一真实栈的验收阶段，再将同源地址及内存文件交给浏览器。
// 禁止复用登录态或打印进程输出。缺失任何阶段、非零退出或超时均判失败。
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'

import { expect } from '@playwright/test'

const ROOT = resolve(process.cwd(), '../..')
const PYTHON = resolve(ROOT, 'apps/api/.venv/bin/python')
const WAIT_MS = 900_000
const UI_MS = 540_000
const CLEAN_MS = 100_000
const MAX_FRAME = 4_000_000
const STEPS = [
  ['isolation', '双组织与版本隔离'],
  ['restart', '受控失败、真实重启、原任务续接及旧版拒绝'],
  ['limits', '受控 OCR 与候选置信度分界、定位缺失'],
  ['sources', '真实 PDF、DOCX 与纯图本机解析'],
  ['single', '空项目补传和整本人工选包'],
  ['tables', '双包隔离、六表与成员水印原文'],
  ['review', '批量跳过、人工校正、撤销重确认及阶段门禁'],
  ['delta', '补遗重放、同序号新旧定位与存疑消解'],
  ['conflicts', '跨章冲突、规则优先与离线审计'],
  ['leases', '实库跨租约发布、失租拒绝及回收'],
] as const

const KEYS = ['origin', 'account', 'password', 'primary', 'delta'] as const
export type Trial = Record<(typeof KEYS)[number], string>

function isTrial(input: unknown): input is Trial {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return false
  return (
    Object.keys(input).length === KEYS.length &&
    KEYS.every((key) => {
      const value: unknown = Object.getOwnPropertyDescriptor(input, key)?.value
      return typeof value === 'string' && value.length > 0
    })
  )
}

function parse(frame: string): Trial {
  if (frame.length > MAX_FRAME) throw Error('本轮验收帧超限')
  const input: unknown = JSON.parse(frame)
  if (!isTrial(input)) throw Error('本轮验收缺少参数')
  if (
    !/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(input.origin) ||
    new URL(input.origin).origin !== input.origin
  )
    throw Error('仅能使用本轮回环地址')
  if (!input.account.endsWith('@example.com') || input.password.length < 12) throw Error('需要本轮临时账号')
  for (const file of [input.primary, input.delta]) {
    const content = Buffer.from(file, 'base64')
    if (content.toString('base64') !== file || content.subarray(0, 5).toString() !== '%PDF-')
      throw Error('本轮招标文件格式无效')
  }
  return input
}

async function timeout(ms: number, message: string): Promise<never> {
  await once(AbortSignal.timeout(ms), 'abort')
  throw Error(message)
}

function progress(stream: ReturnType<typeof createInterface>) {
  return new Promise<Trial>((resolve, reject) => {
    let index = 0
    function receive(line: string) {
      const phase = STEPS[index]
      if (phase && line === phase[0]) {
        console.log('M3 接口已核验', phase[1])
        index++
        return
      }
      stream.off('line', receive)
      if (phase) return reject(Error('缺少前置验收结果'))
      try {
        resolve(parse(line))
      } catch {
        reject(Error('未收到完整的本轮验收参数'))
      }
    }
    stream.on('line', receive)
  })
}

/** 使用本次专属工作台执行浏览器验收，先关闭管道再等待临时栈回收。 */
export async function withTender(run: (trial: Trial) => Promise<void>) {
  if (process.env.M3_LOCAL !== '1' || process.env.PLAYWRIGHT_NO_COPY_PROMPT !== '1')
    throw Error('请从本机 M3 联调入口运行')
  const child = spawn(PYTHON, ['-B', '-m', 'tests.m3.live'], {
    cwd: ROOT,
    stdio: ['pipe', 'pipe', 'ignore'],
    detached: true,
    env: {
      PATH: process.env.PATH,
      HOME: process.env.HOME,
      PYTHONPATH: ROOT,
      M3_LOCAL: '1',
      HF_HUB_OFFLINE: '1',
      TRANSFORMERS_OFFLINE: '1',
    },
  })
  const stopped = once(child, 'close')
  const stream = createInterface({ input: child.stdout })
  let failure = ''
  let finished = false
  stream.on('line', (line) => {
    const match = /^\{"failure": "((?:[a-z_]{1,30}:\d{1,3}\/)?[a-z_]{1,30}:\d{1,3})"\}$/.exec(line)
    if (match?.[1]) failure = match[1]
  })
  try {
    const trial = await Promise.race([
      progress(stream),
      timeout(WAIT_MS, '本轮接口验收超时'),
      stopped.then(() => {
        throw Error('本地工作台提前关闭')
      }),
    ])
    await Promise.race([run(trial), timeout(UI_MS, '阶段一页面验收超时')])
    finished = true
  } finally {
    child.stdin.end(finished ? '1' : '')
    const [status] = await Promise.race([stopped, timeout(CLEAN_MS, '本地栈回收超时')])
    stream.close()
    if (failure) throw Error('本地联调未通过 ' + failure)
    expect(status).toBe(0)
  }
}
