// 只对隔离的本地会话执行真实插件、工具守卫和模拟出站测试。
// 不持久化会话、图片或追踪，不为浏览器模拟任何接口。
import { spawn, spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { channel } from 'node:diagnostics_channel'
import { once } from 'node:events'
import type { ClientRequest } from 'node:http'
import { resolve } from 'node:path'

import { type Browser, type BrowserContext, expect, type Page, test } from '@playwright/test'

const ASSETS = ['bootstrap', 'modules', 'dsh-ui', 'client', 'host'].map((name) => '/assets/' + name + '.js')
const ROOT = resolve(process.cwd(), '../..')
const PYTHON = process.env.M0_PYTHON ?? 'python3'
const PREVIEW = '/api/projects/project-01/previews'
const QUERY = { projectId: 'project-01', anchorId: 'anchor-01', revision: 1 }
const ANCHORS = [
  { id: 'anchor-01', page: 1, box: { x0: 0.08, y0: 0.2, x1: 0.92, y1: 0.26 } },
  { id: 'anchor-02', page: 2, box: { x0: 0.08, y0: 0.1, x1: 0.92, y1: 0.16 } },
] as const

function originOf(value: string | undefined): string {
  if (!value || !/^http:\/\/127\.0\.0\.1:\d+$/.test(value)) throw Error('缺少本轮回环地址')
  return new URL(value).origin
}

async function lockOrigin(context: BrowserContext, origin: string) {
  let blocked = 0
  await context.route('**/*', async (route) => {
    if (new URL(route.request().url()).origin === origin) return route.continue()
    blocked++
    await route.abort()
  })
  await context.routeWebSocket('**/*', async (socket) => {
    if (new URL(socket.url()).origin === origin.replace('http:', 'ws:')) {
      socket.connectToServer()
      return
    }
    blocked++
    await socket.close()
  })
  return () => expect(blocked).toBe(0)
}

async function isolated(
  browser: Browser,
  mode: 'preview' | 'stage_conflict',
  exercise: (page: Page, origin: string) => Promise<void>,
) {
  const child = spawn(PYTHON, ['-B', 'tests/conftest.py'], {
    cwd: ROOT,
    env: { PATH: process.env.PATH, PYTHONPATH: ROOT, M0_FIXTURE: mode },
    stdio: ['pipe', 'pipe', 'ignore'],
  })
  const secret = randomBytes(32).toString('hex')
  const stopped = once(child, 'exit')
  let context: BrowserContext | undefined
  try {
    child.stdin.end(secret)
    const [line] = await Promise.race([
      once(child.stdout, 'data', { signal: AbortSignal.timeout(15000) }),
      stopped.then(() => {
        throw Error('本地隔离夹具启动失败')
      }),
    ])
    const origin = originOf(String(line).trim())
    context = await browser.newContext({ baseURL: origin, serviceWorkers: 'block' })
    const checkNetwork = await lockOrigin(context, origin)
    await context.addCookies([
      { name: 'session', value: secret, url: origin, httpOnly: true, sameSite: 'Lax' },
    ])
    await exercise(await context.newPage(), origin)
    checkNetwork()
  } finally {
    child.kill('SIGTERM')
    await context?.close()
    await stopped
  }
}

async function verifyPosition(page: Page, entry: (typeof ANCHORS)[number]) {
  const paper = page.getByTestId('preview-page')
  const marker = page.getByTestId('preview-highlight')
  await expect(paper).toHaveAttribute('data-page', String(entry.page))
  await expect(marker).toBeVisible()
  const frame = await paper.boundingBox()
  const rect = await marker.boundingBox()
  if (!frame || !rect) throw Error('无法读取页面或高亮位置')
  const { x0, x1, y0, y1 } = entry.box
  const errors = [
    rect.x - frame.x - x0 * frame.width,
    rect.y - frame.y - y0 * frame.height,
    rect.width - (x1 - x0) * frame.width,
    rect.height - (y1 - y0) * frame.height,
  ]
  for (const error of errors) expect(Math.abs(error)).toBeLessThanOrEqual(1)
}

async function openAnchor(page: Page, entry: (typeof ANCHORS)[number]) {
  const pending = page.waitForResponse((response) => {
    const url = new URL(response.url())
    return url.pathname === PREVIEW && url.searchParams.get('anchorId') === entry.id
  })
  await page.getByTestId('clause-' + entry.id).click()
  const response = await pending
  expect(response.status()).toBe(200)
  expect(response.request().method()).toBe('GET')
  expect(response.headers()['cache-control']).toBe('private, no-store')
  const params = new URL(response.url()).searchParams
  expect(params.size === 2 && params.get('revision') === '1').toBe(true)
  const body: unknown = await response.json()
  if (!body || typeof body !== 'object' || !('imageBase64' in body)) throw Error('预览结构错误')
  const { imageBase64, ...fields } = body
  if (typeof imageBase64 !== 'string') throw Error('图片格式错误')
  expect(fields).toEqual({ anchorId: entry.id, revision: 1, bbox: entry.box, page: entry.page })
  const check = spawnSync(PYTHON, ['-B', 'tests/test_poc.py', String(entry.page)], {
    input: Buffer.from(imageBase64, 'base64'),
    cwd: ROOT,
    timeout: 15000,
    stdio: ['pipe', 'ignore', 'ignore'],
  })
  expect(check.status, '服务端水印或原文定位错误').toBe(0)
  await verifyPosition(page, entry)
  const displayed = await page.getByTestId('preview-page').evaluate(async (element, source) => {
    const image = element instanceof HTMLImageElement ? element : element.querySelector('img')
    if (!image) return false
    await image.decode()
    return image.currentSrc === 'data:image/png;base64,' + source
  }, imageBase64)
  expect(displayed, '页面应展示同一张已加水印的服务器图片').toBe(true)
}

function checkCsp(value: string | undefined) {
  const directives = new Map(
    (value ?? '').split(';').map((text) => {
      const [key, ...values] = text.trim().split(/\s+/)
      return [key, values] as const
    }),
  )
  expect(directives.get('default-src')).toEqual(["'none'"])
  expect(directives.get('script-src')).toEqual(["'self'"])
  expect(directives.get('connect-src')).toEqual(["'self'"])
  expect(directives.get('style-src')).toEqual(["'unsafe-inline'"])
  expect(directives.get('img-src')).toEqual(['data:'])
}

test('@P1 在真实插件中按两处锚点定位带水印页面', async ({ browser }) => {
  await isolated(browser, 'preview', async (page) => {
    const loaded: string[] = []
    let invalid = 0
    await page.addInitScript(() => {
      document.addEventListener('securitypolicyviolation', () => console.error('M0_CSP_BLOCK'))
    })
    page.on('console', (msg) => {
      if (msg.text() === 'M0_CSP_BLOCK') invalid++
    })
    page.on('pageerror', () => invalid++)
    page.on('response', (item) => {
      const path = new URL(item.url()).pathname
      if (path === '/' || path === PREVIEW) return
      if (
        item.status() !== 200 ||
        !/^(application|text)\/javascript\b/.test(item.headers()['content-type'] ?? '')
      )
        invalid++
      loaded.push(path)
    })
    const response = await page.goto('/')
    checkCsp(response?.headers()['content-security-policy'])
    expect(response?.headers()['content-type']).toMatch(/^text\/html\b/)
    expect(response?.status()).toBe(200)
    await expect(page.locator('[data-dsh-ready="true"]')).toBeVisible()
    for (const width of [1440, 1280]) {
      await page.setViewportSize({ width, height: 900 })
      for (const entry of ANCHORS) await openAnchor(page, entry)
    }
    expect(invalid).toBe(0)
    expect([...new Set(loaded)].sort()).toEqual([...ASSETS].sort())
    await page.context().clearCookies()
    for (const path of ['/', ...ASSETS]) {
      const denied = await page.request.get(path, { maxRedirects: 0 })
      expect(denied.status()).toBe(401)
    }
  })
})

async function report(scenario: string, executed: number, requests: number) {
  const receiver = originOf(process.env.M0_RECEIVER_URL)
  const response = await fetch(receiver + '/case', {
    method: 'POST',
    redirect: 'error',
    signal: AbortSignal.timeout(3000),
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ case: scenario, executed, requests }),
  })
  expect(response.status).toBe(204)
}

