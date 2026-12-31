// 本地试用只允许当前回环源。合成登录信息经匿名管道交给隔离的 Chromium。
// 只记录固定状态，关闭最后一个页面后结束演练，不保留浏览器状态或登录快照。
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'

const local = createRequire(new URL('../../apps/web/package.json', import.meta.url))
/** @type {typeof import('@playwright/test')} */
const { chromium } = local('@playwright/test')
const LOGIN_MS = 30_000
const LOOPBACK = /^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/

/** @typedef {{origin:string,account:string,password:string,check:boolean}} Trial */
/** @returns {Trial} */
function readInput() {
  const form = JSON.parse(readFileSync(0, 'utf8'))
  if (
    !form ||
    typeof form.origin !== 'string' ||
    !LOOPBACK.test(form.origin) ||
    new URL(form.origin).origin !== form.origin
  )
    throw Error('请使用演练栈的本机地址')
  if (
    typeof form.account !== 'string' ||
    !form.account.endsWith('@example.com') ||
    typeof form.password !== 'string' ||
    form.password.length < 12 ||
    typeof form.check !== 'boolean'
  )
    throw Error('请重建临时演练环境')
  return form
}

/**
 * @param {import('@playwright/test').Browser} browser
 * @param {Trial} form
 */
async function signIn(browser, form) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    locale: 'zh-CN',
    serviceWorkers: 'block',
  })
  await context.route('**/*', (route) => {
    const request = new URL(route.request().url())
    return request.origin === form.origin ? route.continue() : route.abort()
  })
  const page = await context.newPage()
  page.setDefaultTimeout(LOGIN_MS)
  await page.goto(form.origin + '/login')
  await page.getByLabel('内部工作账号').fill(form.account)
  await page.getByLabel('登录密码').fill(form.password)
  await page.getByRole('button', { name: '登录工作台', exact: true }).click()
  await page.waitForURL(form.origin + '/projects')
  await page.getByRole('main').getByRole('button', { name: '新建投标项目', exact: true }).waitFor()
  if (!form.check) await page.waitForEvent('close', { timeout: 0 })
}

async function run() {
  const form = readInput()
  const browser = await chromium.launch({ chromiumSandbox: true, headless: form.check })
  try {
    await signIn(browser, form)
  } finally {
    await browser.close()
  }
}

run().catch(() => {
  process.exitCode = 1
})
