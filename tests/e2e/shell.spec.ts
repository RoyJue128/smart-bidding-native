// 在本次独立栈上验证登录、项目、同阶段拦截与任务续接。
// 只通过匿名管道接收临时身份。禁止外联、持久化会话、跟踪及截图。
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { resolve } from 'node:path'
import { createInterface } from 'node:readline'

import { type BrowserContext, expect, type Page, type Response, test } from '@playwright/test'

const ROOT = resolve(process.cwd(), '../..')
const PYTHON = resolve(ROOT, 'apps/api/.venv/bin/python')
const STARTUP_MS = 240_000
const CLEANUP_MS = 90_000
const TEST_MS = 450_000
const FAILURE =
  /^\{"failure": "((?:live|leases|scenarios|server|local_stack|test_rls|init_account):\d{1,3})"\}$/
const TITLE = '界面验收项目'
const RESUME = '页面任务恢复'
const LOGIN = '/login'
const PROJECTS = '/api/projects'

interface Run {
  origin: string
  account: string
  password: string
  running: number
}

function decode(line: string): object {
  try {
    const value: unknown = JSON.parse(line)
    if (value && typeof value === 'object' && !Array.isArray(value)) return value
  } catch {
    throw Error('验收管道内容无法解析')
  }
  throw Error('验收管道缺少对象')
}

function parseRun(line: string): Run {
  const value = decode(line)
  if (
    !('origin' in value && typeof value.origin === 'string') ||
    !('account' in value && typeof value.account === 'string') ||
    !('password' in value && typeof value.password === 'string') ||
    !('running' in value && typeof value.running === 'number')
  )
    throw Error('缺少本轮验收参数')
  const { origin, account, password, running } = value
  return { origin, account, password, running }
}

function validate(run: Run) {
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(run.origin) || new URL(run.origin).origin !== run.origin)
    throw Error('非本轮回环地址')
  if (
    !run.account.endsWith('@example.com') ||
    run.password.length < 12 ||
    !Number.isSafeInteger(run.running) ||
    run.running < 1
  )
    throw Error('合成夹具不完整')
}

