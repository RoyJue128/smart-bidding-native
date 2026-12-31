// 只用真实页面操作触发新建、选包、逐项核验和补遗，不从测试侧改写工作台响应。
// 仅通过回环匿名管道取本轮样本，禁用认证状态、影像和跟踪文件。
import { randomUUID } from 'node:crypto'

import { expect, type Locator, type Page, type Response, test } from '@playwright/test'

import { matchPage } from './interpretSource'
import { type Trial, withTender } from './interpretStack'
import { localOnly } from './libraryStack'

const RUN_MS = 1_650_000
const JOB_MS = 180_000
const CLICK_MS = 20_000
const CORRECTED = '供货清单已核对，备用电池共十四套。'
const TITLE = '本轮双标包巡检项目'
const REVIEW = '/clause-confirmations'
const ADVANCE = '/stages/1/confirmations'

function button(root: Page | Locator, name: string) {
  return root.getByRole('button', { name, exact: true })
}

function pdf(name: string, encoded: string) {
  return { name, mimeType: 'application/pdf', buffer: Buffer.from(encoded, 'base64') }
}

async function commit(page: Page, control: Locator, suffix: string, status: number) {
  const [event] = await Promise.all([
    page.waitForResponse((reply) => {
      const path = new URL(reply.url()).pathname
      return reply.request().method() === 'POST' && path.endsWith(suffix)
    }),
    control.click(),
  ])
  expect(event.status()).toBe(status)
  return event
}

async function login(page: Page, trial: Trial) {
  await page.goto(trial.origin + '/login')
  try {
    await page.getByLabel('内部工作账号').fill(trial.account)
    await page.getByLabel('登录密码').fill(trial.password)
    await button(page, '登录工作台').click()
  } catch {
    throw Error('未完成本轮临时登录')
  }
  await expect(page).toHaveURL(trial.origin + '/projects')
}

async function create(page: Page, trial: Trial) {
  await button(page.getByRole('main'), '新建投标项目').click()
  const panel = page.getByRole('dialog', { name: '新建投标项目' })
  await panel.getByLabel('招标文件').setInputFiles(pdf('tender.pdf', trial.primary))
  await panel.getByLabel('项目名称').fill(TITLE)
  await panel.getByLabel('项目编号').fill('DEMO-03')
  await panel.getByLabel('最高投标限价（万元）').fill('165.00')
  await panel.getByLabel('开标时间').fill('2035-05-06T09:00')
  await commit(page, button(panel, '创建项目'), '/api/projects', 202)
  await expect(page).toHaveURL(/\/projects\/[1-9]\d*$/)
  const options = page.getByRole('radiogroup', { name: '选择标包' })
  await expect(options.getByRole('radio')).toHaveCount(2, { timeout: JOB_MS })
  await page.reload()
  await expect(options).toBeVisible()
  return options
}

async function stageGuard(page: Page, origin: string) {
  const path = new URL(page.url()).pathname
  const route = path + '/stages/1'
  const [reply] = await Promise.all([
    page.waitForResponse((response) => response.url() === origin + '/api' + route),
    button(page.getByRole('navigation', { name: '阶段推进' }), '阶段 1 · 招标解读').click(),
  ])
  expect(reply.status()).toBe(409)
  await expect(page.getByRole('alert')).toContainText('前置步骤')
  await button(page, '关闭阶段提示').click()
  const direct = await page.request.get(origin + route, { maxRedirects: 0 })
  const assistant = await page.request.post(origin + '/api' + path + '/assistant-requests', {
    headers: { Origin: origin },
    maxRedirects: 0,
    data: { requestId: randomUUID(), revision: 1, stage: 1, skill: 'tender-clause-extract' },
  })
  for (const denied of [direct, assistant]) {
    expect(denied.status()).toBe(409)
    expect(await denied.json()).toMatchObject({ code: 'STAGE_CONFLICT', detail: {} })
  }
}

function sections(page: Page) {
  return page.getByRole('navigation', { name: '解读板块' }).getByRole('button')
}

