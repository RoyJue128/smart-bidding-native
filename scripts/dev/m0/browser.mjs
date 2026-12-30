// 本机实验的真实浏览器驱动。只访问 API 工厂托管的同源页面。
// 会话仅通过父进程匿名管道传入，禁止输出浏览器日志、页面内容或凭证。
import { strict as assert } from 'node:assert'
import { accessSync, constants, realpathSync } from 'node:fs'
import { createRequire } from 'node:module'
import { isAbsolute, join } from 'node:path'
import { hrtime } from 'node:process'

const WEB = new URL('../../../apps/web/', import.meta.url)
const requireLocal = createRequire(new URL('package.json', WEB))
const SYNC = process.env.M0_CLIENT_SYNC === '1'
const CLOCK_TIMEOUT_MS = 30_000
const CONTROL_TIMEOUT_MS = 60_000
const LOAD_TIMEOUT_MS = 540_000
const PLAYWRIGHT = '1.61.1'
const CHROMIUM = '149.0.7827.55'
const SHELL = 'chromium_headless_shell-1228/chrome-headless-shell-mac-arm64/chrome-headless-shell'
const PREVIEW = '/api/projects/project-01/previews'
const MAX_ROUNDS = 500
const MAX_PORT = 65535
// gateway.py 的最长首帧是五位端口及两个 43 字符索引，按字节限制换行前的缓冲。
const MAX_PACKET_BYTES = 128
const LF = 0x0a
const SESSION_BYTES = 32
const NS_PER_MS = 1_000_000n
const PNG_HEADER = '89504e470d0a1a0a'
const PAGE_WIDTH = 1000
const PAGE_HEIGHT = 1400
const now = () => Number(hrtime.bigint() / NS_PER_MS)
const read = frames()
let blocked = false

/** @param {number} limit 等待一行完整控制帧，超时或断管均拒绝。 */
async function receive(limit) {
  /** @type {NodeJS.Timeout | undefined} */
  let timer
  /** @type {Promise<never>} */
  const expired = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('控制帧超时')), limit)
  })
  try {
    const item = await Promise.race([read.next(), expired])
    assert(!item.done && typeof item.value === 'string')
    return item.value
  } finally {
    clearTimeout(timer)
  }
}

// 只在父进程显式开启同步时校时，保留完整的单调纳秒值。
async function clock() {
  assert.equal(await receive(CLOCK_TIMEOUT_MS), 'clock')
  console.log(JSON.stringify({ clockNs: hrtime.bigint().toString() }))
}

/** @param {NodeJS.Require} source @param {string} name */
function checkedPackage(source, name) {
  const path = source.resolve(name + '/package.json')
  assert(realpathSync(path).startsWith(realpathSync(new URL('node_modules/', WEB)) + '/'))
  assert.equal(source(path).version, PLAYWRIGHT)
  return createRequire(path)
}

function localBrowser() {
  assert.equal(process.platform, 'darwin')
  assert.equal(process.arch, 'arm64')
  assert.equal(process.versions.node, '24.22.3')
  assert.equal(realpathSync(process.execPath), realpathSync(new URL('build/runtime/bin/node', WEB)))
  assert(
    !Object.keys(process.env).some((key) => /^(?:SELENIUM_|PW_|PLAYWRIGHT_(?!BROWSERS_PATH$))/.test(key)),
  )
  const cache = process.env.PLAYWRIGHT_BROWSERS_PATH
  assert(cache && isAbsolute(cache))
  const executablePath = join(realpathSync(cache), SHELL)
  assert.equal(realpathSync(executablePath), executablePath)
  accessSync(executablePath, constants.X_OK)
  const fromTest = checkedPackage(requireLocal, '@playwright/test')
  const fromPlaywright = checkedPackage(fromTest, 'playwright')
  checkedPackage(fromPlaywright, 'playwright-core')
  /** @type {typeof import('@playwright/test').chromium} */
  const chromium = requireLocal('@playwright/test').chromium
  const { HOME, PATH, TMPDIR } = process.env
  const env = Object.fromEntries(Object.entries({ HOME, PATH, TMPDIR }).filter(([, value]) => value))
  return chromium.launch({ executablePath, headless: true, chromiumSandbox: true, env })
}

// 管道必须以 LF 完成一帧。EOF 不能把未发完的首帧变成启动许可。
async function* frames() {
  /** @type {number[]} */
  const bytes = []
  for await (const chunk of process.stdin) {
    assert(Buffer.isBuffer(chunk))
    for (const byte of chunk) {
      if (byte === LF) {
        yield Buffer.from(bytes).toString('utf8')
        bytes.length = 0
      } else {
        assert(bytes.length < MAX_PACKET_BYTES)
        bytes.push(byte)
      }
    }
  }
}

/**
 * @param {unknown} value
 * @returns {value is string}
 */
function isSession(value) {
  if (typeof value !== 'string') return false
  // gateway.py 使用 token_urlsafe(32)，只接受同长度的无填充规范编码。
  const bytes = Buffer.from(value, 'base64url')
  return bytes.length === SESSION_BYTES && bytes.toString('base64url') === value
}

/**
 * 无参数，返回网关的回环地址及一至两个独立会话。非法首帧统一由入口拒绝。
 * @returns {Promise<{origin: string, members: string[]}>}
 */
