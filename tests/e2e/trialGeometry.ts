// 在实际浏览器测量可见视口、独立滚动域和命中目标。截图只包含临时合成业务数据。
// 不用自动滚动来修正本应常驻的底栏或工具条。长内容区另行验证能滚动到最后一项。
import { expect, type Locator, type Page } from '@playwright/test'

import { button } from './reviewStack'

/** 等布局切换和字体排版完成，避免用固定延时掩盖裁切。 */
export async function settled(page: Page) {
  await page.evaluate(async () => {
    await document.fonts.ready
    await new Promise<void>((resolve) =>
      requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
    )
    await Promise.all(
      document
        .getAnimations()
        .filter((a) => a instanceof CSSTransition)
        .map((a) => a.finished),
    )
  })
}

/** 同时检查元素完整边界和点击位置，禁用态只检查显示和尺寸。 */
export async function exposed(target: Locator) {
  await expect(target).toBeVisible()
  const b = await target.boundingBox()
  if (!b) throw Error('缺少元素边界')
  const area = await target.evaluate((e) => {
    const v = window.visualViewport!
    const r = e.getBoundingClientRect()
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
    return {
      left: v.offsetLeft,
      top: v.offsetTop,
      bottom: v.offsetTop + v.height,
      right: v.offsetLeft + v.width,
      hit: e.contains(hit),
    }
  })
  expect(b.y).toBeGreaterThanOrEqual(area.top)
  expect(b.x).toBeGreaterThanOrEqual(area.left)
  expect(b.y + b.height).toBeLessThanOrEqual(area.bottom)
  expect(b.x + b.width).toBeLessThanOrEqual(area.right)
  if (await target.isEnabled()) expect(area.hit).toBe(true)
  return b.y + b.height
}

async function footer(rail: Locator) {
  const foot = rail.locator('footer')
  await exposed(foot.locator('.member'))
  const logout = button(foot, '退出登录')
  const bottom = await exposed(logout)
  await exposed(foot.getByRole('link', { name: '系统设置' }))
  const themes = foot.getByRole('button', { name: /主题|浅色|深色|跟随|明亮|暗色|系统/ })
  expect(await themes.count()).toBeGreaterThan(0)
  for (const t of await themes.all()) await exposed(t)
  return bottom
}

/** 最近项目独立滚动，头尾操作不挤压页脚。在列表页实点主题并试点退出。 */
export async function sidebar(page: Page, projects: boolean) {
  const rail = page.getByRole('complementary', { name: '工作台侧栏' })
  const at = await footer(rail)
  const middle = rail.locator('.middle')
  await middle.evaluate((e) => {
    e.scrollTop = 0
  })
  if (projects) await exposed(middle.locator('.recent').first())
  const gap = await middle.evaluate((e) => {
    e.scrollTop = e.scrollHeight
    return e.scrollHeight - e.clientHeight
  })
  if (projects) {
    await exposed(button(middle, '快捷新建'))
    await button(rail, '退出登录').click({ trial: true })
    if (await button(rail, '收起侧栏').isVisible()) {
      const group = rail.getByRole('group', { name: '主题' })
      const options = group.getByRole('button')
      await expect(options).toHaveCount(3)
      for (const option of await options.all()) {
        await option.click()
        await expect(option).toHaveAttribute('aria-pressed', 'true')
        expect(await footer(rail)).toBe(at)
      }
    }
  }
  expect(await footer(rail)).toBe(at)
  await middle.evaluate((e) => {
    e.scrollTop = 0
  })
  return { bottom: at, gap }
}

async function limits(page: Page) {
  const dims = await page.evaluate(() => {
    const root = document.documentElement
    const v = window.visualViewport!
    const board = document.querySelector('.board')?.getBoundingClientRect()
    const main = document.querySelector('main')
    return {
      width: v.width,
      height: v.height,
      overflow: root.scrollWidth - root.clientWidth,
      main: main ? main.scrollWidth - main.clientWidth : 0,
      bottom: board?.bottom ?? 0,
      visible: v.height + v.offsetTop,
    }
  })
  expect(dims.overflow).toBe(0)
  expect(dims.main).toBe(0)
  expect(dims.bottom).toBeLessThanOrEqual(dims.visible + 0.5)
  return dims
}