const TOOL_CASES = [
  ['preview_ok', 200],
  ['unauthenticated', 401],
  ['stage_conflict', 409],
  ['not_allowed', 403],
  ['document_input', 403],
] as const
const OUTBOUND_CASES = ['outbound_ok', 'no_key', 'offline', 'disconnected', 'ledger_failure'] as const

async function exerciseTool(browser: Browser, scenario: (typeof TOOL_CASES)[number], count: () => number) {
  const [name, status] = scenario
  const before = count()
  let checks = 0
  const { createGuardDriver } = await import('../../apps/web/src/adapters/guard')
  await isolated(browser, name === 'stage_conflict' ? name : 'preview', async (page, origin) => {
    if (name === 'unauthenticated') await page.context().clearCookies()
    const authorize = async (query: typeof QUERY, signal: AbortSignal) => {
      signal.throwIfAborted()
      expect(query).toEqual(QUERY)
      checks++
      const result = await page.request.get(PREVIEW, {
        params: { anchorId: query.anchorId, revision: query.revision },
        headers: { Origin: origin },
        maxRedirects: 0,
      })
      signal.throwIfAborted()
      return result.status()
    }
    const driver = await createGuardDriver()
    try {
      const result = await driver.invoke(
        name === 'not_allowed' ? 'export' : 'preview',
        QUERY,
        name === 'document_input' ? undefined : authorize,
      )
      expect(result.guarded).toBe(true)
      expect(checks).toBe(name === 'not_allowed' || name === 'document_input' ? 0 : 1)
      expect(result.status).toBe(status)
      expect(result.allowed).toBe(status === 200)
      if (status === 200) {
        expect(result.postExecuted && result.observed).toBe(true)
      }
      await report(name, Number(result.allowed && result.status === 200), count() - before)
    } finally {
      await driver.dispose()
    }
  })
}

test('@P2 核对真实工具执行、模拟出站与离线', async ({ browser }) => {
  const receiver = originOf(process.env.M0_RECEIVER_URL)
  test.setTimeout(120000)
  const { runOutboundProbe } = await import('../../apps/web/src/adapters/guard')
  let attempts = 0
  let external = 0
  const observe = (event: unknown) => {
    const { request } = event as { request: { origin: string; path: string } }
    if (request.origin !== receiver) external++
    if (request.path === '/outbound') attempts++
  }
  const network = channel('undici:request:create')
  const http = channel('http.client.request.start')
  const inspect = (event: unknown) => {
    const { request } = event as { request: ClientRequest }
    if (request.host !== '127.0.0.1') external++
    if (request.path === '/outbound') attempts++
  }
  network.subscribe(observe)
  http.subscribe(inspect)
  try {
    for (const scenario of TOOL_CASES) await exerciseTool(browser, scenario, () => attempts)
    expect(attempts).toBe(0)
    for (const name of OUTBOUND_CASES) {
      const before = attempts
      const actual = await runOutboundProbe(name)
      expect(actual.requests).toBe(attempts - before)
      await report(name, actual.executed, attempts - before)
    }
    expect(external).toBe(0)
  } finally {
    network.unsubscribe(observe)
    http.unsubscribe(inspect)
  }
})
