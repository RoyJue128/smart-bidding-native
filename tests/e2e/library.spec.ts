// 验证工作台实际上传、双栏复核、替换、历史筛选和规则保存。
// 仅使用回环同源接口及匿名管道内的脱敏样本，禁止拦截并代造业务响应。
import { expect, type Locator, type Page, type Response, test } from '@playwright/test'

import { localOnly, type Run, withLibrary } from './libraryStack'

const TEST_MS = 1_500_000
const JOB_MS = 150_000
const ACTION_MS = 15_000
const ASSETS = '/api/knowledge-assets'
const BIDS = '/api/history-bids'
const RULES = '/api/settings/rules'
const TITLE = '双栏核对样本'
const HISTORY_TITLE = '旧库示例项目'
const DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'

function button(root: Page | Locator, name: string) {
  return root.getByRole('button', { name, exact: true })
}

function dialog(page: Page, name: string) {
  return page.getByRole('dialog', { name, exact: true })
}

async function commit(page: Page, control: Locator, method: string, endpoint: string, status: number) {
  const [reply] = await Promise.all([
    page.waitForResponse((response) => {
      const path = new URL(response.url()).pathname
      if (response.request().method() !== method) return false
      if (method === 'PATCH' || method === 'DELETE')
        return new RegExp('^' + endpoint + '/[1-9]\\d*$').test(path)
      return path === endpoint
    }),
    control.click(),
  ])
  expect(reply.status()).toBe(status)
}

async function login(page: Page, run: Run) {
  await page.goto(run.origin + '/login')
  try {
    await page.getByLabel('内部工作账号').fill(run.account)
    await page.getByLabel('登录密码').fill(run.password)
    await button(page, '登录工作台').click()
  } catch {
    throw Error('本轮登录表单未完成')
  }
  await expect(page).toHaveURL(run.origin + '/projects')
}

function preview(page: Page, path: string) {
  const pattern = new RegExp('^' + path + '/[1-9]\\d*/previews$')
  return page.waitForResponse((response) => pattern.test(new URL(response.url()).pathname), {
    timeout: JOB_MS,
  })
}

async function matchImage(image: Locator, raw: Response) {
  const query = new URL(raw.url()).searchParams
  expect(raw.status()).toBe(200)
  expect(raw.headers()['cache-control']).toContain('no-store')
  const result: unknown = await raw.json()
  if (
    !result ||
    typeof result !== 'object' ||
    !('imageBase64' in result) ||
    typeof result.imageBase64 !== 'string'
  )
    throw Error('缺少水印预览')
  expect(result).toMatchObject({ revision: Number(query.get('revision')), page: 1 })
  const source = 'data:image/png;base64,' + result.imageBase64
  await expect(image).toBeVisible({ timeout: JOB_MS })
  await expect
    .poll(async () =>
      image.evaluate(
        (node, url) =>
          node instanceof HTMLImageElement && node.complete && node.naturalWidth > 0 && node.src === url,
        source,
      ),
    )
    .toBe(true)
}

