// 验证真实同源目录、双区编辑、手动回退和两个下游阶段的可操作性。
// 不替换接口响应，不记录登录参数、原文或草稿。
import { randomUUID } from 'node:crypto'

import { expect, type Locator, type Page, type Request, type Response, test } from '@playwright/test'

import { trackJob, type Trial, withAuthoring } from './authoringStack'
import { localOnly } from './libraryStack'

const TEST_MS = 1_200_000
const TIMEOUT = 30_000
const TASK_MS = 180_000
const TITLE = '本轮页面人工章节'
const TEXT = '本轮人工核实项目内容。'
const NEXT = '确认大纲，进入内容填充'
const SAVE = '保存版本快照'

function button(root: Page | Locator, name: string) {
  return root.getByRole('button', { name, exact: true })
}

function body(page: Page) {
  return page.getByRole('textbox', { name: '人工正文区' })
}

async function submit(page: Page, control: Locator, method: string, suffix: string, status = 200) {
  const [reply] = await Promise.all([
    page.waitForResponse(
      (r) => r.request().method() === method && new URL(r.url()).pathname.endsWith(suffix),
      { timeout: TASK_MS },
    ),
    control.click(),
  ])
  expect(reply.status()).toBe(status)
  return reply
}

async function generate(page: Page, name: string, suffix: string) {
  await trackJob(page, TASK_MS, () => submit(page, button(page, name), 'POST', suffix, 202))
}

async function login(page: Page, trial: Trial) {
  await page.goto(trial.origin + '/login')
  try {
    await page.getByLabel('内部工作账号').fill(trial.account)
    await page.getByLabel('登录密码').fill(trial.password)
    await button(page, '登录工作台').click()
  } catch {
    throw Error('登录临时成员失败')
  }
  await expect(page).toHaveURL(trial.origin + '/projects')
  await page.goto(trial.origin + '/projects/' + trial.project + '/stages/3')
  await generate(page, '生成大纲', '/outline-plans')
  await expect(button(page, '添加章节')).toBeEnabled({ timeout: TASK_MS })
}

async function outline(page: Page, trial: Trial) {
  const panel = page.getByRole('region', { name: '章节编辑与评分项映射' })
  const tree = page.getByRole('navigation', { name: '大纲目录' })
  await button(tree, '技术服务方案').click()
  await expect(panel.getByRole('textbox', { name: '章节标题' })).toBeDisabled()
  await button(page, '添加章节').click()
  await page.getByRole('textbox', { name: '章节标题' }).fill(TITLE)
  const scores = panel.getByRole('checkbox', { name: /评分/ })
  const count = await scores.count()
  expect(count).toBeGreaterThanOrEqual(2)
  for (let i = 0; i < count; i++) await scores.nth(i).check()
  await panel
    .getByRole('checkbox', { name: /绑定资料/ })
    .first()
    .check()
  await button(page, '删除章节').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await expect(button(dialog, '确认删除')).toBeVisible()
  await button(dialog, '取消').click()
  await submit(page, button(page, '保存大纲'), 'PUT', '/outlines/1')
  await expect(button(page, NEXT)).toBeEnabled()
  await page.reload()
  await expect(page.getByRole('button', { name: new RegExp(TITLE) })).toBeVisible()
  await submit(page, button(page, NEXT), 'POST', '/stages/3/confirmations')
  await expect(page).toHaveURL(trial.origin + '/projects/' + trial.project + '/stages/4')
}

async function select(page: Page) {
  const nav = page.getByRole('navigation', { name: '章节树' })
  await nav.getByRole('button', { name: new RegExp(TITLE) }).click()
  await expect(body(page)).toBeVisible()
}

async function fixed(page: Page) {
  const tree = page.getByRole('navigation', { name: '章节树' })
  const chapter = page.getByRole('region', { name: '章节核对' })
  for (const title of ['投标函', '开标一览表', '分项报价表', '商务偏离表', '技术偏离表']) {
    await button(tree, title).click()
    await expect(chapter.getByRole('heading', { name: title, exact: true })).toBeVisible()
    await expect(body(page)).toHaveCount(0)
    await expect(button(chapter, '生成草稿')).toHaveCount(0)
    await expect(chapter.locator('.fixed-copy')).toContainText(
      title === '投标函' ? '【待补充：单位】' : '462.00',
    )
  }
}

