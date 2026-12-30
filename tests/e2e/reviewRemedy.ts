// 用正式报告的位置与本版水印页交叉核对，不以同名标题或模糊文本替代具体位置。
// 没有行列时只能提示范围。版本变化后重读服务，不能复用旧问题。
import { expect, type Locator, type Page } from '@playwright/test'

import type { Item, Review } from './reviewActions'
import { button, type Verify } from './reviewStack'

const MARK = 'mark[aria-current="location"]'
const BACK = '返回阶段 6 复核'

function issueButton(page: Page, item: Item) {
  return page
    .getByRole('region', { name: '终审问题' })
    .getByRole('button', { name: item.title, exact: true })
    .and(page.locator('[aria-description*="章节 ' + item.section + ' ·"]'))
}

function spot(item: Item) {
  return (
    '章节 ' + item.section + ' · 第 ' + item.row + ' 行' + (item.column ? ' 第 ' + item.column + ' 列' : '')
  )
}

type Chapter = { id: string; mode: string; human: string }
const FIXTURE = new Map([
  ['r-d2-19', { mode: 'template', row: 2, column: 0 }],
  ['t-key', { mode: 'key', row: 3, column: 1 }],
  ['r-d2-23', { mode: 'technical', row: 3, column: 1 }],
])

async function openOriginal(page: Page, item: Item, report: Review) {
  const [reply] = await Promise.all([
    page.waitForResponse(
      (r) => new URL(r.url()).pathname.endsWith('/sections') && r.request().method() === 'GET',
    ),
    button(page.getByRole('region', { name: '问题详情' }), '打开位置去整改').click(),
  ])
  expect(reply.status()).toBe(200)
  const book: { revision: number; package: string; sections: Chapter[] } = await reply.json()
  expect(book.revision).toBe(report.revision)
  expect(book.package).toBe(report.package)
  const rows = book.sections.filter((row) => row.id === item.section)
  const position = FIXTURE.get(item.section)
  if (rows.length !== 1 || !rows[0] || !position) throw Error('终审章节与脱敏样例不符')
  expect({ mode: rows[0].mode, row: item.row, column: item.column }).toEqual(position)
  return rows[0].human.replace(/\r\n?/g, '\n')
}

async function focusedSpot(page: Page, item: Item, original: string) {
  const chapter = page.getByRole('region', { name: '章节核对' })
  const focus = chapter.getByRole('group', { name: '终审位置 · ' + spot(item), exact: true })
  await expect(focus).toHaveAccessibleName('终审位置 · ' + spot(item))
  await expect(focus).toBeFocused()
  const mark = focus.locator(':scope > ' + MARK)
  await expect(mark).toHaveCount(1)
  await expect(mark).toBeVisible()
  const hit = await mark.evaluate((node) => {
    const pre = node.closest('pre')
    if (!pre) throw Error('缺少固定文本')
    const range = document.createRange()
    range.selectNodeContents(pre)
    range.setEndBefore(node)
    return { prefix: range.toString(), full: pre.textContent, value: node.textContent }
  })
  const lines = original.split('\n')
  const line = lines[item.row - 1]
  if (!line) throw Error('目标原文不存在')
  const expected = item.column ? line.split('｜')[item.column - 1] : line
  expect(hit.full === original).toBe(true)
  expect(hit.prefix === lines.slice(0, item.row - 1).join('\n') + '\n').toBe(true)
  expect(hit.value === expected).toBe(true)
}

/** 验证同名条目通过位置区分，原文核对只标出一个当次待核位置。 */
export async function locate(page: Page, item: Item, report: Review) {
  const control = issueButton(page, item)
  await expect(control).toHaveAccessibleDescription(new RegExp(spot(item) + '$'))
  await control.click()
  const original = await openOriginal(page, item, report)
  await expect(page).toHaveURL(/\/stages\/4#/)
  const address = new URLSearchParams(new URL(page.url()).hash.slice(1))
  expect(address.get('target')).toBe(item.section)
  expect(address.get('issue')).toBe(item.id)
  expect(address.get('scan')).toBe(String(report.review))
  await expect(page.locator(MARK)).toHaveCount(1)
  await focusedSpot(page, item, original)
  await expect(page.locator(MARK)).toContainText('【待补充')
}

/** 第一阶段读取绑定水印原件。第二阶段空组不能直接推断为无偏离。 */
export async function source(page: Page, chapter: Locator, item: Item, report: Review) {
  const hash = new URL(page.url()).hash
  if (!item.column) {
    await expect(chapter).toContainText('当前没有槽位赋值入口')
    const [reply] = await Promise.all([
      page.waitForResponse((response) => new URL(response.url()).pathname.endsWith('/previews')),
      button(chapter, '回阶段 1 核对范本').click(),
    ])
    await expect(page).toHaveURL(/\/stages\/1#/)
    expect(reply.status()).toBe(200)
    expect(reply.headers()['cache-control']).toContain('no-store')
    const params = new URL(reply.url()).searchParams
    expect(params.get('anchorId')).toBe('d2-19')
    expect(params.get('revision')).toBe(String(report.revision))
    const panel = page.getByRole('region', { name: '原文核对' })
    await expect(panel.locator('figure')).toHaveAttribute('data-anchor', 'd2-19')
    await expect(panel.locator('figure')).toHaveAttribute('data-revision', String(report.revision))
    await expect(panel.getByRole('img', { name: '带水印原文第 4 页' })).toBeVisible()
    await expect(panel.getByTestId('preview-highlight')).toBeVisible()
  } else {
    await button(chapter, '回阶段 2 修改源数据').click()
    await expect(page).toHaveURL(/\/stages\/2#/)
    const group = item.section === 't-key' ? '废标红线' : '技术参数'
    const nav = page.getByRole('navigation', { name: '匹配分组' })
    await expect(button(nav, group)).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByText(/不能据此认定无偏离/)).toBeVisible()
  }
  expect(new URL(page.url()).hash).toBe(hash)
  await button(page, BACK).click()
  await expect(page).toHaveURL(/\/stages\/6#/)
  expect(new URL(page.url()).hash).toBe(hash)
  await expect(issueButton(page, item)).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('region', { name: '问题详情' })).toContainText(spot(item))
}

/** 对缺少明确位置的两项只核对范围。返回后不能跳到另一条同名问题。 */
export async function rangeOnly(page: Page, result: Review) {
  for (const rule of ['LEGACY_UNVERIFIED', 'SIGN_DATE']) {
    const item = result.issues.find((row) => row.rule === rule)
    if (!item || item.row || item.column || item.section) throw Error('范围提示没有如实保留')
    const control = button(page.getByRole('region', { name: '终审问题' }), item.title)
    await control.click()
    await button(page.getByRole('region', { name: '问题详情' }), '打开位置去整改').click()
    const range = page.getByRole('region', { name: '范围核对' })
    await expect(range).toContainText(item.title)
    await expect(page.locator(MARK)).toHaveCount(0)
    await expect(page.getByRole('region', { name: '章节核对' })).toHaveCount(0)
    await button(page, BACK).click()
    await expect(control).toHaveAttribute('aria-pressed', 'true')
  }
}

/** 从另一正式会话改稿后，当前定位的返回按钮与直达均不可越级。 */
export async function reopened(page: Page, verify: Verify) {
  const old = page.url()
  expect(await verify('M')).toBe('reopened')
  await button(page, BACK).click()
  await expect(page.locator('.review-return [role=alert]')).toBeVisible()
  expect(page.url()).toBe(old)
  await page.reload()
  await expect(page.getByRole('alert').first()).toBeVisible()
  await expect(page.locator(MARK)).toHaveCount(0)
}