async function upload(page: Page, run: Run) {
  const [css] = await Promise.all([
    page.waitForResponse((response) => response.url() === run.origin + '/assets/theme.css'),
    page.goto(run.origin + '/kb'),
  ])
  expect(css.status()).toBe(200)
  expect(css.headers()['content-type']).toContain('text/css')
  // 导航后 Chromium 可能已释放响应体，直接核对当前页面从该 URL 加载的样式规则。
  const hasReviewColumns = await page.evaluate((url) => {
    const theme = Array.from(document.styleSheets).find((sheet) => sheet.href === url && !sheet.disabled)
    return (
      theme !== undefined &&
      Array.from(theme.cssRules).some(
        (rule) =>
          rule instanceof CSSStyleRule && rule.selectorText === '.review-columns' && rule.style.length > 0,
      )
    )
  }, css.url())
  expect(hasReviewColumns).toBe(true)
  const tabs = page.getByRole('tablist', { name: '资料分类' })
  await expect(tabs.getByRole('tab')).toHaveCount(5)
  for (const name of [
    '企业信息与证照',
    '资质与检测报告',
    '业绩合同',
    '供应商与产品参数',
    '公共方案与模板',
  ]) {
    await expect(tabs.getByRole('tab', { name })).toBeVisible()
  }
  await tabs.getByRole('tab', { name: /资质与检测报告/ }).click()
  await button(page, '上传资料 / 新版本').click()
  const panel = dialog(page, '上传企业资料')
  await panel.getByLabel('选择文件').setInputFiles({
    name: 'scan.png',
    mimeType: 'image/png',
    buffer: Buffer.from(run.scan, 'base64'),
  })
  await panel.getByLabel('资料名称').fill(TITLE)
  await panel.getByLabel('分类').selectOption({ label: '资质与检测报告' })
  await commit(page, button(panel, '确认上传'), 'POST', ASSETS, 202)
  await button(page, TITLE).click({ timeout: JOB_MS })
}

async function review(page: Page) {
  const detail = page.getByRole('region', { name: '资料详情' })
  const trigger = button(detail, '双栏复核 OCR 字段')
  await expect(trigger).toBeEnabled({ timeout: JOB_MS })
  const [reply] = await Promise.all([preview(page, ASSETS), trigger.click()])
  const panel = dialog(page, '复核 OCR 字段')
  const image = panel.getByRole('img', { name: '带水印原件第 1 页' })
  await matchImage(image, reply)
  await expect(panel.locator('.review-columns')).toHaveCSS('display', 'grid')
  const code = panel.getByLabel('证书编号')
  const [left, right] = await Promise.all([image.boundingBox(), code.boundingBox()])
  if (!left || !right) throw Error('原件或字段不在视口内')
  expect(left.x + left.width).toBeLessThanOrEqual(right.x)
  await code.fill('CERT-004')
  await panel.getByLabel('发证机构').fill('样本检测中心')
  await panel.getByLabel('有效期至').fill('2026-03-01')
  await commit(page, button(panel, '确认核对无误并落库'), 'PATCH', ASSETS, 202)
  await expect(detail).toContainText('版本 2', { timeout: JOB_MS })
  await expect(detail).toContainText('已过期', { timeout: JOB_MS })
  await expect(trigger).toBeEnabled({ timeout: JOB_MS })
}

async function remove(page: Page, detail: Locator, path: string, title: string) {
  await button(detail, '删除').click()
  const confirmation = dialog(page, '确认删除')
  await expect(confirmation).toBeVisible()
  await button(confirmation, '取消').click()
  await expect(confirmation).toBeHidden()
  await expect(button(page, title)).toBeVisible()
  await button(detail, '删除').click()
  await commit(page, button(confirmation, '确认删除'), 'DELETE', path, 200)
  await expect(confirmation).toBeHidden()
  await expect(button(page, title)).toHaveCount(0)
  await expect.poll(async () => (await detail.allTextContents()).join('')).not.toContain(title)
}

async function replace(page: Page, run: Run) {
  const detail = page.getByRole('region', { name: '资料详情' })
  await button(detail, '上传新版本').click()
  const panel = page.getByRole('dialog')
  await panel.getByLabel('选择文件').setInputFiles({
    name: 'next.png',
    mimeType: 'image/png',
    buffer: Buffer.from(run.scan, 'base64'),
  })
  await button(panel, '下一步').click()
  await commit(page, button(page.getByRole('dialog'), '确认替换'), 'POST', ASSETS, 202)
  await expect(detail).toContainText('版本 3', { timeout: JOB_MS })
  await expect(button(detail, '双栏复核 OCR 字段')).toBeEnabled({ timeout: JOB_MS })
  await remove(page, detail, ASSETS, TITLE)
}

