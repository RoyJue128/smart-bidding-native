// 通过真实同源页面验证材料、单价改动、导入校验、裁决和规则重算。
// 同一次验收取独立服务回执并核对刷新后状态，不替换业务响应或写出认证状态。
import { randomUUID } from 'node:crypto'

import { expect, type Locator, type Page, type Response, test } from '@playwright/test'

import { localOnly } from './libraryStack'
import { checkBinding, checkRefill, type Trial, withMatching } from './matchingStack'

const TEST_MS = 900_000
const ACTION_MS = 20_000
const JOB_MS = 180_000
const EDIT = '编辑报价与技术参数'
const IMPORT = '导入报价与参数'
const SELECT = '选择匹配材料'
const LIMIT = '限价临近提醒（%）'
const GROUPS = ['废标红线', '资格与资质', '评分项', '技术参数', '报价与零整比']
const REPORT = '电磁兼容型式试验报告'

function button(root: Page | Locator, name: string) {
  return root.getByRole('button', { name, exact: true })
}

function panel(page: Page) {
  return page.getByRole('region', { name: '材料匹配', exact: true })
}

async function submit(page: Page, action: Locator, method: string, suffix: string, status: number) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (reply) => reply.request().method() === method && new URL(reply.url()).pathname.endsWith(suffix),
      { timeout: JOB_MS },
    ),
    action.click(),
  ])
  expect(response.status()).toBe(status)
  return response
}

async function open(page: Page, trial: Trial) {
  await page.goto(trial.origin + '/login')
  try {
    await page.getByLabel('内部工作账号').fill(trial.account)
    await page.getByLabel('登录密码').fill(trial.password)
    await button(page, '登录工作台').click()
  } catch {
    throw Error('未完成临时成员登录')
  }
  await expect(page).toHaveURL(trial.origin + '/projects')
  const url = trial.origin + '/projects/' + trial.project + '/stages/2'
  const [initial] = await Promise.all([
    page.waitForResponse((reply) => new URL(reply.url()).pathname.endsWith('/matches')),
    page.goto(url),
  ])
  await expect(panel(page)).toBeVisible()
  const revision = new URL(initial.url()).searchParams.get('revision')
  if (!revision || !/^[1-9]\d*$/.test(revision)) throw Error('缺少当前项目版本')
  expect(await initial.json()).toMatchObject({
    status: 'empty',
    id: Number(trial.project),
    revision: Number(revision),
    package: '1',
  })
  return Number(revision)
}

async function locked(page: Page, trial: Trial, revision: number) {
  const path = '/projects/' + trial.project
  const next = path + '/stages/3'
  const nav = page.getByRole('navigation', { name: '阶段推进' })
  await submit(page, button(nav, '阶段 3 · 大纲生成'), 'GET', '/api' + next, 409)
  await expect(page.getByRole('alert')).toContainText('前置步骤')
  await button(page, '关闭阶段提示').click()
  const direct = await page.request.get(trial.origin + next, { maxRedirects: 0 })
  const assistant = await page.request.post(trial.origin + '/api' + path + '/assistant-requests', {
    maxRedirects: 0,
    headers: { Origin: trial.origin },
    data: { requestId: randomUUID(), revision, stage: 3, skill: 'tender-clause-extract' },
  })
  for (const response of [direct, assistant]) {
    expect(response.status()).toBe(409)
    expect(await response.json()).toMatchObject({ code: 'STAGE_CONFLICT', detail: {} })
  }
}

async function bind(page: Page, trial: Trial) {
  await button(panel(page), SELECT).click()
  const dialog = page.getByRole('dialog', { name: SELECT })
  await dialog.getByRole('checkbox', { name: REPORT }).check()
  await dialog.getByRole('article', { name: REPORT }).getByLabel('材料用途').selectOption('certificate')
  const code = '同类业绩PERF-001'
  await dialog.getByRole('checkbox', { name: code }).check()
  const contract = dialog.getByRole('article', { name: code })
  await contract.getByLabel('材料用途').selectOption('contract')
  await contract.getByLabel('签约日期').fill('2024-06-18')
  await contract.getByLabel('电压等级（kV）').fill('110')
  await contract.getByLabel('业务范围').fill('输电线路无人机巡检系统销售')
  await confirmBinding(page, dialog, trial)
  await button(panel(page), SELECT).click()
  await checkRefill(dialog, REPORT, code)
  await confirmBinding(page, dialog, trial)
}

