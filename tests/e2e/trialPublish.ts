// 持久实例中的合成项目。先核对两份浏览器下载，再明确选择已投并二次确认。
// 匿名管道只回传摘要和本次幂等号，正文和下载文件不作为验收记录保存。
import { createHash } from 'node:crypto'

import { expect, type Page } from '@playwright/test'

import { button, login, type Trial } from './reviewStack'
import { exposed } from './trialGeometry'
import type { Capture } from './trialViews'

async function download(page: Page, kind: 'docx' | 'pdf') {
  const action = button(page, kind === 'docx' ? '下载 Word 定稿' : '下载 PDF 定稿')
  await action.scrollIntoViewIfNeeded()
  await exposed(action)
  const [file] = await Promise.all([page.waitForEvent('download'), action.click()])
  try {
    expect(file.suggestedFilename().toLowerCase()).toMatch(new RegExp('\\.' + kind + '$'))
    const hash = createHash('sha256')
    for await (const chunk of await file.createReadStream()) hash.update(chunk)
    expect(await file.failure()).toBeNull()
    return hash.digest('hex')
  } finally {
    await file.delete()
  }
}

async function submit(page: Page, trial: Trial) {
  const url = trial.origin + '/api/projects/' + trial.project + '/archives'
  const confirm = button(page.getByRole('dialog', { name: '归档项目确认' }), '二次确认归档')
  await exposed(confirm)
  const [response] = await Promise.all([page.waitForResponse(url), confirm.click()])
  expect(response.status()).toBe(200)
  const body: unknown = response.request().postDataJSON()
  expect(body).toMatchObject({ mode: 'submitted', confirmed: true, snapshot: Number(trial.control) })
  if (!body || typeof body !== 'object' || !('requestId' in body) || typeof body.requestId !== 'string')
    throw Error('缺少归档请求号')
  await expect(page).toHaveURL(/\/history-bids#archive-[1-9]\d*$/)
  await expect(page.getByRole('cell', { name: '系统归档' })).toBeVisible()
  return body.requestId
}

/** 点击真实页面，发布与归档之间不可产生系统历史。 */
export async function published(page: Page, trial: Trial, take: Capture) {
  await login(page, trial)
  await page.goto(trial.origin + '/projects/' + trial.project + '/stages/6')
  const files = page.getByRole('region', { name: '正式成品' })
  await expect(files).toContainText('已定稿 · 未归档')
  await take('published')
  const docx = await download(page, 'docx')
  const pdf = await download(page, 'pdf')
  await button(files, '归档沉淀').click()
  const modal = page.getByRole('dialog', { name: '归档项目确认' })
  await modal.getByRole('radio', { name: '线下已投' }).check()
  const confirm = button(modal, '二次确认归档')
  await expect(confirm).toBeDisabled()
  await modal.getByRole('checkbox', { name: '我已核对项目与归档方式' }).check()
  await expect(confirm).toBeEnabled()
  await take('archive')
  const request = await submit(page, trial)
  console.log(docx, pdf, request)
}