async function history(page: Page, run: Run) {
  await page.goto(run.origin + '/history-bids')
  await button(page, '上传历史投标书').click()
  const panel = dialog(page, '上传历史投标书')
  await panel.getByLabel('选择文件').setInputFiles({
    name: 'history.docx',
    mimeType: DOCX,
    buffer: Buffer.from(run.legacy, 'base64'),
  })
  await panel.getByLabel('历史投标文件名称').fill(HISTORY_TITLE)
  await panel.getByLabel('历史项目编号').fill('OLD-KB-407')
  await panel.getByLabel('投标日期').fill('2024-02-03')
  await panel.getByLabel('投标结果').selectOption('submitted')
  await commit(page, button(panel, '确认上传'), 'POST', BIDS, 202)
  const main = page.getByRole('main')
  await expect(button(main, HISTORY_TITLE)).toBeVisible({ timeout: JOB_MS })
  await main.getByLabel('来源筛选').selectOption('system_archive')
  await expect(button(main, HISTORY_TITLE)).toHaveCount(0)
  await main.getByLabel('来源筛选').selectOption('local_upload')
  const results = main.getByRole('group', { name: '投标结果筛选' })
  await button(results, '已中标').click()
  await expect(button(main, HISTORY_TITLE)).toHaveCount(0)
  await button(results, '已投标').click()
  await button(main, HISTORY_TITLE).click({ timeout: JOB_MS })
  const detail = main.getByRole('region', { name: '历史投标书详情' })
  const choice = detail.getByLabel('更新投标结果')
  await expect(choice).toBeEnabled({ timeout: JOB_MS })
  const proof = detail.getByRole('region', { name: '防串标清洗证明' })
  await proof.locator('summary').first().click({ timeout: JOB_MS })
  await expect(proof).toContainText('服务记录')
  await expect(proof).not.toContainText('4758.21')
  await choice.selectOption('won')
  await commit(page, button(detail, '保存投标结果'), 'PATCH', BIDS, 202)
  await button(results, '已中标').click()
  await button(main, HISTORY_TITLE).click({ timeout: JOB_MS })
  await expect(detail).toContainText('版本 2', { timeout: JOB_MS })
  await expect(proof).toBeVisible({ timeout: JOB_MS })
  const trigger = button(detail, '查看归档原文预览')
  await expect(trigger).toBeEnabled({ timeout: JOB_MS })
  const [reply] = await Promise.all([preview(page, BIDS), trigger.click()])
  await matchImage(page.getByRole('img', { name: /带水印/ }), reply)
  await page.keyboard.press('Escape')
  await remove(page, detail, BIDS, HISTORY_TITLE)
}

async function rules(page: Page, origin: string) {
  await page.goto(origin + '/settings')
  const tab = page.getByRole('tab', { name: '校验规则' })
  await tab.click()
  const days = page.getByLabel('证书临期预警天数')
  const percent = page.getByLabel('限价临近提醒（%）')
  await days.fill('45')
  await percent.fill('92.15')
  await commit(page, button(page, '保存并对进行中项目一键重算'), 'PUT', RULES, 200)
  await expect(page.getByRole('status').filter({ hasText: '已重算企业知识库预警' })).toBeVisible()
  await page.reload()
  await tab.click()
  await expect(days).toHaveValue('45')
  await expect(percent).toHaveValue('92.15')
}

test('@M2 企业资料、历史库、规则与本机识别', async ({ page }) => {
  test.setTimeout(TEST_MS)
  await withLibrary(async (run) => {
    const check = await localOnly(page.context(), run.origin)
    page.setDefaultTimeout(ACTION_MS)
    await test.step('同源登录和扫描件上传', async () => {
      await login(page, run)
      await upload(page, run)
    })
    await test.step('水印原件和双栏复核', () => review(page))
    await test.step('资料替换和二次确认删除', () => replace(page, run))
    await test.step('历史上传、筛选、更新和预览', () => history(page, run))
    await test.step('规则保存并刷新', () => rules(page, run.origin))
    check()
  })
})
