// 逐页到达已确认样本的实际工作区，核对真实高亮、长表、双栏、预览和对话框。
// 只导航或打开核对界面，不改已确认资料、正文、报价和终审结果。
import { expect, type Page } from '@playwright/test'

import { button, login, type Trial } from './reviewStack'

export type Capture = (name: string) => Promise<void>

async function libraries(page: Page, trial: Trial, take: Capture) {
  await page.goto(trial.origin + '/kb')
  await page.getByRole('tab', { name: /资质与检测报告/ }).click()
  await page.getByRole('button', { name: /电磁兼容型式试验报告有效件/ }).click()
  await button(page, '双栏复核 OCR 字段').click()
  const panel = page.getByRole('dialog', { name: '复核 OCR 字段' })
  await expect(panel.getByRole('img', { name: /带水印原件/ })).toBeVisible()
  await expect(panel.getByLabel('证书编号')).toBeVisible()
  await take('ocr')
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()
  await take('library')
  await page.getByRole('button', { name: /独立回环测试证书/ }).click()
  await button(page, '双栏复核 OCR 字段').click()
  await button(panel, '关闭').click()
  await expect(panel).toBeHidden()
  await button(page, '双栏复核 OCR 字段').click()
  const changed = page.waitForResponse(
    (r) => r.request().method() === 'PATCH' && r.url().includes('/knowledge-assets/'),
  )
  await button(panel, '确认核对无误并落库').click()
  expect((await changed).status()).toBe(202)
  await expect(panel).toBeHidden()
  await page.goto(trial.origin + '/history-bids')
  await button(page, '查看归档原文预览').click()
  await expect(page.getByRole('img', { name: /带水印/ })).toBeVisible()
  await take('history-preview')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await take('history')
}

async function firstStages(page: Page, path: string, take: Capture) {
  await page.goto(path + '1')
  await page.locator('main .clause-card .source-link').first().click()
  await expect(page.getByTestId('preview-highlight')).toBeVisible()
  await take('source')
  await button(page, '查看 6 张拆解底表与格式范本').click()
  const modal = page.getByRole('dialog')
  await modal.getByRole('tab').last().click()
  await expect(modal.getByRole('table')).toBeVisible()
  await take('templates')
  await page.keyboard.press('Escape')
  await page.goto(path + '2')
  await expect(page.getByRole('region', { name: '匹配详情' })).toBeVisible()
  await take('matches')
  await button(page, '编辑报价与技术参数').click()
  await expect(modal.getByLabel('第 1 行分项名称')).toBeVisible()
  await take('pricing')
  await page.keyboard.press('Escape')
  await page.goto(path + '3')
  await expect(page.getByRole('navigation', { name: '大纲目录' })).toBeVisible()
  await take('outline')
}

async function finalStages(page: Page, path: string, take: Capture) {
  await page.goto(path + '4')
  await button(page, '设备巡检与响应核对').click()
  await expect(page.getByLabel('人工正文区')).toBeVisible()
  await expect(page.getByRole('region', { name: 'AI 建议草稿区' })).toBeVisible()
  await take('writing')
  await button(page, '版本比较').click()
  await expect(page.getByRole('combobox', { name: '历史版本' })).toBeVisible()
  await take('versions')
  await page.keyboard.press('Escape')
  await page.goto(path + '5')
  await expect(page.getByRole('img', { name: /带水印排版预览第/ })).toBeVisible()
  await take('layout')
  await button(page, '查看正文 Diff 证明').click()
  const proof = page.getByRole('table', { name: '逐项 SHA-256 对照' })
  await expect(proof).toBeVisible()
  expect(await proof.getByRole('row').count()).toBeGreaterThan(20)
  await take('proof')
  await page.keyboard.press('Escape')
  await page.goto(path + '6')
  await expect(page.getByRole('region', { name: '终审问题' })).toBeVisible()
  await take('review')
  await button(page, '终审通过并导出定稿').click()
  await expect(page.getByRole('dialog', { name: '导出已被阻断' })).toBeVisible()
  await take('blocked')
  await page.keyboard.press('Escape')
}

/** 只接收本轮回环项目。任一页面或预置业务状态缺失均停止。 */
export async function walk(page: Page, trial: Trial, take: Capture) {
  await page.goto(trial.origin + '/login')
  await expect(button(page, '登录工作台')).toBeVisible()
  await take('login')
  await login(page, trial)
  await expect(page.locator('.project-card').first()).toBeVisible()
  expect(await page.locator('.project-card').count()).toBeGreaterThan(6)
  await take('projects')
  await libraries(page, trial, take)
  await page.goto(trial.origin + '/settings')
  const sections = ['AI 引擎与技能', '操作与外发记录', '后台任务', '校验规则']
  for (const [index, name] of sections.entries()) {
    await page.getByRole('tab', { name, exact: true }).click()
    await expect(page.getByRole('tabpanel', { name })).toBeVisible()
    await take('settings-' + index)
  }
  const path = trial.origin + '/projects/' + trial.project + '/stages/'
  await firstStages(page, path, take)
  await finalStages(page, path, take)
}
