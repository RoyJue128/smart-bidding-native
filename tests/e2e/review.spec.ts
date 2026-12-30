// 正式文件的浏览器下载与数据库快照摘要交叉核对，文件不写入仓库。
// 阶段确认、定稿、中止及线下已投的状态变化均另由同组织成员读库。
import { createHash } from 'node:crypto'

import { expect, type Page, test } from '@playwright/test'

import { localOnly } from './libraryStack'
import { archive, inspectGaps, inspectGreen, inspectReview } from './reviewActions'
import { button, login, type Trial, type Verify, withReview } from './reviewStack'

const PRIMARY = '目录与章节联调'
const STOP = '联调中止对照'

async function digest(page: Page, format: 'docx' | 'pdf') {
  const name = format === 'docx' ? '下载 Word 定稿' : '下载 PDF 定稿'
  const [file] = await Promise.all([page.waitForEvent('download'), button(page, name).click()])
  expect(
    file
      .suggestedFilename()
      .toLowerCase()
      .endsWith('.' + format),
  ).toBe(true)
  const hash = createHash('sha256')
  for await (const part of await file.createReadStream()) hash.update(part)
  expect(await file.failure()).toBeNull()
  await file.delete()
  return hash.digest('hex')
}

async function history(page: Page, trial: Trial, submitted: boolean) {
  await page.goto(trial.origin + '/history-bids')
  const grid = page.getByRole('table')
  await expect(grid.getByText('历史上传', { exact: true })).toBeVisible()
  await expect(grid.getByText(STOP, { exact: true })).toHaveCount(0)
  const row = grid.getByRole('row').filter({ hasText: PRIMARY })
  await expect(row).toHaveCount(Number(submitted))
  if (!submitted) return
  await expect(row.getByRole('cell', { name: '系统归档' })).toBeVisible()
  await expect(row.getByRole('cell', { name: '未提供', exact: true })).toBeVisible()
  await expect(row.getByRole('cell', { name: '已投标' })).toBeVisible()
  await button(row, PRIMARY).click()
  const detail = page.getByRole('region', { name: '历史投标书详情' })
  await expect(detail).toContainText('投标日期 未提供')
}

async function closing(page: Page, trial: Trial, verify: Verify) {
  const region = page.getByRole('region', { name: '正式成品' })
  await page.reload()
  await expect(region).toBeVisible()
  await expect(region).toContainText('已定稿 · 未归档')
  const hashes = await verify('P')
  expect(hashes).toMatch(/^[a-f0-9]{64}:[a-f0-9]{64}$/)
  expect([await digest(page, 'docx'), await digest(page, 'pdf')].join(':')).toBe(hashes)
  await history(page, trial, false)
  await page.goto(trial.origin + '/projects')
  const card = page.getByRole('main').getByRole('article').filter({ hasText: STOP })
  await archive(page, button(card, '归档沉淀'), 'abandoned', verify)
  expect(await verify('A')).toBe('abandoned')
  await expect(page.getByText(STOP, { exact: true })).toHaveCount(0)
  await history(page, trial, false)
  await page.goto(trial.origin + '/projects/' + trial.project + '/stages/6')
  const files = page.getByRole('region', { name: '正式成品' })
  await archive(page, button(files, '归档沉淀'), 'submitted', verify)
  expect(await verify('S')).toBe('submitted')
  await history(page, trial, true)
  await page.goto(trial.origin + '/projects/' + trial.project + '/stages/6')
  await expect(region).toContainText('已投归档')
  await expect(button(region, '归档沉淀')).toHaveCount(0)
  expect(await digest(page, 'pdf')).toBe(hashes.split(':')[1])
  expect(await verify('Z')).toBe('revisited')
}

test('@M7 绿色与只读缺证对照', async ({ page, context }) => {
  test.setTimeout(900_000)
  page.setDefaultTimeout(30_000)
  await withReview('controls', async (trial, verify) => {
    const local = await localOnly(context, trial.origin)
    await login(page, trial)
    await page.goto(trial.origin + '/projects/' + trial.clean + '/stages/6')
    await inspectGreen(page)
    await page.goto(trial.origin + '/projects/' + trial.project + '/stages/6')
    await inspectGaps(page, verify)
    local()
  })
})

test('@M7 真实终检阻断、整改返回、放行、定稿与两种人工归档', async ({ page, context }) => {
  test.setTimeout(1_500_000)
  page.setDefaultTimeout(30_000)
  await withReview('review', async (trial, verify) => {
    const local = await localOnly(context, trial.origin)
    await login(page, trial)
    await page.goto(trial.origin + '/projects/' + trial.project + '/stages/6')
    const frozen = await inspectReview(page, verify)
    await closing(page, trial, verify)
    frozen()
    local()
  })
})
