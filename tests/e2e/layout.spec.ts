// 在真实回环服务验证两次重排、草稿和三个页面分区。只读响应，不模拟回执。
// 临时成员由匿名管道传递。下载按流计算摘要，与服务端已确认的同版文件比较。
import { createHash } from 'node:crypto'

import { expect, type Locator, type Page, type Request, test } from '@playwright/test'

import { trackJob } from './authoringStack'
import { type Trial, withLayout } from './layoutStack'
import { localOnly } from './libraryStack'

const WAIT = 180_000
const GENERATE = '生成排版预览'
const NEXT = '确认排版，进入合规审查'
const PROOF = '查看正文 Diff 证明'
const DRAFT = '导出草稿（带水印）'
const PREVIEW = '/layout-previews'
const TAB_BODY = '正文与确定性偏离表'

function button(host: Page | Locator, name: string) {
  return host.getByRole('button', { name, exact: true })
}
function region(page: Page, name: string) {
  return page.getByRole('region', { name, exact: true })
}
function path(url: string) {
  return new URL(url).pathname
}
function route(trial: Trial, project = trial.project) {
  return trial.origin + '/projects/' + project + '/stages/5'
}

async function post(page: Page, control: Locator, suffix: string, status = 200) {
  const [reply] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'POST' && path(r.url()).endsWith(suffix), {
      timeout: WAIT,
    }),
    control.click(),
  ])
  expect(reply.status()).toBe(status)
  return reply
}
async function generate(page: Page, name: string) {
  await trackJob(page, WAIT, () => post(page, button(page, name), '/layouts', 202))
  await expect(button(page, PROOF)).toBeVisible({ timeout: WAIT })
}
async function login(page: Page, trial: Trial) {
  await page.goto(trial.origin + '/login')
  try {
    await page.getByLabel('内部工作账号').fill(trial.account)
    await page.getByLabel('登录密码').fill(trial.password)
    await button(page, '登录工作台').click()
  } catch {
    throw Error('登录本轮临时项目失败')
  }
  await expect(page).toHaveURL(trial.origin + '/projects')
  await page.goto(route(trial))
  await expect(region(page, '格式排版')).toBeVisible()
}

async function report(page: Page) {
  await button(page, PROOF).click()
  const modal = page.getByRole('dialog', { name: '正文 Diff 证明' })
  await expect(modal).toContainText('新增 0 字 · 删除 0 字')
  const rows = modal.getByRole('table', { name: '逐项 SHA-256 对照' }).locator('tbody tr')
  const entries = await rows.evaluateAll((nodes) =>
    nodes.map((row) => Array.from(row.querySelectorAll('td'), (p) => p.textContent)),
  )
  expect(entries.length).toBeGreaterThan(40)
  for (const [before, after, counts] of entries) {
    expect(before).toMatch(/^[0-9a-f]{64}$/)
    expect(before).toBe(after)
    expect(counts).toBe('0 / 0')
  }
  const digest = await modal.locator('.digest code').innerText()
  expect(digest).toMatch(/^[a-f0-9]{64}$/)
  await button(modal, '关闭').click()
  return { digest, entries }
}

async function preview(page: Page, tab: string) {
  const area = region(page, 'A4 预览')
  await area.getByRole('tab', { name: tab, exact: true }).click()
  const img = area.getByRole('img', { name: /带水印排版预览第 [0-9]+ 页/ })
  await expect(img).toBeVisible()
  expect(await img.evaluate((e) => e instanceof HTMLImageElement && e.complete && e.naturalWidth > 0)).toBe(
    true,
  )
  await expect(button(area, '放大查看')).toBeEnabled()
}
async function panes(page: Page) {
  const area = region(page, 'A4 预览')
  await preview(page, '封面与目录')
  await button(area, '放大查看').click()
  const zoom = page.getByRole('dialog', { name: '放大预览' })
  await expect(zoom.getByRole('img', { name: '放大预览第 1 页' })).toBeVisible()
  await button(zoom, '关闭').click()
  await preview(page, TAB_BODY)
  await preview(page, '附件页')
  const pages = area.getByRole('combobox', { name: '跳至预览页' })
  await expect(pages.getByRole('option')).toHaveCount(4)
  await button(area, '下一页').click()
  await expect(area).toContainText('原件第 1 页')
  await pages.selectOption('3')
  await expect(area).toContainText('原件第 3 页')
  await expect(button(area, '放大查看')).toBeEnabled()
  await button(area, '上一页').click()
  await expect(area).toContainText('原件第 2 页')
  await expect(button(area, '放大查看')).toBeEnabled()
}