async function confirmBinding(page: Page, dialog: Locator, trial: Trial) {
  await button(dialog, '核对已选材料').click()
  const [result, receipt] = await Promise.all([
    page.waitForResponse((r) => new URL(r.url()).pathname.endsWith('/matches')),
    submit(page, button(dialog, '确认并重新匹配'), 'POST', '/match-recalculations', 202),
  ])
  await checkBinding(result, receipt, trial)
  const nav = page.getByRole('navigation', { name: '匹配分组' })
  for (const name of GROUPS)
    await expect(nav.getByRole('button', { name })).toBeVisible({ timeout: JOB_MS })
  await expect(panel(page)).not.toContainText('165万元')
}

async function edit(page: Page) {
  await button(panel(page), EDIT).click()
  const dialog = page.getByRole('dialog', { name: EDIT })
  const label = dialog.getByLabel('第 1 行分项名称')
  if (!(await label.count())) await button(dialog, '新增分项').click()
  await label.fill('固定机场')
  await dialog.getByLabel('第 1 行类型').selectOption('whole')
  await dialog.getByLabel('第 1 行数量').fill('5')
  const price = dialog.getByLabel('第 1 行单价（万元）')
  await price.fill('46')
  await dialog.getByLabel('最大输入功率（W）').fill('750')
  await dialog.getByLabel('最大抗风速度（m/s）').fill('11')
  await dialog.getByLabel('外壳材质').fill('工程塑料')
  await dialog.getByLabel('缺漏金额（万元）').fill('0.00')
  await button(dialog, '校验并预览').click()
  const changes = dialog.getByRole('region', { name: '变更预览' })
  await expect(changes.getByRole('cell', { name: '46', exact: true })).toBeVisible()
  await expect(changes).toContainText('待核算')
  const first = await submit(page, button(dialog, '确认保存'), 'PUT', '/prices', 200)
  expect(await first.json()).toMatchObject({ totals: { totalWan: '230.00' } })
  await expect(panel(page)).toContainText('230.00')
  await button(panel(page), EDIT).click()
  await price.fill('47')
  await button(dialog, '校验并预览').click()
  await expect(changes.getByRole('cell', { name: '47', exact: true })).toBeVisible()
  const saved = await submit(page, button(dialog, '确认保存'), 'PUT', '/prices', 200)
  expect(await saved.json()).toMatchObject({ totals: { totalWan: '235.00' } })
}

async function csv(page: Page, trial: Trial) {
  await button(panel(page), IMPORT).click()
  const dialog = page.getByRole('dialog', { name: IMPORT })
  const control = dialog.getByLabel('报价与参数文件')
  const bad = Buffer.from('itemName,qty,unitPriceWan,role\r\n整机,5,46,whole\r\n异常,0,1,item')
  const file = { name: 'prices.csv', mimeType: 'text/csv' }
  await control.setInputFiles({ ...file, buffer: bad })
  const check = button(dialog, '校验并预览')
  const rejected = await submit(page, check, 'POST', '/price-imports', 422)
  expect(await rejected.json()).toMatchObject({ detail: { row: 3, field: 'qty' } })
  await expect(dialog).toContainText(/第\s*3\s*行/)
  await control.setInputFiles({ ...file, buffer: Buffer.from(trial.prices, 'base64') })
  await submit(page, check, 'POST', '/price-imports', 200)
  await expect(dialog).toContainText('462.00')
  const saved = await submit(page, button(dialog, '确认保存'), 'PUT', '/prices', 200)
  expect(await saved.json()).toMatchObject({ totals: { totalWan: '462.00', ratio: '1.14' } })
  await page.reload()
  await expect(panel(page)).toContainText('462.00')
  await page
    .getByRole('navigation', { name: '匹配分组' })
    .getByRole('button', { name: '报价与零整比' })
    .click()
  await panel(page).getByLabel('假设评标基准价（万元）').fill('472')
  await submit(page, button(panel(page), '试算'), 'POST', '/price-trials', 200)
  await expect(panel(page)).toContainText('36.06')
}

async function image(page: Page, reply: Response, name: RegExp) {
  const result: unknown = await reply.json()
  if (
    !result ||
    typeof result !== 'object' ||
    !('imageBase64' in result) ||
    typeof result.imageBase64 !== 'string'
  )
    throw Error('缺少已授权的原件页')
  const img = page.getByRole('img', { name })
  await expect(img).toBeVisible()
  await expect
    .poll(() =>
      img.evaluate(
        (node, body) =>
          node instanceof HTMLImageElement &&
          node.complete &&
          node.naturalWidth > 0 &&
          node.src === 'data:image/png;base64,' + body,
        result.imageBase64,
      ),
    )
    .toBe(true)
  expect(reply.headers()['cache-control']).toContain('no-store')
}

