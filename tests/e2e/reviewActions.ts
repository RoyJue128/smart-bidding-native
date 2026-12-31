// 真实页面的终审、逐条人工决定和二次确认。只读取回环服务的公开回执。
// 状态与导出许可分别断言，决策前后重新读取服务，不使用简报推断许可。
import { expect, type Locator, type Page } from '@playwright/test'

import { trackJob } from './authoringStack'
import { locate, rangeOnly, reopened, source } from './reviewRemedy'
import { button, type Verify } from './reviewStack'

const WAIT = 240_000
const EXPORT = '终审通过并导出定稿'
const REASON = '已确认接受此风险'

export type Item = {
  section: string
  row: number
  column: number
  rule: string
  id: string
  title: string
  state: string
  kind: string
  risk: string
}
export type Review = {
  package: string
  proofId: string
  review: number
  revision: number
  status: string
  canExport: boolean
  brief: string
  issues: Item[]
  summary: { open: number; red: number; legacy: number }
}

function region(page: Page, name: string) {
  return page.getByRole('region', { name, exact: true })
}

async function post(page: Page, control: Locator, path: string, status = 200) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith(path),
      { timeout: WAIT },
    ),
    control.click(),
  ])
  expect(response.status()).toBe(status)
  return response
}

async function refresh(page: Page): Promise<Review> {
  const [reply] = await Promise.all([
    page.waitForResponse(
      (r) => r.request().method() === 'GET' && new URL(r.url()).pathname.endsWith('/reviews'),
    ),
    button(page, '刷新终审').click(),
  ])
  expect(reply.status()).toBe(200)
  const result: Review = await reply.json()
  expect(result.status).toBe('ready')
  const stats = region(page, '终审统计')
  const expected = result.issues.filter(
    (i) => ['deferred', 'placeholders'].includes(i.kind) && i.risk !== 'green',
  ).length
  expect(result.summary.legacy).toBe(expected)
  await expect(stats.locator('.card').filter({ hasText: '遗留问题' }).locator('strong')).toHaveText(
    String(expected),
  )
  await expect(stats.locator('.card').filter({ hasText: '待处理' }).locator('strong')).toHaveText(
    String(result.summary.open),
  )
  await expect(region(page, '一页式简报')).toContainText(result.brief)
  return result
}

async function waive(page: Page, item: Item, index: number) {
  const list = region(page, '终审问题')
  await list.getByRole('button', { name: item.title, exact: true }).nth(index).click()
  const detail = region(page, '问题详情')
  await expect(detail).toContainText(item.title)
  await button(detail, '填写豁免理由并放行').click()
  const modal = page.getByRole('dialog', { name: '豁免确认' })
  const field = modal.getByRole('textbox', { name: '豁免理由' })
  const save = button(modal, '二次确认并永久留痕')
  await field.fill(REASON)
  await expect(save).toBeDisabled()
  await modal.getByRole('checkbox', { name: '我已核对原文与废标风险' }).check()
  const approved = modal.getByRole('checkbox', { name: '我已核对原文与废标风险' })
  for (const invalid of ['  确认接受此风险  ', '确认 接受 此风险', '确认　接受　此风险']) {
    await field.fill(invalid)
    await expect(approved).toBeDisabled()
    await expect(save).toBeDisabled()
  }
  await field.fill('已确认 接受 此风险')
  await approved.check()
  await post(page, save, '/waivers')
  await expect(modal).toBeHidden()
}

async function processItems(page: Page, initial: Review) {
  let current = initial
  while (!current.canExport) {
    const next = current.issues.find(
      (i) => i.state === 'open' && (i.risk === 'red' || i.kind === 'deferred'),
    )
    if (!next) throw Error('无可核对的必办项')
    await waive(
      page,
      next,
      current.issues.slice(0, current.issues.indexOf(next)).filter((i) => i.title === next.title).length,
    )
    const previous = current
    current = await refresh(page)
    expect(current.summary.open).toBe(previous.summary.open - 1)
    expect(current.summary.legacy).toBe(previous.summary.legacy)
    expect(current.issues.find((i) => i.id === next.id)?.state).toBe('waived')
    expect(current.brief).toBe(initial.brief)
  }
  expect(current.summary.red).toBe(0)
}

