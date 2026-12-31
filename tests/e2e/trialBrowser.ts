// 从匿名管道接收本轮合成账号。产物只保留几何读数、场景名和遮盖身份后的截图。
// 页面走本机实际服务，不改请求、回执、CSS 或 DOM。任何缺失场景均失败。
import { appendFileSync, mkdtempSync } from 'node:fs'
import { join } from 'node:path'

import { expect, type Page } from '@playwright/test'

import { button } from './reviewStack'
import { exposed, measure, settled, sidebar } from './trialGeometry'
import { input } from './trialInput'
import { published } from './trialPublish'
import { walk } from './trialViews'
import { magnify, sandbox, type Zoom } from './trialZoom'

const SIZES = [
  [1280, 720],
  [1280, 800],
  [1440, 900],
  [1920, 1080],
] as const
let scene = '输入'
async function image(page: Page, dir: string, name: string) {
  await page.screenshot({
    path: join(dir, name + '.png'),
    animations: 'disabled',
    mask: [page.locator('.member .text, input[type=email], input[type=password]')],
  })
}

async function toggleRail(page: Page, projects: boolean) {
  const folded = button(page, '展开侧栏')
  if (!(await folded.isVisible())) await button(page, '收起侧栏').click()
  await settled(page)
  await sidebar(page, projects)
  await folded.click()
  await settled(page)
  await expect(page.getByRole('group', { name: '主题' })).toBeVisible()
}

async function chat(page: Page, dir: string, id: string) {
  const assistant = page.getByRole('complementary', { name: 'DeepSeek 助手' })
  const open = button(page, 'DeepSeek 助手')
  if (!(await assistant.isVisible())) await open.click()
  const talk = assistant.getByRole('tab', { name: '对话' })
  await talk.click()
  const box = assistant.getByRole('textbox', { name: '助手消息' })
  await expect(box).toBeDisabled()
  await expect(assistant.getByRole('tabpanel', { name: '对话' })).toContainText(/离线|未配置/)
  await exposed(box)
  await exposed(button(assistant, '发送'))
  await assistant.getByRole('tab', { name: '任务', exact: true }).click()
  const jobs = assistant.getByRole('tabpanel', { name: '任务', exact: true })
  await expect(jobs.getByRole('region', { name: '任务列表' })).toBeVisible()
  const refresh = button(jobs, '刷新')
  await refresh.click()
  await jobs.evaluate((e) => {
    e.scrollTop = e.scrollHeight
  })
  await image(page, dir, id + '-jobs')
  const close = button(assistant, '收起助手')
  await exposed(close)
  await close.click()
  await expect(assistant).toBeHidden()
  await expect(open).toBeFocused()
  await exposed(open)
  await image(page, dir, id + '-collapsed')
  await open.click()
  await talk.click()
}

async function capture(page: Page, dir: string, name: string, id: string) {
  scene = id
  const projects = name === 'projects'
  if (projects || name === 'review') await toggleRail(page, projects)
  await image(page, dir, id)
  const values = await measure(page, name)
  if (name === 'published') {
    for (const title of ['下载 Word 定稿', '下载 PDF 定稿', '归档沉淀']) {
      const action = button(page, title)
      await action.scrollIntoViewIfNeeded()
      await exposed(action)
      await action.click({ trial: true })
    }
  }
  if (name === 'archive') await exposed(button(page, '二次确认归档'))
  appendFileSync(join(dir, 'metrics.jsonl'), JSON.stringify({ id, ...values }) + '\n')
  if (name === 'review') await chat(page, dir, id)
  return 'gap' in values && typeof values.gap === 'number' && values.gap > 0
}

async function matrix(page: Page, zoom: Zoom, dir: string, name: string) {
  let scroll = false
  for (const [width, height] of SIZES) {
    await page.setViewportSize({ width, height })
    for (const ratio of [1, 1.25]) {
      await zoom(ratio)
      const id = [name, width, height, ratio].join('-')
      const result = await capture(page, dir, name, id)
      scroll = scroll || result
    }
  }
  await zoom(1)
  if (name === 'projects') expect(scroll).toBe(true)
  if (name === 'projects' || name === 'review') {
    scene = name + '-visual105'
    await magnify(page, name === 'review', () => image(page, dir, scene))
  }
  await page.setViewportSize({ width: 1280, height: 720 })
  console.log('通过', name, '4 档 × 2 桌面缩放')
}

async function run() {
  const trial = input()
  const dir = mkdtempSync('apps/web/build/trial-screen-')
  console.log(dir)
  await sandbox(trial.origin, async (page, zoom) => {
    const take = (name: string) => matrix(page, zoom, dir, name)
    if (process.argv[2] === 'published') return published(page, trial, take)
    await walk(page, trial, take)
    await button(page, '退出登录').click()
    await expect(page).toHaveURL(trial.origin + '/login')
  })
}

run().catch((error: unknown) => {
  const refs = error instanceof Error ? error.stack?.match(/trial\w+\.ts:\d+/g) : []
  console.error('布局检查失败', scene, refs)
  process.exitCode = 1
})