async function guard(context: BrowserContext, origin: string) {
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

async function timeout(ms: number, reason: string): Promise<never> {
  await once(AbortSignal.timeout(ms), 'abort')
  throw Error(reason)
}

function responseFor(page: Page, path: string, method = 'GET') {
  return page.waitForResponse((response) => {
    const url = new URL(response.url())
    return url.pathname + url.search === path && response.request().method() === method
  })
}

async function style(page: Page, pending: Promise<Response>) {
  const css = await pending
  expect(css.status()).toBe(200)
  expect(css.headers()['content-type']).toContain('text/css')
  await expect
    .poll(() =>
      page.evaluate(
        (url) =>
          Array.from(document.styleSheets).some((sheet) => sheet.href === url && sheet.cssRules.length > 0),
        css.url(),
      ),
    )
    .toBe(true)
}

async function submit(page: Page, password: string) {
  try {
    await page.getByLabel('登录密码').fill(password)
    const pending = responseFor(page, LOGIN, 'POST')
    await page.getByRole('button', { name: '登录工作台' }).click()
    return (await pending).status()
  } catch {
    throw Error('登录表单操作未完成')
  }
}

async function signIn(page: Page, run: Run) {
  const publicCss = responseFor(page, '/login?asset=theme')
  await page.goto(run.origin + '/projects')
  await expect(page).toHaveURL(run.origin + LOGIN)
  await style(page, publicCss)
  try {
    await page.getByLabel('内部工作账号').fill(run.account)
  } catch {
    throw Error('账号输入未完成')
  }
  expect(await submit(page, randomUUID())).toBe(401)
  await expect(page.getByRole('alert')).toContainText('重试')
  await expect(page).toHaveURL(run.origin + LOGIN)
  await expect(page.getByLabel('登录密码')).toHaveValue('')
  const css = responseFor(page, '/assets/theme.css')
  expect(await submit(page, run.password)).toBe(200)
  await expect(page).toHaveURL(run.origin + '/projects')
  await style(page, css)
}

async function createProject(page: Page, origin: string) {
  const main = page.getByRole('main')
  const search = main.getByRole('searchbox', { name: '搜索项目名称或编号' })
  const other = main.getByRole('link', { name: '甲组第一次验收' })
  await expect(other).toBeVisible()
  await search.fill(RESUME)
  await expect(other).toHaveCount(0)
  await expect(main.getByRole('link', { name: RESUME })).toBeVisible()
  await search.clear()
  await expect(other).toBeVisible()
  await main.getByRole('button', { name: '新建投标项目' }).click()
  const dialog = page.getByRole('dialog', { name: '新建投标项目' })
  await dialog.getByLabel('项目名称').fill(TITLE)
  await dialog.getByLabel('开标时间').fill('2099-07-20T16:00')
  const [created] = await Promise.all([
    responseFor(page, PROJECTS, 'POST'),
    dialog.getByRole('button', { name: '创建项目' }).click(),
  ])
  expect(created.status()).toBe(202)
  await expect(page).toHaveURL(/\/projects\/[1-9]\d*$/)
  // 首次回执已被页面消费。对同一服务重放原请求体，按幂等回执独立核对首次跳转目标。
  const input = created.request().postDataBuffer()
  if (!input || created.url() !== origin + PROJECTS) throw Error('缺少同源建项请求')
  const replay = await page.request.post(origin + PROJECTS, {
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    data: input,
    maxRedirects: 0,
  })
  expect(replay.status()).toBe(202)
  const receipt: unknown = await replay.json()
  if (!receipt || typeof receipt !== 'object' || !('id' in receipt)) throw Error('缺少项目回执')
  if (typeof receipt.id !== 'number' || !Number.isSafeInteger(receipt.id)) throw Error('项目代号无效')
  const path = '/projects/' + receipt.id
  await expect(page).toHaveURL(origin + path)
  await page.reload()
  await expect(page).toHaveURL(origin + path)
  await expect(page.getByRole('heading', { name: TITLE, level: 1 })).toBeVisible()
  await page.getByRole('button', { name: '展开侧栏' }).click()
  return path
}

async function locked(page: Page, origin: string, path: string, number: 1 | 6) {
  const stages = page.getByRole('navigation', { name: '阶段推进' })
  const stage = path + '/stages/' + number
  const api = responseFor(page, '/api' + stage)
  await stages
    .getByRole('button', { name: number === 1 ? '阶段 1 · 招标解读' : '阶段 6 · 合规审查' })
    .click()
  const ui = await api
  expect(ui.status()).toBe(409)
  const problem: unknown = await ui.json()
  expect(problem).toMatchObject({ code: 'STAGE_CONFLICT' })
  await expect(page.getByRole('alert')).toContainText('当前阶段尚未开放，请先完成前置步骤。')
  await page.getByRole('button', { name: '关闭阶段提示' }).click()
  await expect(page).toHaveURL(origin + path)
  const direct = await page.request.get(origin + stage, { maxRedirects: 0 })
  expect(direct.status()).toBe(409)
  expect(await direct.json()).toEqual(problem)
  const assistant = await page.request.post(origin + '/api' + path + '/assistant-requests', {
    headers: { Origin: origin },
    maxRedirects: 0,
    data: { requestId: randomUUID(), revision: 1, stage: number, skill: 'direct-export' },
  })
  expect(assistant.status()).toBe(409)
  expect(await assistant.json()).toEqual(problem)
}

async function resume(page: Page, run: Run) {
  await page.getByRole('combobox', { name: '切换当前投标项目' }).selectOption({ label: RESUME })
  await expect(page.getByRole('heading', { name: RESUME, level: 1 })).toBeVisible()
  const toggle = page.getByRole('button', { name: 'DeepSeek 助手' })
  const panel = page.getByRole('complementary', { name: 'DeepSeek 助手' })
  await toggle.click()
  await expect(panel).toBeHidden()
  await toggle.click()
  await expect(panel.getByRole('tab', { name: '对话' })).toBeVisible()
  await expect(panel.getByLabel('助手消息')).toBeDisabled()
  await panel.getByRole('tab', { name: '任务' }).click()
  const list = panel.getByRole('region', { name: '任务列表' })
  const task = list.getByRole('article', { name: '任务 ' + run.running, exact: true })
  const url = '/api/jobs/' + run.running
  const cancel = responseFor(page, url + '/cancellations', 'POST')
  await task.getByRole('button', { name: '取消任务' }).click()
  expect((await cancel).status()).toBe(200)
  await expect(task).toContainText('已取消')
  const retry = responseFor(page, url + '/retries', 'POST')
  await task.getByRole('button', { name: '重试任务' }).click()
  expect((await retry).status()).toBe(202)
  await expect
    .poll(async () => {
      const latest = await page.request.get(run.origin + url, { maxRedirects: 0 })
      expect(latest.status()).toBe(200)
      return latest.json() as Promise<unknown>
    })
    .toMatchObject({ id: run.running, status: 'succeeded', progress: 100 })
  await page.reload()
  await panel.getByRole('tab', { name: '任务' }).click()
  await list.getByRole('button', { name: '刷新' }).click()
  await expect(task).toHaveCount(1)
  await expect(task).toContainText('已完成')
  await expect(task.getByRole('button')).toHaveCount(0)
  await expect(task.getByRole('button', { name: '重试任务' })).toHaveCount(0)
}

async function exercise(page: Page, run: Run) {
  validate(run)
  page.setDefaultTimeout(10_000)
  const check = await guard(page.context(), run.origin)
  await page.setViewportSize({ width: 1280, height: 900 })
  await test.step('登录失败后重试', () => signIn(page, run))
  const path = await test.step('建项刷新', () => createProject(page, run.origin))
  await locked(page, run.origin, path, 1)
  await locked(page, run.origin, path, 6)
  await test.step('任务取消与重试', () => resume(page, run))
  check()
}

test.beforeAll(() => {
  if (process.env.M1_LOCAL !== '1' || process.env.PLAYWRIGHT_NO_COPY_PROMPT !== '1')
    throw Error('请从本机 M1 联调入口运行')
})

test('@M1 双组织、任务复核与真实登录建项', async ({ page }) => {
  test.setTimeout(TEST_MS)
  const child = spawn(PYTHON, ['-B', '-m', 'tests.m1.live'], {
    cwd: ROOT,
    detached: true,
    stdio: ['pipe', 'pipe', 'ignore'],
    env: { PATH: process.env.PATH, HOME: process.env.HOME, PYTHONPATH: ROOT, M1_LOCAL: '1' },
  })
  const stopped = once(child, 'close')
  const reader = createInterface({ input: child.stdout })
  let failure = ''
  let pageError: unknown
  reader.on('line', (line) => {
    const match = FAILURE.exec(line)
    if (match?.[1]) failure = match[1]
  })
  try {
    const [raw] = await Promise.race([
      once(reader, 'line', { signal: AbortSignal.timeout(STARTUP_MS) }),
      stopped.then(() => {
        throw Error('本地栈或接口验收失败')
      }),
    ])
    if (typeof raw !== 'string') throw Error('未收到验收参数')
    await Promise.race([exercise(page, parseRun(raw)), timeout(90_000, '页面操作超时')])
  } catch (error) {
    pageError = error
  } finally {
    child.stdin.end()
    const [status] = await Promise.race([stopped, timeout(CLEANUP_MS, '本轮隔离栈清理超时')])
    reader.close()
    if (pageError && failure)
      throw new AggregateError([pageError], '本地联调未通过 ' + failure, { cause: pageError })
    if (pageError) throw pageError
    if (failure) throw Error('本地联调未通过 ' + failure)
    expect(status).toBe(0)
  }
})
