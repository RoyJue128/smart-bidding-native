// 仅在本轮回环栈登录。失败只显示代码位置，不输出浏览器内容或任务请求。
import { expect, type Page } from '@playwright/test'

import { button, login, type Trial } from './reviewStack'
import { input } from './trialInput'
import { sandbox } from './trialZoom'

const NOTICE = '部分批次已由本机规则兜底，请重点核对'
const WAIT = 150_000

async function resume(page: Page, trial: Trial) {
  const job = '/api/jobs/' + trial.control
  const url = trial.origin + job
  const id = Number(trial.control)
  const revision = Number(trial.clean)
  const writes: string[] = []
  page.on('request', (req) => {
    if (req.method() !== 'GET') writes.push(new URL(req.url()).pathname)
  })
  const [prior] = await Promise.all([
    page.waitForResponse((r) => r.url() === url),
    page
      .getByRole('main')
      .locator('a[href="/projects/' + trial.project + '"]')
      .filter({ hasText: '进入项目' })
      .click(),
  ])
  expect(prior.status()).toBe(200)
  expect(await prior.json()).toMatchObject({ id, revision, status: 'failed', progress: 10 })
  const panel = page.getByRole('region', { name: '拆解进度' })
  await expect(panel).toContainText('未完成 · 10%')
  await page.reload()
  await expect(panel).toContainText('未完成 · 10%')
  expect(writes).toEqual([])
  const [retry] = await Promise.all([
    page.waitForResponse((r) => r.url() === url + '/retries'),
    button(panel, '重试任务').click(),
  ])
  expect(retry.status()).toBe(202)
  expect(retry.request().postDataJSON()).toEqual({
    revision,
    requestId: expect.stringMatching(/^[0-9a-f-]{36}$/),
  })
  expect(await retry.json()).toEqual({ id, revision: revision + 1 })
  await expect(page.getByRole('navigation', { name: '解读板块' })).toBeVisible({ timeout: WAIT })
  expect(writes).toEqual([job + '/retries'])
  return writes
}

async function verify(page: Page, token: string) {
  const sections = page.getByRole('navigation', { name: '解读板块' }).getByRole('button')
  await expect(sections).toHaveCount(12)
  const list = page.getByRole('region', { name: '条款列表' })
  const item = list.getByRole('article').filter({ hasText: token })
  for (let index = 0; index < 12; index++) {
    const section = sections.nth(index)
    await section.click()
    await expect(section).toHaveAttribute('aria-pressed', 'true')
    if (!(await item.count())) continue
    await expect(item).toHaveCount(1)
    await expect(item).toContainText('待核对')
    await expect(item).toContainText('兜底')
    await expect(list.getByRole('article').filter({ hasText: '防潮说明' })).toHaveCount(1)
    await expect(list.getByRole('article').filter({ hasText: '防潮说明' })).not.toContainText('兜底')
    await item.locator('button.source-link').click()
    const panel = page.getByRole('region', { name: '原文核对' })
    await expect(panel.getByTestId('preview-highlight')).toBeVisible({ timeout: WAIT })
    await expect(panel).toContainText('账号水印')
    await expect(button(panel, '逐条确认')).toBeEnabled()
    await expect(button(panel, '保存校正')).toBeVisible()
    return
  }
  throw Error('未找到待逐条核对的依据')
}

async function notice(page: Page, clear = false) {
  const main = page.getByRole('main')
  const status = main.getByRole('status', { name: '本机兜底提示', exact: true })
  await expect(status).toHaveCount(clear ? 0 : 1)
  if (!clear) {
    await expect(status).toBeVisible()
    expect((await status.innerText()).split(NOTICE)).toHaveLength(2)
  }
}