async function saveText(page: Page, path: string, code = 200) {
  await button(page, SAVE).click()
  return submit(
    page,
    button(page.getByRole('dialog', { name: '核对正文修改' }), '确认保存'),
    'PUT',
    path,
    code,
  )
}

async function conflict(page: Page, path: string) {
  const local = '保留的本地修改。'
  const remote = '另一页面保存的修改。'
  await body(page).fill('【待补充：补录说明】')
  const gap = page.getByRole('region', { name: '待补充清单' })
  await gap.getByRole('button', { name: /补录说明/ }).click()
  const fill = button(page.getByRole('region', { name: '人工编辑' }), '【待补充：补录说明】')
  await expect(fill).toBeFocused()
  await fill.click()
  await page.getByLabel('核实后的内容').fill(local)
  await button(page, '填入正文').click()
  await expect(body(page)).toHaveValue(local)
  const peer = await page.context().newPage()
  try {
    await peer.goto(page.url())
    await select(peer)
    await body(peer).fill(remote)
    await saveText(peer, path)
    await expect(button(peer, SAVE)).toBeDisabled()
  } finally {
    await peer.close()
  }
  const failed = await saveText(page, path, 409)
  expect(await failed.json()).toMatchObject({ code: 'STALE_VERSION' })
  await expect(body(page)).toHaveValue(local)
  await button(page, '刷新成果').click()
  const compare = page.getByRole('region', { name: '保存冲突' })
  await expect(compare).toContainText(local)
  await expect(compare).toContainText(remote)
  await button(compare, '保留本地编辑').click()
  await button(page, '确认保留').click()
  await expect(body(page)).toHaveValue(local)
  await saveText(page, path)
  await expect(button(page, SAVE)).toBeDisabled()
  await page.reload()
  await select(page)
  await expect(body(page)).toHaveValue(local)
}

async function edit(page: Page) {
  await fixed(page)
  await select(page)
  await body(page).fill(TEXT)
  const first = await submit(page, button(page, SAVE), 'PUT', '')
  const path = new URL(first.url()).pathname
  expect(path).toMatch(/\/sections\/u-[0-9a-f]{32}$/)
  await expect(button(page, SAVE)).toBeDisabled()
  await generate(page, '生成草稿', '/drafts')
  const suggestions = page.getByRole('region', { name: 'AI 建议草稿区' })
  await expect(button(suggestions, '插入第 1 段')).toBeEnabled({ timeout: TASK_MS })
  await expect(body(page)).toHaveValue(TEXT)
  await button(suggestions, '替换正文').click()
  await button(page.getByRole('dialog'), '取消').click()
  await expect(body(page)).toHaveValue(TEXT)
  await submit(page, button(suggestions, '插入第 1 段'), 'PUT', path)
  await expect(body(page)).not.toHaveValue(TEXT)
  const combined = await body(page).inputValue()
  expect(combined.startsWith(TEXT) && combined.length > TEXT.length).toBe(true)
  await page.reload()
  await select(page)
  expect((await body(page).inputValue()) === combined).toBe(true)
  await conflict(page, path)
  const confirmed = await submit(page, button(page, '确认本章'), 'POST', '/confirmations')
  return requestId(confirmed)
}

async function restore(page: Page) {
  await button(page, '版本比较').click()
  const diff = page.getByRole('dialog', { name: '版本比较' })
  await expect(diff).toBeVisible()
  await diff.getByRole('combobox', { name: '历史版本' }).selectOption('1')
  const before = await body(page).inputValue()
  expect(before === TEXT).toBe(false)
  let posts = 0
  const count = (r: Request) => {
    if (r.method() === 'POST' && new URL(r.url()).pathname.endsWith('/restorations')) posts++
  }
  page.on('request', count)
  await button(diff, '回退到此版本').click()
  await expect(button(page, '确认回退')).toBeVisible()
  expect(posts).toBe(0)
  expect((await body(page).inputValue()) === before).toBe(true)
  const result = await submit(page, button(page, '确认回退'), 'POST', '/restorations')
  page.off('request', count)
  expect(posts).toBe(1)
  await expect(body(page)).toHaveValue(TEXT)
  const payload: unknown = await result.json()
  if (
    !payload ||
    typeof payload !== 'object' ||
    !('revision' in payload) ||
    typeof payload.revision !== 'number'
  )
    throw Error('缺少回退后的项目版本')
  return { revision: payload.revision, requestId: requestId(result) }
}