async function readStart() {
  const value = await receive(CONTROL_TIMEOUT_MS)
  assert(typeof value === 'string' && Buffer.byteLength(value) <= MAX_PACKET_BYTES)
  /** @type {unknown} */
  const packet = JSON.parse(value)
  assert(Array.isArray(packet) && packet.length === 2)
  const [origin, members] = packet
  assert(typeof origin === 'string' && /^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(origin))
  assert(Number(origin.split(':').at(-1)) <= MAX_PORT)
  assert(Array.isArray(members) && [1, 2].includes(members.length))
  assert(members.every(isSession) && new Set(members).size === members.length)
  return { origin, members }
}

/**
 * @param {import('@playwright/test').Browser} browser
 * @param {string} origin
 * @param {string} session
 */
async function openPage(browser, origin, session) {
  const context = await browser.newContext({ serviceWorkers: 'block' })
  await context.route('**/*', async (route) => {
    try {
      await forward(route, origin)
    } catch {
      // 路由异常不得把请求细节交给进程日志。
      blocked = true
      await route.abort().catch(() => {
        blocked = true
      })
    }
  })
  await context.routeWebSocket('**/*', async (socket) => {
    blocked = true
    await socket.close()
  })
  await context.addCookies([
    { name: 'session', value: session, url: origin, httpOnly: true, sameSite: 'Lax' },
  ])
  const page = await context.newPage()
  const entry = await page.goto(origin)
  assert.equal(entry?.status(), 200)
  await page.locator('[data-dsh-ready="true"]').waitFor({ state: 'visible' })
  assert(!blocked)
  return page
}

/** @param {import('@playwright/test').Route} route @param {string} origin */
async function forward(route, origin) {
  const request = route.request()
  const url = new URL(request.url())
  if (request.method() === 'GET' && url.origin === origin && !url.username && !url.password) {
    // 首次路由回调不能保护后续重定向，限定只转发本轮同源的真实响应。
    const reply = await route.fetch({ maxRedirects: 0, maxRetries: 0 })
    try {
      if (reply.status() === 200) return await route.fulfill({ response: reply })
    } finally {
      await reply.dispose()
    }
  }
  blocked = true
  await route.abort()
}

/**
 * @param {import('@playwright/test').Page} page
 * @param {number} number
 * @returns {Promise<[number, number]>}
 */
async function click(page, number) {
  assert(!blocked)
  const anchor = 'anchor-0' + number
  const pending = page.waitForResponse((res) => {
    const url = new URL(res.url())
    return (
      url.origin === new URL(page.url()).origin &&
      url.pathname === PREVIEW &&
      url.searchParams.get('anchorId') === anchor &&
      url.searchParams.get('revision') === '1'
    )
  })
  const start = now()
  const [response] = await Promise.all([pending, page.getByTestId('clause-' + anchor).click()])
  assert.equal(response.status(), 200)
  /** @type {unknown} */
  const body = await response.json()
  assert(body && typeof body === 'object' && !Array.isArray(body))
  assert('page' in body && 'revision' in body && 'anchorId' in body)
  assert('imageBase64' in body && typeof body.imageBase64 === 'string')
  assert.equal(body.page, number)
  assert.equal(body.revision, 1)
  assert.equal(body.anchorId, anchor)
  const picture = Buffer.from(body.imageBase64, 'base64')
  assert.equal(picture.subarray(0, 8).toString('hex'), PNG_HEADER)
  assert.equal(picture.readUInt32BE(16), PAGE_WIDTH)
  assert.equal(picture.readUInt32BE(20), PAGE_HEIGHT)
  const image = page.locator('[data-testid="preview-page"][data-page="' + number + '"]')
  await image.waitFor({ state: 'visible' })
  await page.getByTestId('preview-highlight').waitFor({ state: 'visible' })
  const end = now()
  assert(!blocked && (await image.getAttribute('src')) === 'data:image/png;base64,' + body.imageBase64)
  return [start, end]
}

/** @param {import('@playwright/test').Page[]} pages */
async function exercise(pages) {
  console.log('ready')
  if (SYNC) await clock()
  assert.equal(await receive(CONTROL_TIMEOUT_MS), 'go')
  const interactions = []
  let stopped = false
  // 先接住控制帧错误，避免并发点击期间的未处理拒绝打印原始输入。
  let rounds = 0
  const finish = receive(LOAD_TIMEOUT_MS)
    .then(
      (item) => item === 'stop' && (!SYNC || rounds > 0),
      () => false,
    )
    .finally(() => {
      stopped = true
    })
  do {
    const batch = await Promise.all(pages.map((page) => click(page, 1 + (rounds % 2))))
    assert(Math.max(...batch.map((pair) => pair[0])) < Math.min(...batch.map((pair) => pair[1])))
    interactions.push(...batch)
    if (stopped) assert(await finish)
    if (++rounds === 1) console.log('active')
    assert(rounds <= MAX_ROUNDS)
  } while (!stopped || rounds < 2)
  assert((await finish) && !blocked)
  console.log(JSON.stringify({ interactions, concurrency: pages.length }))
  if (SYNC) {
    await clock()
    assert.equal(await receive(CONTROL_TIMEOUT_MS), 'close')
    assert(!blocked)
  }
}

async function main() {
  assert.equal(process.env.M0_PREVIOUS, 'P2')
  assert.equal(process.env.M0_EXCLUSIVE, 'P3')
  assert(process.env.M0_CLIENT_SYNC === undefined || SYNC)
  const { origin, members } = await readStart()
  const browser = await localBrowser()
  try {
    assert.equal(browser.version(), CHROMIUM)
    const pages = await Promise.all(members.map((id) => openPage(browser, origin, id)))
    await exercise(pages)
    assert(browser.isConnected() && pages.every((page) => !page.isClosed()))
  } finally {
    await browser.close()
  }
}

main().then(
  () => process.exit(0),
  () => process.exit(2),
)
