// 阶段二页面独占临时栈。仅经匿名管道接收本轮身份和内存 CSV。
// 不输出子进程原始消息，关闭页面后等待数据库复读和临时资源回收。
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'

import { expect, type Locator, type Response } from '@playwright/test'

import { MATCH } from '../../apps/web/src/adapters/matchSchemas.ts'

const ROOT = resolve(process.cwd(), '../..')
const KEYS = ['origin', 'account', 'password', 'prices', 'project', 'report', 'version'] as const
const MAX_LINE = 100_000
const START_MS = 360_000
const STOP_MS = 90_000
const BROWSER_MS = 420_000
export type Trial = Record<(typeof KEYS)[number], string>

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

function input(raw: string): Trial {
  if (raw.length > MAX_LINE) throw Error('本轮输入超限')
  const run: unknown = JSON.parse(raw)
  if (!valid(run)) throw Error('缺少本轮专用参数')
  if (!/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(run.origin) || new URL(run.origin).origin !== run.origin)
    throw Error('需在本机隔离栈验证')
  if (
    ![run.project, run.report, run.version].every((id) => /^[1-9]\d*$/.test(id)) ||
    !run.account.endsWith('@example.com') ||
    run.password.length < 12
  )
    throw Error('验收身份或项目错误')
  const csv = Buffer.from(run.prices, 'base64')
  if (
    csv.toString('base64') !== run.prices ||
    !csv.toString().startsWith('itemName,qty,unitPriceWan,role\r\n')
  )
    throw Error('报价样本不完整')
  return run
}

async function timeout(ms: number, label: string): Promise<never> {
  await once(AbortSignal.timeout(ms), 'abort')
  throw Error(label)
}

function ready(stream: ReturnType<typeof createInterface>) {
  return new Promise<Trial>((accept, reject) => {
    stream.once('line', (line) => {
      try {
        accept(input(line))
      } catch {
        reject(Error('本轮临时栈初始化失败'))
      }
    })
    stream.once('close', () => reject(Error('未收到临时栈输入')))
  })
}

/** 运行真实浏览器回调，成功后通知服务端从另一成员的事务验证结果。 */
export async function withMatching(run: (trial: Trial) => Promise<void>) {
  if (process.env.M4_LOCAL !== '1' || process.env.PLAYWRIGHT_NO_COPY_PROMPT !== '1')
    throw Error('请通过 M4 本机入口运行')
  const child = spawn(resolve(ROOT, 'apps/api/.venv/bin/python'), ['-B', '-m', 'tests.m4.browser'], {
    cwd: ROOT,
    stdio: ['pipe', 'pipe', 'ignore'],
    detached: true,
    env: {
      PATH: process.env.PATH,
      HOME: process.env.HOME,
      PYTHONPATH: ROOT,
      M4_LOCAL: '1',
      HF_HUB_OFFLINE: '1',
      TRANSFORMERS_OFFLINE: '1',
    },
  })
  const stopped = once(child, 'close')
  const stream = createInterface({ input: child.stdout })
  let location = ''
  stream.on('line', (line) => {
    const hit = /^\{"failure": "([a-z_]{1,30}:\d{1,3}(?:\/[a-z_]{1,30}:\d{1,3}){0,3})"\}$/.exec(line)
    if (hit?.[1]) location = hit[1]
  })
  let finished = false
  try {
    const trial = await Promise.race([ready(stream), timeout(START_MS, '临时栈准备超时')])
    await Promise.race([run(trial), timeout(BROWSER_MS, '材料匹配页面超时')])
    finished = true
  } finally {
    child.stdin.end(finished ? '1' : '')
    const [code] = await Promise.race([stopped, timeout(STOP_MS, '临时栈回收超时')])
    stream.close()
    if (location) throw Error('阶段二回读失败 ' + location)
    expect(code).toBe(0)
  }
}

/** 二次打开时读取真实表单，核对证书与合同的专用字段没有串用。 */
export async function checkRefill(dialog: Locator, report: string, code: string) {
  for (const name of [report, code]) await expect(dialog.getByRole('checkbox', { name })).toBeChecked()
  const cert = dialog.getByRole('article', { name: report })
  await expect(cert.getByLabel('材料用途')).toHaveValue('certificate')
  await expect(cert.getByLabel('签约日期')).toHaveCount(0)
  const contract = dialog.getByRole('article', { name: code })
  await expect(contract.getByLabel('材料用途')).toHaveValue('contract')
  await expect(contract.getByLabel('签约日期')).toHaveValue('2024-06-18')
  await expect(contract.getByLabel('电压等级（kV）')).toHaveValue('110')
  await expect(contract.getByLabel('业务范围')).toHaveValue('输电线路无人机巡检系统销售')
}

/** 对照实际请求、排队回执和页面首次重读。只允许合同带补录列，版本不得错位。 */
export async function checkBinding(result: Response, receipt: Response, trial: Trial) {
  expect(result.status()).toBe(200)
  const parsed = MATCH.safeParse(await result.json())
  if (!parsed.success) throw Error('选材后的匹配响应未通过页面契约校验')
  const { revision, job, materials } = parsed.data
  expect(await receipt.json()).toEqual({ id: Number(trial.project), revision, job })
  expect(materials).toHaveLength(2)
  const cert = { purpose: 'certificate', id: Number(trial.report), revision: Number(trial.version) }
  const contract = materials.find((row) => row.purpose === 'contract')
  expect(contract).toMatchObject({
    signedDate: '2024-06-18',
    voltageKv: '110',
    scope: '输电线路无人机巡检系统销售',
  })
  expect(materials).toEqual(expect.arrayContaining([cert, contract]))
  const sent: unknown = receipt.request().postDataJSON()
  expect(sent).toMatchObject({
    confirmed: true,
    revision: revision - 1,
    materials: expect.arrayContaining([cert, contract]),
  })
}