async function task(page: Page, ticket: unknown) {
  if (!ticket || typeof ticket !== 'object' || !('job' in ticket)) throw Error('任务号缺失')
  if (typeof ticket.job !== 'number' || !Number.isSafeInteger(ticket.job) || ticket.job < 1)
    throw Error('任务号不合法')
  const panel = page.getByRole('complementary', { name: 'DeepSeek 助手' })
  if (!(await panel.isVisible())) await button(page, 'DeepSeek 助手').click()
  await panel.getByRole('tab', { name: '任务' }).click()
  const list = panel.getByRole('region', { name: '任务列表' })
  await button(list, '刷新').click()
  const item = list.getByRole('article', { name: '任务 ' + ticket.job, exact: true })
  await expect(item).toHaveCount(1)
  await expect(item).toContainText('已完成')
  await expect(item.getByRole('button')).toHaveCount(0)
  await button(page, 'DeepSeek 助手').click()
}

async function choose(page: Page, options: Locator) {
  const first = options.getByRole('radio', { name: /标包\s*1/ })
  const second = options.getByRole('radio', { name: /标包\s*2/ })
  await first.check()
  await second.check()
  await expect(first).not.toBeChecked()
  const receipt = await commit(page, button(page, '确认选包'), '/packages', 202)
  // 导航会释放原响应体，先取出服务端回执，再用原任务号核对刷新后的列表。
  const ticket: unknown = await receipt.json()
  await expect(sections(page)).toHaveCount(12, { timeout: JOB_MS })
  await page.reload()
  await expect(sections(page)).toHaveCount(12)
  await task(page, ticket)
  for (let index = 0; index < 12; index++) {
    const label = String(index + 1).padStart(2, '0')
    await expect(sections(page).nth(index)).toContainText(label)
  }
}

async function tables(page: Page) {
  await button(page, '查看 6 张拆解底表与格式范本').click()
  const panel = page.getByRole('dialog', { name: '拆解底表与格式范本' })
  const tabs = panel.getByRole('tab')
  await expect(tabs).toHaveCount(6)
  for (let index = 0; index < 6; index++) {
    await tabs.nth(index).click()
    await expect(panel.getByRole('tabpanel').getByRole('table')).toBeVisible()
    await expect(panel).not.toContainText(/488|700\s*W/)
  }
  await expect(panel).toContainText('投标函')
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
}

function onlyClause(items: unknown[]): string {
  const [id] = items
  if (items.length !== 1 || typeof id !== 'string' || !id) throw Error('必须一次核对一条')
  return id
}

async function individual(reply: Response, mode: 'single' | 'revoke', correction?: string) {
  const body: unknown = reply.request().postDataJSON()
  if (!body || typeof body !== 'object' || !('items' in body) || !Array.isArray(body.items))
    throw Error('缺少本次逐条核对的条款')
  const id = onlyClause(body.items)
  expect(body).toMatchObject({ mode, items: [id] })
  if (correction) {
    if (!('edits' in body)) throw Error('校正内容未提交')
    expect(body.edits).toEqual({ [id]: correction })
  }
  if (!('revision' in body) || typeof body.revision !== 'number') throw Error('核对版本缺失')
  const result: unknown = await reply.json()
  expect(result).toMatchObject({ accepted: 1, skipped: 0, revision: body.revision + 1 })
}

async function view(page: Page) {
  await sections(page).nth(1).click()
  const red = page.getByRole('article', { name: /5\.1/ })
  await expect(red).toContainText('165')
  await expect(red).toContainText('规则')
  await expect(red).not.toContainText('488')
  const [reply] = await Promise.all([
    page.waitForResponse((r) => new URL(r.url()).pathname.endsWith('/previews'), { timeout: JOB_MS }),
    red.getByRole('button', { name: /第五章.*5\.1.*4/ }).click(),
  ])
  await matchPage(page.getByRole('region', { name: '原文核对' }), reply)
  await commit(page, button(page, '批量确认非关键项'), REVIEW, 200)
  const panel = page.getByRole('region', { name: '原文核对' })
  await expect(button(page, '批量确认非关键项')).toBeDisabled()
  await expect(red).toContainText('待核对')
  await expect(button(panel, '逐条确认')).toBeEnabled({ timeout: JOB_MS })
  await individual(await commit(page, button(panel, '逐条确认'), REVIEW, 200), 'single')
  await expect(red).toContainText('已确认')
  await individual(await commit(page, button(panel, '撤销确认'), REVIEW, 200), 'revoke')
  await expect(red).toContainText('待核对')
  await expect(button(panel, '逐条确认')).toBeEnabled({ timeout: JOB_MS })
}

