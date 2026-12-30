// macOS 专项只运行原驱动的管道协议，在本地 Playwright 启动点截断。
// 不启动 Chromium、不建监听，不将合成页面的时序或像素作为容量与预览证据。
import { deepStrictEqual, equal, ok } from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { accessSync, constants, realpathSync, writeSync } from 'node:fs'
import { createRequire } from 'node:module'
import { isAbsolute, join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { test } from 'node:test'
import { setTimeout as delay } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

import type * as Playwright from '@playwright/test'

const SELF = fileURLToPath(import.meta.url)
const DRIVER = resolve('scripts/dev/m0/browser.mjs')
const WEB = resolve('apps/web')
const SHELL = 'chromium_headless_shell-1228/chrome-headless-shell-mac-arm64/chrome-headless-shell'
const ORIGIN = 'http://127.0.0.1:8197'
const MEMBERS = [1, 2].map((value) => Buffer.alloc(32, value).toString('base64url'))
const DEADLINE_MS = 10_000
const EXPECTED_VERSION = '149.0.7827.55'
const LOAD = createRequire(join(WEB, 'package.json'))

function prerequisites() {
  equal(process.platform, 'darwin', '专项检查需要 macOS')
  equal(process.arch, 'arm64', '专项检查需要 arm64')
  equal(process.versions.node, '24.22.3')
  equal(realpathSync(process.execPath), realpathSync(join(WEB, 'build/runtime/bin/node')))
  const cache = process.env.PLAYWRIGHT_BROWSERS_PATH
  ok(cache && isAbsolute(cache), '请指定已核验的 PLAYWRIGHT_BROWSERS_PATH 绝对目录')
  const shell = join(realpathSync(cache), SHELL)
  accessSync(shell, constants.X_OK)
  equal(LOAD('@playwright/test/package.json').version, '1.61.1')
  return { cache: realpathSync(cache), shell }
}

function imageHeader() {
  const picture = Buffer.alloc(24)
  picture.write('89504e470d0a1a0a', 0, 'hex')
  picture.writeUInt32BE(1000, 16)
  picture.writeUInt32BE(1400, 20)
  return picture.toString('base64')
}

function pageFor(mode: string) {
  let reply: ((response: object) => void) | undefined
  const imageBase64 = imageHeader()
  return {
    goto(origin: string) {
      equal(origin, ORIGIN)
      return { status: () => 200 }
    },
    isClosed: () => mode === 'lost-page',
    locator: () => ({
      waitFor() {},
      getAttribute: () => 'data:image/png;base64,' + imageBase64,
    }),
    waitForResponse: () =>
      new Promise<object>((resolveReply) => {
        reply = resolveReply
      }),
    getByTestId(id: string) {
      return {
        async click() {
          // 给两名用户的同批操作留出共同时间，并让控制管道消费 stop。
          await delay(8)
          const page = Number(id.at(-1))
          ok(reply && (page === 1 || page === 2))
          reply({
            status: () => 200,
            json: () => ({ page, revision: 1, anchorId: id.slice(7), imageBase64 }),
          })
        },
        waitFor() {
          equal(id, 'preview-highlight')
          ok(mode !== 'no-highlight')
        },
      }
    },
  }
}

function offlineBrowser(mode: string) {
  const members = new Set<string>()
  let contexts = 0
  return {
    version: () => EXPECTED_VERSION,
    isConnected: () => mode !== 'lost-browser',
    newContext(options: { serviceWorkers: string }) {
      equal(options.serviceWorkers, 'block')
      contexts++
      return {
        route() {},
        routeWebSocket() {},
        addCookies(cookies: Playwright.Cookie[]) {
          const [cookie] = cookies
          ok(cookie && cookies.length === 1 && cookie.name === 'session' && cookie.httpOnly)
          ok(MEMBERS.includes(cookie.value) && !members.has(cookie.value))
          members.add(cookie.value)
        },
        newPage: () => pageFor(mode),
      }
    },
    close() {
      equal(contexts, 2)
      equal(members.size, 2)
      writeSync(3, 'closed')
    },
  }
}

function fixture(mode: string) {
  // 子进程本身也无派生权限，即使模块路径漂移也不能启动真实浏览器。
  ok(process.permission && !process.permission.has('child'))
  const { shell } = prerequisites()
  const { chromium }: typeof Playwright = LOAD('@playwright/test')
  const intercepted = async (options: Playwright.LaunchOptions) => {
    equal(options.executablePath, shell)
    equal(options.headless, true)
    equal(options.chromiumSandbox, true)
    writeSync(3, 'intercepted')
    return offlineBrowser(mode)
  }
  Object.defineProperty(chromium, 'launch', { value: intercepted })
  equal(chromium.launch, intercepted)
  LOAD(DRIVER)
}

function childFor(mode: string) {
  const { cache } = prerequisites()
  const args = [
    SELF,
    join(WEB, 'package.json'),
    join(WEB, 'node_modules'),
    join(WEB, 'build/runtime/bin/node'),
    DRIVER,
    cache,
  ].map((file) => '--allow-fs-read=' + file)
  const sync = ['legacy', 'unsynced-clock'].includes(mode) ? {} : { M0_CLIENT_SYNC: '1' }
  return spawn(process.execPath, ['--permission', ...args, SELF, 'fixture', mode], {
    env: {
      M0_PREVIOUS: 'P2',
      M0_EXCLUSIVE: 'P3',
      PLAYWRIGHT_BROWSERS_PATH: cache,
      ...sync,
    },
    stdio: ['pipe', 'pipe', 'pipe', 'pipe'],
    timeout: DEADLINE_MS,
  })
}

function clockValue(line: string) {
  const value: unknown = JSON.parse(line)
  ok(value && typeof value === 'object' && 'clockNs' in value)
  deepStrictEqual(Object.keys(value), ['clockNs'])
  ok(typeof value.clockNs === 'string' && /^\d+$/.test(value.clockNs))
  return BigInt(value.clockNs)
}

function interactionEvidence(line: string) {
  const value: unknown = JSON.parse(line)
  ok(value && typeof value === 'object' && 'concurrency' in value && 'interactions' in value)
  deepStrictEqual(Object.keys(value).sort(), ['concurrency', 'interactions'])
  equal(value.concurrency, 2)
  const pairs: unknown = value.interactions
  ok(Array.isArray(pairs) && pairs.length >= 4 && pairs.length % 2 === 0)
  for (const pair of pairs) {
    ok(Array.isArray(pair) && pair.length === 2 && pair.every(Number.isSafeInteger))
    ok(pair[0] >= 0 && pair[0] < pair[1])
  }
}

async function checkProtocol(mode: string) {
  const child = childFor(mode)
  const done = once(child, 'close')
  let markers = ''
  let errors = 0
  const evidence = child.stdio[3]
  ok(evidence, '未创建独立的启动拦截证据管道')
  evidence.on('data', (data: Buffer) => {
    markers += data.toString()
  })
  child.stderr.on('data', (data: Buffer) => {
    errors += data.length
  })
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]()
  async function read() {
    const item = await lines.next()
    ok(!item.done, '驱动提前退出，检查锁版和离线夹具')
    return item.value
  }
  const send = (line: string) => child.stdin.write(line + '\n')
  try {
    send(JSON.stringify([ORIGIN, MEMBERS]))
    equal(await read(), 'ready')
    await exchange(mode, send, read, () => {
      equal(child.exitCode, null)
      equal(markers, 'intercepted')
    })
    // 错序必须自行失败，不能用后续 EOF 掩盖驱动未拒绝的情况。
    if (mode === 'eof' || mode === 'late-eof') child.stdin.end()
    const [code, signal] = await done
    equal(signal, null)
    equal(code, mode === 'normal' || mode === 'legacy' ? 0 : 2)
    equal(errors, 0)
    equal(markers, 'interceptedclosed')
    equal((await lines.next()).done, true)
  } finally {
    if (child.exitCode === null) child.kill()
  }
}

async function exchange(
  mode: string,
  send: (line: string) => void,
  read: () => Promise<string>,
  alive: () => void,
) {
  if (mode === 'missing-clock') return send('go')
  if (mode === 'unsynced-clock') return send('clock')
  if (mode === 'eof') return
  let start = 0n
  if (mode !== 'legacy') {
    send('clock')
    start = clockValue(await read())
  }
  send('go')
  if (mode === 'no-highlight') return
  equal(await read(), 'active')
  send('stop')
  interactionEvidence(await read())
  if (mode === 'legacy') return
  alive()
  if (mode === 'early-close') return send('close')
  send('clock')
  ok(clockValue(await read()) > start)
  await delay(15)
  alive()
  if (mode === 'late-eof') return
  send(mode === 'extra-clock' ? 'clock' : 'close')
}

if (process.argv[2] === 'fixture') {
  fixture(process.argv[3] ?? '')
} else {
  for (const mode of [
    'normal',
    'legacy',
    'unsynced-clock',
    'missing-clock',
    'early-close',
    'extra-clock',
    'eof',
    'late-eof',
    'no-highlight',
    'lost-page',
    'lost-browser',
  ]) {
    test('macOS 本机控制帧 ' + mode, () => checkProtocol(mode))
  }
}