async function suggestion(page: Page, trial: Trial) {
  const options = region(page, '排版参数')
  const top = options.getByRole('textbox', { name: '上边距（厘米）' })
  const advice = region(page, '样式建议')
  await expect(top).toHaveValue('2.20')
  await post(page, button(advice, '忽略'), '/layout-suggestions/ignore')
  await expect(advice).toHaveCount(0)
  await expect(top).toHaveValue('2.20')
  await page.reload()
  await generate(page, '一键采纳')
  await expect(top).toHaveValue('2.54')
  await expect(options.getByLabel('正文行距')).toHaveValue('1.5')
  await expect(options.getByLabel('显示封面电子签章预留位')).toBeChecked()
  const old = await report(page)
  const peer = await page.context().newPage()
  try {
    await peer.goto(route(trial))
    await preview(peer, '封面与目录')
    await top.fill('3.00')
    await options.getByLabel('正文字体').selectOption('黑体')
    await options.getByLabel('正文行距').selectOption('1.75')
    await expect(button(page, NEXT)).toBeDisabled()
    await expect(button(page, PROOF)).toHaveCount(0)
    await generate(page, GENERATE)
    const now = await report(page)
    expect(now.digest).not.toBe(old.digest)
    expect(now.entries).toEqual(old.entries)
    const [denied] = await Promise.all([
      peer.waitForResponse((r) => path(r.url()).endsWith(PREVIEW)),
      region(peer, 'A4 预览').getByRole('tab', { name: TAB_BODY }).click(),
    ])
    expect(denied.status()).toBe(409)
    await expect(button(peer, PROOF)).toHaveCount(0)
    await expect(button(peer, DRAFT)).toBeDisabled()
    await expect(button(peer, NEXT)).toBeDisabled()
  } finally {
    await peer.close()
  }
}

async function download(page: Page) {
  const requests: Request[] = []
  const track = (r: Request) => {
    if (path(r.url()).endsWith('/draft-exports')) requests.push(r)
  }
  page.on('request', track)
  try {
    const modal = page.getByRole('dialog', { name: '导出草稿' })
    await button(page, DRAFT).click()
    await expect(modal).toContainText('草稿-仅供内部核对')
    await button(modal, '取消').click()
    expect(requests).toHaveLength(0)
    await button(page, DRAFT).click()
    const [item] = await Promise.all([
      page.waitForEvent('download'),
      post(page, button(modal, '二次确认导出草稿'), '/draft-exports'),
    ])
    expect(requests).toHaveLength(1)
    expect(item.suggestedFilename()).toBe('草稿-仅供内部核对.docx')
    const hash = createHash('sha256')
    for await (const chunk of await item.createReadStream()) {
      if (!Buffer.isBuffer(chunk)) throw Error('下载数据类型错误')
      hash.update(chunk)
    }
    await item.delete()
    return hash.digest('hex')
  } finally {
    page.off('request', track)
  }
}

async function confirm(page: Page, trial: Trial) {
  const reads: Request[] = []
  const record = (r: Request) => {
    if (path(r.url()).endsWith('/layouts')) reads.push(r)
  }
  page.on('request', record)
  try {
    const result = await post(page, button(page, NEXT), '/stages/5/confirmations')
    const submitted: unknown = result.request().postDataJSON()
    await expect(page).toHaveURL(trial.origin + '/projects/' + trial.project + '/stages/6')
    expect(reads).toHaveLength(0)
    if (
      !submitted ||
      typeof submitted !== 'object' ||
      !('requestId' in submitted) ||
      typeof submitted.requestId !== 'string'
    )
      throw Error('未收到排版确认请求号')
    return submitted.requestId
  } finally {
    page.off('request', record)
  }
}

