// 真实页面覆盖两种桌面尺寸、三主题和侧栏、助手收展。
// 截图仅保留在本次测试输出目录，身份区域遮盖，错误与加载只控制请求时序。
import { expect, type Page, test } from '@playwright/test'

import { localOnly } from './libraryStack'
import { button, login, withReview } from './reviewStack'

async function dimensions(page: Page, width: number) {
  await expect
    .poll(() => page.locator('.rail').evaluate((el) => el.getBoundingClientRect().width))
    .toBe(width)
  await expect
    .poll(() => page.locator('header.context').evaluate((el) => el.getBoundingClientRect().height))
    .toBe(48)
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true)
  await expect
    .poll(() => page.locator('main').evaluate((el) => el.scrollWidth <= el.clientWidth + 1))
    .toBe(true)
}

async function shot(page: Page, tag: string) {
  await page.screenshot({
    path: test.info().outputPath(tag + '.png'),
    animations: 'disabled',
    mask: [
      page.locator('.member'),
      page.locator('input[type="password"]'),
      page.locator('input[type="email"]'),
    ],
  })
}

async function themes(page: Page, width: number) {
  await page.setViewportSize({ width, height: width === 1440 ? 900 : 800 })
  const themes = page.getByRole('group', { name: '主题' })
  for (const mode of ['系统', '浅色', '深色']) {
    await button(themes, mode).click()
    await expect(button(themes, mode)).toHaveAttribute('aria-pressed', 'true')
    await dimensions(page, 240)
    await shot(page, String(width) + '-' + mode)
    await button(page, '收起侧栏').click()
    await dimensions(page, 58)
    await button(page, '展开侧栏').click()
  }
}

async function settings(page: Page, origin: string) {
  await page.goto(origin + '/settings')
  for (const name of ['AI 引擎与技能', '操作与外发记录', '后台任务', '校验规则']) {
    await page.getByRole('tab', { name, exact: true }).click()
    await expect(page.getByRole('tabpanel', { name })).toBeVisible()
    await shot(page, '设置-' + name)
  }
}

test('@M7 两种桌面宽度、三主题、侧栏及项目助手收展', async ({ page, context }) => {
  test.setTimeout(480_000)
  await withReview('visual', async (trial) => {
    const verify = await localOnly(context, trial.origin)
    await page.goto(trial.origin + '/login')
    await expect(button(page, '登录工作台')).toBeVisible()
    await shot(page, '登录')
    await login(page, trial)
    if (await button(page, '展开侧栏').isVisible()) await button(page, '展开侧栏').click()
    for (const width of [1440, 1280]) await themes(page, width)
    await settings(page, trial.origin)
    await page.goto(trial.origin + '/projects/' + trial.project)
    const drawer = page.getByRole('complementary', { name: 'DeepSeek 助手' })
    const toggle = button(page, 'DeepSeek 助手')
    await expect(drawer).toBeVisible()
    await shot(page, '项目助手展开')
    await toggle.click()
    await expect(drawer).toBeHidden()
    await shot(page, '项目助手收起')
    await toggle.click()
    await expect(drawer).toBeVisible()
    verify()
  })
})