async function task(page: Page, trial: Trial) {
  const panel = page.getByRole('complementary', { name: 'DeepSeek 助手' })
  if (!(await panel.isVisible())) await button(page, 'DeepSeek 助手').click()
  await panel.getByRole('tab', { name: '任务', exact: true }).click()
  const tab = panel.getByRole('tabpanel', { name: '任务', exact: true })
  await button(tab, '刷新').click()
  const item = tab.getByRole('article', { name: '任务 ' + trial.control, exact: true })
  const status = item.getByRole('status', { name: '任务兜底提示', exact: true })
  await expect(status).toHaveCount(1)
  await expect(status).toBeVisible()
  await expect(status).toContainText('招标解读待复核 ' + NOTICE)
  expect((await item.innerText()).split(NOTICE)).toHaveLength(2)
  await expect(button(item, '重试任务')).toHaveCount(0)
  await button(panel, '收起助手').click()
}

async function detail(page: Page, stage: string) {
  if (stage === '2') {
    const groups = page.getByRole('navigation', { name: '匹配分组' })
    await button(groups, '技术参数').click()
    const rows = page.getByRole('region', { name: '匹配项' }).getByRole('button')
    await rows.filter({ hasText: '本机兜底' }).first().click()
    await expect(page.getByRole('region', { name: '匹配详情' })).toContainText('本机兜底建议')
  } else if (stage === '3') {
    await expect(page.getByRole('navigation', { name: '大纲目录' })).toBeVisible()
  } else if (stage === '4') {
    const tree = page.getByRole('navigation', { name: '章节树' })
    const chapter = button(tree, '设备巡检与响应核对')
    await expect(chapter).toContainText('本机兜底')
    await chapter.click()
    const body = page.getByRole('region', { name: '章节核对' })
    await expect(body).toContainText('本章草稿或扫描提示含本机兜底内容')
    await expect(body.getByRole('region', { name: '候选草稿区' })).toContainText('技术方案从使用场景出发')
  } else {
    await expect(page.getByRole('region', { name: '终审问题' })).toBeVisible()
  }
  await notice(page, stage === 'clear')
}

async function stages(page: Page, trial: Trial, stage: string) {
  if (!['2', '3', '4', '6', 'clear'].includes(stage)) throw Error('未知阶段')
  const number = stage === 'clear' ? '6' : stage
  const writes: string[] = []
  page.on('request', (req) => {
    if (req.method() !== 'GET') writes.push(new URL(req.url()).pathname)
  })
  await page.goto(trial.origin + '/projects/' + trial.project + '/stages/' + number)
  await detail(page, stage)
  await page.reload()
  await detail(page, stage)
  expect(writes).toEqual([])
  console.log('当前成果提示及刷新核对通过', stage)
}

async function run() {
  const trial = input()
  await sandbox(trial.origin, async (page) => {
    await login(page, trial)
    const failures: number[] = []
    page.on('response', (response) => {
      if (response.status() >= 400) failures.push(response.status())
    })
    await expect(
      page
        .getByRole('main')
        .locator('a[href="/projects/' + trial.project + '"]')
        .filter({ hasText: '进入项目' }),
    ).toBeVisible()
    const stage = process.argv[2] ?? 'retry'
    if (stage !== 'retry') {
      await stages(page, trial, stage)
      expect(failures).toEqual([])
      return
    }
    const writes = await resume(page, trial)
    await notice(page)
    await verify(page, '接地说明')
    await task(page, trial)
    await page.reload()
    await notice(page)
    await verify(page, '接地说明')
    await verify(page, '防雷说明')
    await task(page, trial)
    expect(writes.filter((path) => path.endsWith('/retries'))).toEqual([
      '/api/jobs/' + trial.control + '/retries',
    ])
    expect(failures).toEqual([])
    console.log('原任务手动续跑、中间和末批回退、刷新与水印通过')
  })
}

run().catch((error: unknown) => {
  console.error('重试核验失败', error instanceof Error ? error.stack?.match(/batchRetry\.ts:\d+/g) : [])
  process.exitCode = 1
})