async function blocked(page: Page) {
  await expect(region(page, '格式检查清单')).toContainText('本版复验未通过')
  await expect(button(page, NEXT)).toBeDisabled()
  await expect(button(page, DRAFT)).toBeDisabled()
}
async function withheld(page: Page, trial: Trial, marker: string) {
  await page.goto(route(trial))
  await blocked(page)
  await expect(region(page, '漏附件定位')).toContainText(marker)
  await preview(page, '封面与目录')
  await preview(page, TAB_BODY)
  const area = region(page, 'A4 预览')
  let attempts = 0
  const count = (r: Request) => {
    if (path(r.url()).endsWith(PREVIEW)) attempts++
  }
  page.on('request', count)
  try {
    await area.getByRole('tab', { name: '附件页' }).click()
    await expect(area).toContainText('全部附件页暂停预览')
    await expect(area.locator('img')).toHaveCount(0)
    await expect(area).not.toContainText('原件第')
    expect(attempts).toBe(0)
  } finally {
    page.off('request', count)
  }
}

async function difference(page: Page, trial: Trial, section: string) {
  await page.goto(route(trial))
  await blocked(page)
  await button(page, PROOF).click()
  const modal = page.getByRole('dialog', { name: '正文 Diff 证明' })
  await expect(modal).toContainText('新增 1 字 · 删除 1 字')
  await button(modal, '只看差异（1）').click()
  const row = modal.getByRole('table', { name: '逐项 SHA-256 对照' }).locator('tbody tr')
  await expect(row).toHaveCount(1)
  await expect(row.getByRole('rowheader')).toHaveText('! ' + section + ' · 第 1 段')
  const values = await row.locator('td').allTextContents()
  expect(values[0]).toMatch(/^[a-f0-9]{64}$/)
  expect(values[1]).toMatch(/^[a-f0-9]{64}$/)
  expect(values[0]).not.toBe(values[1])
  expect(values[2]).toBe('1 / 1')
  await button(modal, '关闭').click()
}

async function fonts(page: Page, hard: boolean) {
  const checks = region(page, '格式检查清单')
  const terms = checks.locator('dl dd')
  await expect(terms).toHaveCount(4)
  await expect(terms.nth(0)).toHaveText(hard ? '宋体' : '黑体')
  await expect(terms.nth(1)).toHaveText(/Noto(Sans|Serif)CJK.+/)
  await expect(terms.nth(2)).toHaveText('使用替代字体')
  await expect(terms.nth(3)).toHaveText(hard ? '宋体' : '未列出硬性指定')
  if (hard) {
    await blocked(page)
    await expect(checks).toContainText('新增 0 字 · 删除 0 字')
    await expect(checks).toContainText('实际字体不满足')
  }
  return terms.nth(1).innerText()
}

test('@M6 正文复验、实页预览、草稿与附件阻断', async ({ page }) => {
  test.setTimeout(1_200_000)
  page.setDefaultTimeout(30_000)
  await withLayout(async (trial, verify, change) => {
    const local = await localOnly(page.context(), trial.origin)
    await test.step('本机登录与阶段五', () => login(page, trial))
    await test.step('忽略、采纳、重排及旧页失效', () => suggestion(page, trial))
    const actual = await fonts(page, false)
    await test.step('封面、正文和四页附件', () => panes(page))
    const digest = await test.step('二次确认及下载', () => download(page))
    const request = await test.step('确认当前版并进入阶段六', () => confirm(page, trial))
    const marker = await verify(request, digest)
    await test.step('整页缺失', () => withheld(page, trial, marker))
    await change('image')
    await test.step('来源未核实', () => withheld(page, trial, marker))
    const section = await change('text')
    await test.step('核对一字差异位置', () => difference(page, trial, section))
    await page.goto(route(trial, trial.hard))
    await test.step('硬性字体不满足', () => generate(page, GENERATE))
    expect(await fonts(page, true)).not.toBe(actual)
    local()
  })
})