async function scrollEdges(root: Locator) {
  const edges = await root.evaluate((host) => {
    const regions = [host, ...host.querySelectorAll('*')].filter(
      (e): e is HTMLElement => e instanceof HTMLElement && e.clientHeight > 0 && e.clientWidth > 0,
    )
    const vertical = regions.filter(
      (e) => /auto|scroll/.test(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight,
    )
    const horizontal = regions.filter(
      (e) => /auto|scroll/.test(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth,
    )
    const failed = []
    for (const e of vertical) {
      e.scrollTop = e.scrollHeight
      if (Math.abs(e.scrollHeight - e.clientHeight - e.scrollTop) > 1) failed.push('末行')
      e.scrollTop = 0
      if (e.scrollTop !== 0) failed.push('首行')
    }
    for (const e of horizontal) {
      e.scrollLeft = e.scrollWidth
      if (Math.abs(e.scrollWidth - e.clientWidth - e.scrollLeft) > 1) failed.push('末列')
      e.scrollLeft = 0
      if (e.scrollLeft !== 0) failed.push('首列')
    }
    return { vertical: vertical.length, horizontal: horizontal.length, failed }
  })
  expect(edges.failed).toEqual([])
  return edges
}

async function ocr(dialog: Locator) {
  const left = dialog.locator('.page-image')
  const right = dialog.getByRole('region', { name: '识别字段' })
  const ok = button(dialog, '确认核对无误并落库')
  const before = await exposed(ok)
  await exposed(button(dialog, '关闭'))
  const size = await dialog.evaluate(() => [innerWidth, innerHeight])
  for (const [moving, fixed] of [
    [left, right],
    [right, left],
  ] as const) {
    const other = await fixed.evaluate((e) => e.scrollTop)
    const offset = await moving.evaluate((e) => {
      e.scrollTop = e.scrollHeight
      return e.scrollTop
    })
    if (size[0] === 1024 && size[1] === 576) expect(offset).toBeGreaterThan(0)
    expect(await fixed.evaluate((e) => e.scrollTop)).toBe(other)
    expect(await exposed(ok)).toBe(before)
  }
  console.log(
    'OCR',
    size,
    before,
    await left.evaluate((e) => e.scrollTop),
    await right.evaluate((e) => e.scrollTop),
  )
  await ok.click({ trial: true })
}

async function actions(root: Locator) {
  const entries = root.locator(
    'button:visible,a[href]:visible, input:visible, select:visible,textarea:visible',
  )
  const last = entries.last()
  if (!(await entries.count())) return
  // 主阅读区仍可能有剩余滚动距离。先滚到底，再定位嵌套表格的末项。
  await root.evaluate((e) => {
    e.scrollTop = e.scrollHeight
  })
  await last.scrollIntoViewIfNeeded()
  await exposed(last)
  if (await last.isEnabled()) await last.click({ trial: true })
}

/** 弹窗打开时不穿透检查背后的工作区。每次都在任何滚动操作前核对 OCR 确认栏。 */
export async function measure(page: Page, name: string) {
  await settled(page)
  const dims = await limits(page)
  const dialog = page.getByRole('dialog').last()
  if (await dialog.isVisible()) {
    await exposed(dialog)
    if (name === 'ocr') await ocr(dialog)
    await actions(dialog)
    const edges = await scrollEdges(dialog)
    if (name === 'ocr') {
      const ok = button(dialog, '确认核对无误并落库')
      await exposed(ok)
      await ok.click({ trial: true })
    }
    return { ...dims, ...edges }
  }
  if (name === 'login') {
    await exposed(button(page, '登录工作台'))
    return dims
  }
  const bar = await sidebar(page, name === 'projects')
  const main = page.locator('.content main')
  await actions(main)
  const edges = await scrollEdges(main)
  return { ...dims, ...edges, ...bar }
}