async function publish(page: Page, before: Review) {
  await button(page, EXPORT).click()
  const modal = page.getByRole('dialog', { name: '定稿导出' })
  const word = modal.getByRole('checkbox', { name: 'Word（.docx）' })
  const pdf = modal.getByRole('checkbox', { name: 'PDF（.pdf）' })
  const send = button(modal, '二次确认并生成定稿包')
  await word.uncheck()
  await pdf.uncheck()
  await expect(send).toBeDisabled()
  await word.check()
  await pdf.check()
  const [job, report] = await Promise.all([
    page.waitForResponse(
      async (r) => {
        if (!/^\/api\/jobs\/\d+$/.test(new URL(r.url()).pathname) || !r.ok()) return false
        const data: { status: string; kind: string } = await r.json()
        return data.kind === 'final_export' && data.status === 'succeeded'
      },
      { timeout: WAIT },
    ),
    page.waitForResponse(
      async (r) => {
        if (!new URL(r.url()).pathname.endsWith('/reviews') || !r.ok()) return false
        const data: Review = await r.json()
        return data.status === 'published'
      },
      { timeout: WAIT },
    ),
    trackJob(page, WAIT, () => post(page, send, '/exports', 202)),
  ])
  const state: { current: boolean } = await job.json()
  expect(typeof state.current).toBe('boolean')
  console.log('M7 final_export succeeded current=' + String(state.current))
  const published: Review = await report.json()
  expect(published).toMatchObject({
    review: before.review,
    package: before.package,
    proofId: before.proofId,
    revision: before.revision + 1,
    inputRevision: before.revision,
    states: Array(6).fill('confirmed'),
  })
  await expect(region(page, '正式成品')).toBeVisible({ timeout: WAIT })
}

/** 两组均只有绿色检查项时，服务、页面都应显示零项遗留。 */
export async function inspectGreen(page: Page) {
  await expect(region(page, '合规审查与定稿导出')).toBeVisible()
  await trackJob(page, WAIT, () => post(page, button(page, '运行终检'), '/reviews', 202))
  await expect(region(page, '终审问题')).toBeVisible()
  const green = await refresh(page)
  expect(green.summary.legacy).toBe(0)
  for (const kind of ['deferred', 'placeholders']) {
    expect(green.issues.filter((i) => i.kind === kind).map((i) => i.risk)).toEqual(['green'])
  }
}

/** 终检回跳读回只读章和来源，不向表格直接写入，也不采纳自动决定。 */
export async function inspectGaps(page: Page, verify: Verify) {
  await expect(region(page, '合规审查与定稿导出')).toBeVisible()
  await trackJob(page, WAIT, () => post(page, button(page, '运行终检'), '/reviews', 202))
  await expect(region(page, '终审问题')).toBeVisible()
  const result = await refresh(page)
  const missing = result.issues.filter((i) => i.rule === 'PLACEHOLDER')
  expect(missing.length).toBe(3)
  expect(result.summary.legacy).toBe(3)
  expect(result.canExport).toBe(true)
  expect(result.summary.open).toBe(5)
  expect(result.issues.filter((i) => i.rule === 'AMOUNT')).toHaveLength(0)
  for (const issue of missing) {
    await locate(page, issue, result)
    const chapter = region(page, '章节核对')
    await expect(chapter).toContainText('请回到来源核对')
    await expect(chapter.getByRole('textbox')).toHaveCount(0)
    await expect(button(chapter, '确认本章')).toBeDisabled()
    await chapter.getByText('查看本章依据 · 法定来源、评分项和材料').click()
    await source(page, chapter, issue, result)
    expect(await refresh(page)).toEqual(result)
  }
  await rangeOnly(page, result)
  expect(await verify('C')).toBe('controlled')
  const old = page.url()
  await trackJob(page, WAIT, () => post(page, button(page, '运行终检'), '/reviews', 202))
  await expect(region(page, '终审问题')).toBeVisible()
  await expect(page.getByText(/终审定位已失效/)).toBeVisible()
  expect(page.url()).toBe(old)
  await expect(region(page, '终审问题').locator('button[aria-pressed=true]')).toHaveCount(0)
  const newer = await refresh(page)
  expect(newer.review).not.toBe(result.review)
  expect(newer.issues).toEqual(result.issues)
  const template = newer.issues.find((i) => i.section === 'r-d2-19' && i.rule === 'PLACEHOLDER')
  if (!template) throw Error('未找到原范本')
  await locate(page, template, newer)
  await reopened(page, verify)
}