async function inspect(page: Page, trial: Trial) {
  const nav = page.getByRole('navigation', { name: '匹配分组' })
  await nav.getByRole('button', { name: '资格与资质' }).click()
  const detail = page.getByRole('region', { name: '匹配详情' })
  await page
    .getByRole('region', { name: '匹配项' })
    .getByRole('button', { name: /有效至 2026-03-01，截止日 2026-05-06/ })
    .click()
  await expect(detail).toContainText('CERTIFICATE')
  const original = await submit(page, button(detail, '核对原文'), 'GET', '/previews', 200)
  await image(page, original, /带水印原文第 1 页/)
  await expect(page.getByTestId('preview-highlight')).toBeVisible()
  await page.keyboard.press('Escape')
  const evidence = '企业资料 #' + trial.report + ' · 版本 ' + trial.version + ' · 第 1 页'
  const proof = await submit(
    page,
    button(detail, evidence),
    'GET',
    '/knowledge-assets/' + trial.report + '/previews',
    200,
  )
  expect(new URL(proof.url()).searchParams.get('revision')).toBe(trial.version)
  await image(page, proof, /带水印原件第 1 页/)
  await page.keyboard.press('Escape')
  await button(detail, '处理缺口').click()
  const dialog = page.getByRole('dialog', { name: '人工处理方式' })
  for (const name of ['补素材', '查历史', '暂不响应', '人工说明'])
    await expect(dialog.getByRole('radio', { name })).toBeVisible()
  await dialog.getByRole('radio', { name: '暂不响应' }).check()
  await dialog.getByRole('textbox', { name: '处理理由或说明' }).fill('等待补件终审复核')
  const saved = await submit(page, button(dialog, '保存人工裁决'), 'POST', '/decisions', 200)
  expect(await saved.json()).toMatchObject({ risk: 'red', reviewStage: 6 })
  await expect(detail).toContainText('等待补件终审复核')
  await updateDecision(page, detail, dialog)
}

async function updateDecision(page: Page, detail: Locator, dialog: Locator) {
  await button(detail, '处理缺口').click()
  await dialog.getByRole('radio', { name: '人工说明' }).check()
  await dialog.getByRole('textbox', { name: '处理理由或说明' }).fill('已经核对过期材料的有效期')
  let posted = 0
  function track(request: { url: () => string; method: () => string }) {
    if (request.method() === 'POST' && new URL(request.url()).pathname.endsWith('/decisions')) posted++
  }
  page.on('request', track)
  try {
    await button(dialog, '保存人工裁决').click()
    const confirm = button(dialog, '确认更新裁决')
    await expect(confirm).toBeVisible()
    await expect(detail).toContainText('等待补件终审复核')
    expect(posted).toBe(0)
    const result = await submit(page, confirm, 'POST', '/decisions', 200)
    expect(await result.json()).toMatchObject({ risk: 'red', reviewStage: 0 })
    expect(posted).toBe(1)
  } finally {
    page.off('request', track)
  }
  await expect(detail).toContainText('已经核对过期材料的有效期')
  await expect(button(panel(page), '确认材料匹配，进入大纲生成')).toBeDisabled()
}

async function rules(page: Page, trial: Trial) {
  await page.goto(trial.origin + '/settings')
  await page.getByRole('tab', { name: '校验规则' }).click()
  await page.getByLabel(LIMIT).fill('90')
  await submit(page, button(page, '保存并对进行中项目一键重算'), 'PUT', '/api/settings/rules', 200)
  await expect(page.getByRole('status').filter({ hasText: '已重算企业知识库预警' })).toBeVisible()
  await expect(page.getByRole('link', { name: '查看项目结果' })).toHaveAttribute('href', '/projects')
  const [refreshed] = await Promise.all([
    page.waitForResponse((r) => new URL(r.url()).pathname.endsWith('/matches')),
    page.goto(trial.origin + '/projects/' + trial.project + '/stages/2'),
  ])
  expect(await refreshed.json()).toMatchObject({
    ruleVersion: 1,
    totals: { totalWan: '462.00' },
    findings: expect.arrayContaining([expect.objectContaining({ rule: 'LIMIT', risk: 'amber' })]),
  })
  await expect(panel(page)).toContainText('462.00')
}

test('@M4 双包匹配、报价核算、人工裁决与规则重算', async ({ page }) => {
  test.setTimeout(TEST_MS)
  await withMatching(async (trial) => {
    const verify = await localOnly(page.context(), trial.origin)
    page.setDefaultTimeout(ACTION_MS)
    const revision = await open(page, trial)
    await test.step('三入口拒绝提前生成大纲', () => locked(page, trial, revision))
    await test.step('人工材料及合同绑定', () => bind(page, trial))
    await test.step('手编并修改整机单价', () => edit(page))
    await test.step('错行拒绝、七项报价导入与试算', () => csv(page, trial))
    await test.step('原文与暂不响应复核', () => inspect(page, trial))
    await test.step('调低预警阈值后按项目复读', () => rules(page, trial))
    verify()
  })
})
