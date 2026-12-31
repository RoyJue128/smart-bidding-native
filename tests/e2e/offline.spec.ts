// 在真实设置页验证旁路开关、无密钥回退及两类实际台账。
// 只允许同源请求，所有临时身份随验收进程回收。
import { expect, type Page, test } from '@playwright/test'

import { localOnly } from './libraryStack'
import { login, withReview } from './reviewStack'

async function toggle(page: Page) {
  const control = page.getByRole('switch', { name: '离线演示旁路' })
  const before = await control.getAttribute('aria-checked')
  expect(['true', 'false']).toContain(before)
  const [saved] = await Promise.all([
    page.waitForResponse(
      (r) => r.request().method() === 'PUT' && new URL(r.url()).pathname === '/api/settings/offline-modes',
    ),
    control.click(),
  ])
  expect(saved.status()).toBe(200)
  await expect(control).toHaveAttribute('aria-checked', String(before === 'false'))
  await expect(page.getByText('离线偏好已保存。')).toBeVisible()
  await page.reload()
  await expect(control).toHaveAttribute('aria-checked', String(before === 'false'))
  await expect(page.getByText(/离线演示旁路 · 当前不发起外部模型请求/)).toBeVisible()
}

test('@M7 开启和关闭离线旁路，未连接模型时保留业务操作且无外发', async ({ page, context }) => {
  test.setTimeout(450_000)
  await withReview('offline', async (trial) => {
    const verify = await localOnly(context, trial.origin)
    await login(page, trial)
    await page.goto(trial.origin + '/settings')
    await toggle(page)
    await toggle(page)
    await page.getByRole('tab', { name: '操作与外发记录' }).click()
    await expect(page.getByText('切换离线模式', { exact: true })).toHaveCount(2)
    const [ledger] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === '/api/settings/records' &&
          new URL(r.url()).searchParams.get('kind') === 'outbound',
      ),
      page.getByRole('tab', { name: 'AI 脱敏外发记录' }).click(),
    ])
    expect(ledger.status()).toBe(200)
    expect(await ledger.json()).toEqual([])
    await expect(page.getByText('所选时段暂无 AI 外发记录', { exact: true })).toBeVisible()
    await expect(page.getByText(/离线演练不会发起模型请求/)).toBeVisible()
    verify()
  })
})