/** 在同一版先证实阻断，再核对整改往返、逐项留痕和仅一次人工放行。 */
export async function inspectReview(page: Page, verify: Verify) {
  await expect(region(page, '合规审查与定稿导出')).toBeVisible()
  await trackJob(page, WAIT, () => post(page, button(page, '运行终检'), '/reviews', 202))
  await expect(region(page, '终审问题')).toBeVisible()
  const initial = await refresh(page)
  expect(initial.summary.legacy).toBeGreaterThan(0)
  expect(initial.canExport).toBe(false)
  expect(initial.summary.red).toBeGreaterThan(0)
  expect(await verify('B')).toBe('blocked')
  await button(page, EXPORT).click()
  const blocked = page.getByRole('dialog', { name: '导出已被阻断' })
  const issue = initial.issues.find((i) => i.risk === 'red' && i.state === 'open')
  if (!issue) throw Error('无待处置的高风险项')
  const blocker = blocked.getByRole('article', { name: issue.title, exact: true }).first()
  await expect(button(blocker, '豁免留痕')).toBeVisible()
  await button(blocker, '去整改').click()
  await expect(page).toHaveURL(/\/stages\/[1-5]/)
  await button(page, '返回阶段 6 复核').click()
  await expect(page).toHaveURL(/\/stages\/6/)
  await processItems(page, await refresh(page))
  await page.reload()
  await expect(region(page, '终审问题')).toBeVisible()
  expect((await refresh(page)).canExport).toBe(true)
  expect(await verify('R')).toBe('ready')
  await trackJob(page, WAIT, () => post(page, button(page, '运行终检'), '/reviews', 202))
  await expect(region(page, '终审问题')).toBeVisible()
  const next = await refresh(page)
  expect(next.revision).toBe(initial.revision)
  expect(next.review).not.toBe(initial.review)
  expect(next.summary).toEqual(initial.summary)
  expect(next.canExport).toBe(false)
  expect(next.issues.some((item) => item.state === 'waived')).toBe(false)
  await processItems(page, next)
  const tables: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname.endsWith('/tables')) tables.push(url.searchParams.get('revision') ?? '')
  })
  await publish(page, next)
  return () => expect(tables.filter((v) => v !== String(next.revision))).toEqual([])
}

/** 两种归档均需主动选择、核对并确认。只有线下已投提交当前快照。 */
export async function archive(
  page: Page,
  action: Locator,
  mode: 'submitted' | 'abandoned',
  verify: Verify,
) {
  await action.click()
  const modal = page.getByRole('dialog', { name: '归档项目确认' })
  await modal
    .getByRole('radio', { name: mode === 'submitted' ? '线下已投' : '中止 / 放弃本次投标' })
    .check()
  const confirm = button(modal, '二次确认归档')
  await expect(confirm).toBeDisabled()
  await modal.getByRole('checkbox', { name: '我已核对项目与归档方式' }).check()
  // 重定向会释放浏览器响应体，向本轮服务观测器读取同一份实际发送的回执。
  await post(page, confirm, '/archives')
  const body: unknown = JSON.parse(await verify('T'))
  expect(body).toMatchObject(
    mode === 'submitted'
      ? { mode, history: expect.any(Number), job: expect.any(Number), snapshot: expect.any(Number) }
      : { mode, history: null, job: null, snapshot: null },
  )
  if (mode === 'submitted') {
    if (!body || typeof body !== 'object' || !('history' in body) || typeof body.history !== 'number')
      throw Error('缺少已投历史编号')
    await expect(page).toHaveURL(new RegExp('/history-bids#archive-' + body.history + '$'))
  } else await expect(page).toHaveURL(/\/projects$/)
  await expect(modal).toBeHidden()
}
