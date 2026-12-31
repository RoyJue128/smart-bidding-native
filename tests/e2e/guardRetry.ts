// 只读入隔离栈临时账号。跨版失败任务与正常的合成采购项目分别校验。
// 不记录原文、身份、请求体或服务响应，失败只指出本文件行号。
import { expect, type Page } from '@playwright/test'

import { button, login, type Trial } from './reviewStack'
import { input } from './trialInput'
import { sandbox } from './trialZoom'

const NOTE = '仅本机处理，请对照原文单条复核。'
const RETRY = '部分条款未能安全处理，请重试原任务并核对待复核条款。'
const WAIT = 150_000

async function retry(page: Page, trial: Trial) {
  const posts: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'POST') posts.push(new URL(request.url()).pathname)
  })
  const task = '/api/jobs/' + trial.control
  const [detail] = await Promise.all([
    page.waitForResponse((r) => r.url() === trial.origin + task),
    page
      .getByRole('main')
      .locator('a[href="/projects/' + trial.project + '"]')
      .filter({ hasText: '进入项目' })
      .click(),
  ])
  expect(detail.status()).toBe(200)
  expect(await detail.json()).toMatchObject({
    id: Number(trial.control),
    revision: Number(trial.clean),
    status: 'failed',
    progress: 10,
    step: RETRY,
  })
  const panel = page.getByRole('region', { name: '拆解进度' })
  await expect(panel).toContainText('按选定标包拆解')
  await expect(panel).toContainText('未完成 · 10%')
  await expect(panel).toContainText(RETRY)
  await page.reload()
  await expect(panel).toContainText(RETRY)
  expect(posts).toEqual([])
  const [receipt] = await Promise.all([
    page.waitForResponse((r) => r.url() === trial.origin + task + '/retries'),
    button(panel, '重试任务').click(),
  ])
  expect(receipt.status()).toBe(202)
  expect(await receipt.json()).toEqual({
    id: Number(trial.control),
    revision: Number(trial.clean) + 1,
  })
  expect(receipt.request().postDataJSON()).toEqual({
    revision: Number(trial.clean),
    requestId: expect.stringMatching(/^[0-9a-f-]{36}$/),
  })
  await expect(page.getByRole('navigation', { name: '解读板块' })).toBeVisible({ timeout: WAIT })
  expect(posts).toEqual([task + '/retries'])
}

async function locate(page: Page, text: string) {
  const sections = page.getByRole('navigation', { name: '解读板块' }).getByRole('button')
  await expect(sections).toHaveCount(12)
  const items = page
    .getByRole('region', { name: '条款列表' })
    .getByRole('article')
    .filter({ hasText: text })
  for (let i = 0; i < 12; i++) {
    await sections.nth(i).click()
    await expect(sections.nth(i)).toHaveAttribute('aria-pressed', 'true')
    if (await items.count()) {
      const item = items.first()
      await item.locator('button.source-link').click()
      const panel = page.getByRole('region', { name: '原文核对' })
      await expect(panel.getByTestId('preview-highlight')).toBeVisible({ timeout: WAIT })
      await expect(panel).toContainText('账号水印')
      return { item, panel }
    }
  }
  throw Error('未找到预标条款')
}

async function confirm(page: Page, trial: Trial) {
  const { item, panel } = await locate(page, NOTE)
  await expect(item).toContainText('待核对')
  await expect(panel.getByRole('textbox')).toHaveCount(0)
  await expect(button(panel, '保存校正')).toHaveCount(0)
  const ids = new Set<string>()
  for (const mode of ['single', 'revoke', 'single']) {
    const revoke = mode === 'revoke'
    const [reply] = await Promise.all([
      page.waitForResponse(
        (r) => r.url() === trial.origin + '/api/projects/' + trial.project + '/clause-confirmations',
      ),
      button(panel, revoke ? '撤销确认' : '逐条确认').click(),
    ])
    expect(reply.status()).toBe(200)
    const data: unknown = reply.request().postDataJSON()
    expect(data).toMatchObject({ mode, items: [expect.any(String)] })
    if (!data || typeof data !== 'object' || !('items' in data) || !Array.isArray(data.items))
      throw Error('条款缺失')
    expect(data).not.toHaveProperty('edits')
    ids.add(String(data.items[0]))
    await expect(item).toContainText(revoke ? '待核对' : '已确认')
    await expect(item).toContainText(NOTE)
  }
  expect(ids.size).toBe(1)
}

async function run() {
  const trial = input()
  await sandbox(trial.origin, async (page) => {
    await login(page, trial)
    if (trial.control === '0') {
      await page.goto(trial.origin + '/projects/' + trial.project + '/stages/1')
      await locate(page, '虚构澄湾能源采购有限公司')
    } else {
      await retry(page, trial)
      await confirm(page, trial)
    }
    console.log('实服条款水印及定位通过')
  })
}

run().catch((error: unknown) => {
  console.error('原任务核验失败', error instanceof Error ? error.stack?.match(/guardRetry\.ts:\d+/g) : [])
  process.exitCode = 1
})
