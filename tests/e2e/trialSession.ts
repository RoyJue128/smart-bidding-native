// 仅驱动真实的登录、设置、助手和归档页面。浏览器不接收模型配置或私桶凭据。
// 请求号只在内存中比较，错误输出仅标出位置，禁止记录会话和问答原文。
import { expect, type Page } from '@playwright/test'

import { button, login, type Trial } from './reviewStack'
import { input } from './trialInput'
import { magnify, sandbox } from './trialZoom'

const FLASH = 'deepseek-flash'
const PRO = 'deepseek-v4-pro'
const PROMPT = '需要核对哪些条款？'
const ANSWER = '请先核对当前阶段的评分要求及原文依据。'

async function engine(page: Page, trial: Trial, expected: string, source = '组织已保存') {
  await page.goto(trial.origin + '/settings')
  await page.getByRole('tab', { name: 'AI 引擎与技能' }).click()
  const panel = page.getByRole('region', { name: '组织模型' })
  await expect(panel).toContainText(source)
  await expect(panel).toContainText('当前生效型号 · ' + expected)
  const group = panel.getByRole('radiogroup', { name: '选择组织模型' })
  await expect(group.getByRole('radio')).toHaveCount(2)
  await expect(group.getByRole('radio', { name: expected })).toBeChecked()
  await expect(panel.getByRole('textbox')).toHaveCount(0)
  return panel
}

async function save(page: Page, trial: Trial) {
  await magnify(page, false, async () => {
    await expect(page.getByRole('main')).toBeVisible()
  })
  const panel = await engine(page, trial, FLASH, '服务器默认')
  const bypass = page.getByRole('switch', { name: '离线演示旁路' })
  await expect(bypass).toBeChecked()
  await panel.getByRole('radio', { name: PRO }).check()
  await button(panel, '保存模型').click()
  await expect(page.getByText('组织模型已保存。', { exact: true })).toBeVisible()
  await expect(bypass).toBeChecked()
  await expect(panel).toContainText('当前生效型号 · ' + PRO)
  await page.reload()
  await page.getByRole('tab', { name: 'AI 引擎与技能' }).click()
  await expect(panel.getByRole('radio', { name: PRO })).toBeChecked()
  await expect(panel).toContainText('组织已保存')
}

async function conflict(page: Page, other: Page, trial: Trial) {
  const main = await engine(page, trial, FLASH)
  const stale = await engine(other, trial, FLASH)
  const choice = stale.getByRole('radio', { name: PRO })
  await choice.check()
  const bypass = page.getByRole('switch', { name: '离线演示旁路' })
  await expect(bypass).not.toBeChecked()
  await bypass.click()
  await expect(bypass).toBeChecked()
  await button(stale, '保存模型').click()
  await expect(other.getByText('设置已变更或请求重复，请刷新设置后核对选择。')).toBeVisible()
  await button(other, '刷新设置').click()
  await expect(other.getByRole('switch', { name: '离线演示旁路' })).toBeChecked()
  await expect(choice).toBeChecked()
  await expect(stale).toContainText('当前生效型号 · ' + FLASH)
  await expect(stale).toContainText('待保存 · ' + PRO)
  await bypass.click()
  await expect(bypass).not.toBeChecked()
  await expect(main).toContainText('当前生效型号 · ' + FLASH)
  await page.getByRole('tab', { name: '操作与外发记录' }).click()
  await page.getByRole('tab', { name: 'AI 脱敏外发记录', exact: true }).click()
  await expect(page.getByRole('columnheader', { name: '实际型号' })).toBeVisible()
  for (const model of [FLASH, PRO])
    await expect(page.getByRole('cell', { name: model, exact: true }).first()).toBeVisible()
}

async function conversation(page: Page, trial: Trial) {
  await page.goto(trial.origin + '/projects/' + trial.project + '/stages/6')
  const assistant = page.getByRole('complementary', { name: 'DeepSeek 助手' })
  await expect(page.getByRole('region', { name: '终审问题' })).toBeVisible()
  if (!(await assistant.isVisible())) await button(page, 'DeepSeek 助手').click()
  await assistant.getByRole('tab', { name: '对话', exact: true }).click()
  const panel = assistant.getByRole('tabpanel', { name: '对话', exact: true })
  const log = panel.getByRole('log', { name: '对话记录' })
  const ids = new Set<string>()
  page.on('request', (r) => {
    if (r.url().endsWith('/assistant-messages') && r.method() === 'POST') {
      const body: unknown = r.postDataJSON()
      if (body && typeof body === 'object' && 'requestId' in body && typeof body.requestId === 'string')
        ids.add(body.requestId)
    }
  })
  await panel.getByRole('textbox', { name: '助手消息' }).fill(PROMPT)
  await button(panel, '发送').click()
  await expect(log.getByRole('alert')).toContainText('重试将作为新问题发送')
  await expect(log).toContainText(PROMPT)
  expect(ids.size).toBe(1)
  await button(log, '重试发送').click()
  await expect(log).toContainText(ANSWER)
  await expect(panel).toContainText('AI 建议，请以原文和规则校验为准')
  expect(ids.size).toBe(2)
  await log.getByRole('button', { name: /^查看来源 s1 · .+ · 第 [1-9]\d* 页$/ }).click()
  const modal = page.getByRole('dialog', { name: '原文核对' })
  await expect(modal.getByTestId('preview-highlight')).toBeVisible()
  await expect(modal).toContainText('账号水印')
  await page.keyboard.press('Escape')
  await expect(modal).toBeHidden()
}

async function online(page: Page, trial: Trial) {
  const other = await page.context().newPage()
  try {
    await conflict(page, other, trial)
    await conversation(page, trial)
    const rail = button(other, '展开侧栏')
    if (await rail.isVisible()) await rail.click()
    await button(other, '退出登录').click()
    await expect(other).toHaveURL(trial.origin + '/login')
    await expect(page).toHaveURL(trial.origin + '/login')
    await expect(page.getByText(ANSWER)).toHaveCount(0)
    await expect(page.getByRole('log', { name: '对话记录' })).toHaveCount(0)
  } finally {
    await other.close()
  }
}

async function restart(page: Page, trial: Trial) {
  await engine(page, trial, PRO)
  await page.goto(trial.origin + '/history-bids')
  await expect(page.getByRole('cell', { name: '系统归档' })).toBeVisible()
  await page.goto(trial.origin + '/projects/' + trial.project + '/stages/6')
  const files = page.getByRole('region', { name: '正式成品' })
  await expect(files).toContainText('已投归档')
  for (const format of ['Word', 'PDF'])
    await expect(button(files, '下载 ' + format + ' 定稿')).toBeEnabled()
  await expect(button(files, '归档沉淀')).toHaveCount(0)
}

async function run() {
  const trial = input()
  const mode = process.argv[2]
  await sandbox(trial.origin, async (page) => {
    await login(page, trial)
    if (mode === 'settings') await save(page, trial)
    else if (mode === 'online') await online(page, trial)
    else if (mode === 'restart') await restart(page, trial)
    else throw Error('无效场景')
    console.log('实服会话通过', mode)
  })
}

run().catch((error: unknown) => {
  const refs = error instanceof Error ? error.stack?.match(/trial\w+\.ts:\d+/g) : []
  console.error('会话核验失败', refs)
  process.exitCode = 1
})
