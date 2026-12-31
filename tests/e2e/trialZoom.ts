// 使用临时空配置和无站点权限的本机扩展设置桌面缩放。
// CDP 视觉视口放大只用于侧栏和长标题对照，两种度量不能互相代替。
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { chromium, expect, type Page, type Worker } from '@playwright/test'

import { localOnly } from './libraryStack'
import { button } from './reviewStack'
import { exposed, settled, sidebar } from './trialGeometry'

type Tabs = {
  query(args: { active: true }): Promise<{ id: number }[]>
  setZoom(id: number, ratio: number): Promise<void>
  getZoom(id: number): Promise<number>
}

export type Zoom = (ratio: number) => Promise<void>

async function set(worker: Worker, page: Page, ratio: number) {
  const value = await worker.evaluate(async (scale) => {
    const tabs = (globalThis as typeof globalThis & { chrome: { tabs: Tabs } }).chrome.tabs
    const [tab] = await tabs.query({ active: true })
    if (!tab) throw Error('缺少当前标签页')
    await tabs.setZoom(tab.id, scale)
    return tabs.getZoom(tab.id)
  }, ratio)
  expect(value).toBeCloseTo(ratio, 4)
  await page.waitForFunction((scale) => Math.abs(window.devicePixelRatio - scale) < 0.001, ratio)
  await settled(page)
}

function extension(dir: string) {
  const manifest = {
    manifest_version: 3,
    name: 'Local zoom',
    version: '1.0',
    background: { service_worker: 'zoom.js' },
  }
  writeFileSync(join(dir, 'manifest.json'), JSON.stringify(manifest))
  writeFileSync(join(dir, 'zoom.js'), 'chrome.runtime.onInstalled.addListener(()=>{})')
}

/** 只打开本轮回环来源。外链、WebSocket、浏览器启动或清理有误均中止。 */
export async function sandbox(origin: string, run: (page: Page, zoom: Zoom) => Promise<void>) {
  const dir = mkdtempSync(join(tmpdir(), 'trial-zoom-'))
  try {
    extension(dir)
    const ctx = await chromium.launchPersistentContext('', {
      chromiumSandbox: true,
      channel: 'chromium',
      args: ['--disable-extensions-except=' + dir, '--load-extension=' + dir],
      viewport: { width: 1280, height: 720 },
      deviceScaleFactor: 1,
      reducedMotion: 'reduce',
      serviceWorkers: 'block',
    })
    try {
      const check = await localOnly(ctx, origin)
      const w = ctx.serviceWorkers()[0] ?? (await ctx.waitForEvent('serviceworker', { timeout: 10000 }))
      const page = ctx.pages()[0]
      if (!page) throw Error('未取得隔离浏览器')
      page.setDefaultTimeout(15000)
      await run(page, (ratio) => set(w, page, ratio))
      check()
    } finally {
      await ctx.close()
    }
  } finally {
    rmSync(dir, { recursive: true })
  }
}

/** 只在 1440×900、DPR 1 做视觉放大对照，断言实际可见边界和任务收展。 */
export async function magnify(page: Page, workspace: boolean, capture: () => Promise<void>) {
  await page.setViewportSize({ width: 1440, height: 900 })
  const cdp = await page.context().newCDPSession(page)
  try {
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1.05 })
    await page.waitForFunction(() => Math.abs(visualViewport!.scale - 1.05) < 0.001)
    await settled(page)
    const dims = await page.evaluate(() => [innerHeight, devicePixelRatio, visualViewport!.height])
    expect(dims[0]).toBe(900)
    expect(dims[1]).toBe(1)
    expect(dims[2]).toBeCloseTo(900 / 1.05, 2)
    await capture()
    const { bottom } = await sidebar(page, false)
    console.log('visual 105%', dims, bottom)
    if (workspace) {
      const toggle = button(page, 'DeepSeek 助手')
      await exposed(toggle)
      const assistant = page.getByRole('complementary', { name: 'DeepSeek 助手' })
      if (!(await assistant.isVisible())) await toggle.click()
      await assistant.getByRole('tab', { name: '任务' }).click()
      const jobs = assistant.getByRole('tabpanel', { name: '任务', exact: true })
      await expect(jobs).toBeVisible()
      await jobs.getByRole('article').first().waitFor()
      await jobs.evaluate((el) => {
        el.scrollTop = el.scrollHeight
      })
      expect(
        await jobs.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop),
      ).toBeLessThanOrEqual(1)
      const close = button(assistant, '收起助手')
      await exposed(close)
      await close.click()
      await expect(assistant).toBeHidden()
      await expect(toggle).toBeFocused()
      await exposed(toggle)
      await toggle.click()
      await assistant.getByRole('tab', { name: '对话' }).click()
      expect((await sidebar(page, false)).bottom).toBe(bottom)
    }
  } finally {
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1 })
    await cdp.detach()
  }
}