function requestId(result: Response) {
  const form: unknown = result.request().postDataJSON()
  if (
    !form ||
    typeof form !== 'object' ||
    !('requestId' in form) ||
    typeof form.requestId !== 'string' ||
    !/^[0-9a-f-]{36}$/.test(form.requestId)
  )
    throw Error('恢复请求号缺失')
  return form.requestId
}

async function locked(page: Page, trial: Trial, revision: number, stage: number, label: string) {
  const nav = page.getByRole('navigation', { name: '阶段推进' })
  const control = button(nav, '阶段 ' + stage + ' · ' + label)
  const title = '阶段 ' + stage + ' · ' + label + ' · 待复核'
  await expect(control).toHaveAttribute('title', title)
  await expect(control).toHaveClass(/\bneeds_review\b/)
  const assistantPanel = page.getByRole('complementary', { name: 'DeepSeek 助手' })
  if (!(await assistantPanel.isVisible())) await button(page, 'DeepSeek 助手').click()
  await assistantPanel.getByRole('tab', { name: '对话' }).click()
  for (const root of [page.getByRole('main'), assistantPanel]) {
    const warnings = root.getByRole('group', { name: '阶段待复核' })
    const flag = warnings.getByText('! ' + title, { exact: true })
    await expect(flag).toBeVisible()
    await expect(flag).toHaveCSS('color', /^rgb\((161, 98, 7|251, 191, 36)\)$/)
  }
  const status = control.locator('small')
  await expect(status).toHaveText('待复核')
  await expect(status).toHaveCSS('color', /^rgb\((161, 98, 7|251, 191, 36)\)$/)
  const project = '/projects/' + trial.project
  const path = project + '/stages/' + stage
  await submit(page, control, 'GET', '/api' + path, 409)
  await expect(page.getByRole('alert')).toContainText('前置步骤')
  await button(page, '关闭阶段提示').click()
  const direct = await page.request.get(trial.origin + path, { maxRedirects: 0 })
  const assistant = await page.request.post(trial.origin + '/api' + project + '/assistant-requests', {
    maxRedirects: 0,
    headers: { Origin: trial.origin },
    data: { requestId: randomUUID(), revision, stage, skill: 'section-draft-writer' },
  })
  for (const reply of [direct, assistant]) {
    expect(reply.status()).toBe(409)
    expect(await reply.json()).toMatchObject({ code: 'STAGE_CONFLICT', detail: {} })
  }
}

test('@M5 目录覆盖、草稿隔离、双前态回退和下游门禁', async ({ page }) => {
  test.setTimeout(TEST_MS)
  await withAuthoring(async (trial, prepare) => {
    const verify = await localOnly(page.context(), trial.origin)
    page.setDefaultTimeout(TIMEOUT)
    await test.step('本机规划', () => login(page, trial))
    await test.step('调整目录、取消删除和人工确认', () => outline(page, trial))
    let auditId = await test.step('核对四表和范本、保存、采纳和冲突恢复', () => edit(page))
    for (const kind of ['unstarted', 'active'] as const) {
      const project = await prepare(kind, auditId)
      const current = { ...trial, project }
      expect(project === trial.project).toBe(kind === 'unstarted')
      await page.goto(trial.origin + '/projects/' + project + '/stages/4')
      await page.reload()
      await select(page)
      const { revision, requestId } = await restore(page)
      auditId = requestId
      await page.reload()
      await select(page)
      await expect(body(page)).toHaveValue(TEXT)
      await locked(page, current, revision, 5, '格式排版')
      await locked(page, current, revision, 6, '合规审查')
    }
    verify()
    return auditId
  })
})