async function inspect(page: Page, row: Locator) {
  await row.getByRole('button', { name: /第 \d+ 页$/ }).click()
  await expect(row).toHaveAttribute('data-selected', 'true')
  const panel = page.getByRole('region', { name: '原文核对' })
  await expect(panel.getByTestId('preview-highlight')).toBeVisible({ timeout: JOB_MS })
  await expect(button(panel, '逐条确认')).toBeEnabled()
  return panel
}

async function correct(page: Page) {
  await sections(page).nth(5).click()
  const supply = page.getByRole('article', { name: /5\.2/ })
  await expect(supply).toContainText('备用电池')
  await expect(supply).toContainText('待核对')
  const panel = await inspect(page, supply)
  const save = button(panel, '保存校正')
  await expect(save).toBeDisabled()
  await panel.getByLabel('校正内容').fill(CORRECTED)
  const warning = '保存校正会同时确认本条，请先核对原文。'
  await expect(panel.getByRole('status')).toContainText(warning)
  await expect(save).toHaveAccessibleDescription('! ' + warning)
  await expect(button(panel, '逐条确认')).toBeDisabled()
  await individual(await commit(page, save, REVIEW, 200), 'single', CORRECTED)
  await expect(supply).toContainText('已确认')
  await expect(button(panel, '撤销确认')).toBeVisible()
  await page.reload()
  await sections(page).nth(5).click()
  await expect(supply).toContainText(CORRECTED)
  await expect(supply).toContainText('已确认')
  await supply.getByRole('button', { name: /第五章.*5\.2.*4/ }).click()
  await expect(button(panel, '撤销确认')).toBeVisible()
  await expect(button(page, '确认招标解读，进入材料匹配')).toBeDisabled()
}

async function confirm(page: Page) {
  const pending = page
    .getByRole('region', { name: '条款列表' })
    .getByRole('article')
    .filter({ hasText: '待核对' })
  for (let index = 0; index < 12; index++) {
    const section = sections(page).nth(index)
    await section.click()
    await expect(section).toHaveAttribute('aria-pressed', 'true')
    for (let count = await pending.count(); count > 0; count--) {
      const panel = await inspect(page, pending.first())
      await individual(await commit(page, button(panel, '逐条确认'), REVIEW, 200), 'single')
      await expect(pending).toHaveCount(count - 1)
      await expect(section).toHaveAttribute('aria-pressed', 'true')
    }
  }
  await commit(page, button(page, '确认招标解读，进入材料匹配'), ADVANCE, 200)
  await expect(page).toHaveURL(/\/stages\/2$/)
}

async function supplement(page: Page, trial: Trial) {
  await button(page.getByRole('navigation', { name: '阶段推进' }), '阶段 1 · 招标解读').click()
  await button(page, '导入补遗/澄清通知').click()
  const panel = page.getByRole('dialog')
  await panel.getByLabel('补遗文件').setInputFiles(pdf('notice.pdf', trial.delta))
  await commit(page, button(panel, '确认导入'), '/addenda', 202)
  const impact = page.getByRole('region', { name: '补遗影响范围' })
  await expect(impact).toBeVisible({ timeout: JOB_MS })
  await expect(impact.locator('summary')).toContainText('1 处')
  await impact.locator('summary').click()
  await expect(impact.getByText('替换', { exact: true })).toBeVisible()
  await expect(impact).toContainText('2026-12-15')
  await expect(impact).toContainText('2026-11-30')
  await confirm(page)
}

test('@M3 真实新建、选包、六表核对与补遗', async ({ page }) => {
  test.setTimeout(RUN_MS)
  await withTender(async (trial) => {
    const verify = await localOnly(page.context(), trial.origin)
    page.setDefaultTimeout(CLICK_MS)
    await login(page, trial)
    const options = await test.step('带文件新建并刷新选包检查点', () => create(page, trial))
    await test.step('未选包时页面、地址和助手均拒绝', () => stageGuard(page, trial.origin))
    await test.step('选择第二包和检查十二板块', () => choose(page, options))
    await test.step('检查六表与格式范本', () => tables(page))
    await test.step('水印高亮、批量跳过及撤销', () => view(page))
    await test.step('校正并刷新', () => correct(page))
    await test.step('逐条确认并进入材料匹配', () => confirm(page))
    await test.step('导入补遗并重确认', () => supplement(page, trial))
    verify()
  })
})
