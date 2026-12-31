// 合成排版检查与逐项差异，验证可确认条件和证据位置。
// 不将示例字体当作生产字形结论，不调用真实渲染服务。
import { deepEqual, equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { LAYOUT } from '../../apps/web/src/adapters/layoutSchemas.ts'
import {
  CHECKS,
  eligible,
  groupPages,
  type Rendered,
  unlocked,
  where,
} from '../../apps/web/src/domain/layout.ts'

const DIGEST = 'b'.repeat(64)
const PROOF = {
  proofId: 'a'.repeat(64),
  added: 0,
  deleted: 0,
  passed: true,
  failures: [],
  comparisons: [
    {
      section: 's1',
      kind: 'paragraph' as const,
      row: 1,
      column: 0,
      before: DIGEST,
      after: DIGEST,
      added: 0,
      deleted: 0,
    },
  ],
}
const FONT = {
  selected: '宋体',
  actual: '实测替代字体',
  substituted: true,
  required: [],
  message: '实际使用替代字体。',
}
const COVER = {
  number: 1,
  area: 'cover' as const,
  section: '',
  asset: null,
  revision: null,
  sourcePage: null,
}
const PAGES = [
  COVER,
  { ...COVER, number: 2, section: 's1', area: 'body' as const },
  { number: 3, area: 'attachment' as const, section: 's1', asset: 2, revision: 7, sourcePage: 9 },
]
const READY: Rendered = {
  id: 1,
  revision: 3,
  package: '2',
  states: ['confirmed', 'confirmed', 'confirmed', 'confirmed', 'in_progress', 'locked'],
  status: 'ready',
  job: null,
  config: { marginTop: '2.54', fontLabel: '宋体', lineHeight: '1.5', showSealBox: true },
  font: FONT,
  suggestion: null,
  pages: PAGES,
  proof: PROOF,
  checks: Object.keys(CHECKS).map((key) => ({ key, passed: true })),
}
test('只认当版完整实测，正文零差异但仅字体失败仍阻断，空实测、缺字形、缺证明不能确认', () => {
  equal(eligible(LAYOUT.parse(READY)), true)
  const blocked = {
    ...READY,
    status: 'blocked',
    font: { ...FONT, required: ['宋体'] },
    proof: { ...PROOF, passed: false, failures: ['font'] },
    checks: READY.checks.map((row) => ({ ...row, passed: row.key !== 'font' })),
  }
  const view = LAYOUT.parse(blocked)
  equal(view.proof?.added, 0)
  equal(view.proof?.deleted, 0)
  equal(eligible(view), false)
  equal(eligible(LAYOUT.parse({ ...blocked, font: { ...FONT, actual: '', substituted: null } })), false)
  for (const copy of [
    { font: { ...FONT, actual: '' } },
    { font: { ...FONT, substituted: null } },
    { font: { ...FONT, required: ['仿宋'] } },
    { proof: null },
    { checks: READY.checks.filter((c) => c.key !== 'glyphs') },
    { proof: { ...PROOF, passed: false } },
    { proof: { ...PROOF, failures: ['font'] } },
  ])
    equal(eligible({ ...READY, ...copy }), false)
})
test('逐项核对标题、段落及表格位置，缺一侧和非零差异即使顶层为零也不放行', () => {
  const row = PROOF.comparisons[0]
  if (!row) throw Error('缺少测试段落')
  for (const [kind, r, c, label] of [
    ['heading', 0, 0, '标题'],
    ['paragraph', 2, 0, '第 2 段'],
    ['cell', 2, 1, '第 2 行第 1 列'],
  ] as const) {
    const changed: Parameters<typeof where>[0] = { ...row, kind, row: r, column: c, after: '', deleted: 1 }
    const current = LAYOUT.parse({ ...READY, proof: { ...PROOF, comparisons: [changed] } })
    equal(where(changed), 's1 · ' + label)
    equal(eligible(current), false)
    throws(() => LAYOUT.parse({ ...READY, proof: { ...PROOF, comparisons: [{ ...changed, column: -1 }] } }))
  }
})
test('未开通与上游待复核都不可操作，旧证明、附件原件地址或页码错绑不能作为当前制品', () => {
  equal(unlocked(READY.states), true)
  equal(
    unlocked(['confirmed', 'confirmed', 'confirmed', 'needs_review', 'needs_review', 'needs_review']),
    false,
  )
  equal(unlocked(['confirmed', 'confirmed', 'confirmed', 'confirmed', 'locked', 'locked']), false)
  deepEqual(groupPages(PAGES), { cover: [1], body: [2], attachments: [3] })
  for (const change of [
    { status: 'stale' },
    { status: 'processing', job: 12 },
    { pages: [COVER, COVER] },
    { pages: [{ ...COVER, url: '禁止' }] },
    { pages: [{ ...COVER, area: 'attachment' }] },
    { job: 12 },
  ])
    throws(() => LAYOUT.parse({ ...READY, ...change }))
})

test('阻断例保留 PDF 内嵌字体自述名，文字零增删与替代提示并存，缺字形仍不放行', () => {
  const actual = 'NotoSerifCJKjp-Regular-VKana'
  const font = { ...FONT, actual, required: ['宋体'] }
  const blocked = LAYOUT.parse({
    ...READY,
    status: 'blocked',
    font,
    proof: { ...PROOF, passed: false, failures: ['font', 'glyphs'] },
    checks: READY.checks.map((item) => ({ ...item, passed: !['font', 'glyphs'].includes(item.key) })),
  })
  deepEqual(blocked.font, font)
  equal(blocked.proof?.added, 0)
  equal(blocked.proof?.deleted, 0)
  equal(eligible(blocked), false)
})

test('漏附件定位必须随固定失败码返回，章节代号与资料、版本、源页逐段严格校验', () => {
  const location = 'attachments:r-d1-4:5:2:1'
  const blocked = (failures: string[]) => ({
    ...READY,
    status: 'blocked',
    proof: { ...PROOF, passed: false, failures },
    checks: READY.checks.map((row) => ({ ...row, passed: row.key !== 'attachments' })),
  })
  const failures = ['attachments', location]
  const value = LAYOUT.parse(blocked(failures))
  deepEqual(LAYOUT.parse(blocked(['attachments'])).proof?.failures, ['attachments'])
  const largest = 'attachments:' + 'a'.repeat(64) + ':9007199254740991:9007199254740991:2000'
  equal(eligible(LAYOUT.parse(blocked(['attachments', largest]))), false)
  throws(() => LAYOUT.parse({ ...READY, checks: [{ key: location, passed: false }] }))

  deepEqual(value.proof?.failures, failures)
  equal(eligible(value), false)
  for (const codes of [
    [location],
    ['attachments', location, location],
    ['attachments', location, 'font'],
    [location, 'attachments'],
    ['attachment'],
    ['unknown'],
    ['font:foo'],
    ['attachments', 'attachments:../x:5:2:1'],
  ])
    throws(() => LAYOUT.parse(blocked(codes)))
  for (const invalid of [
    'A:5:2:1',
    'r-d1_4:5:2:1',
    'a'.repeat(65) + ':5:2:1',
    'a:5:2:2001',
    'a:5:9007199254740992:1',
    'a:5:2:1:1',
    'a:5:2',
    ':5:2:1',
    'a:0:2:1',
    'a:5:-1:1',
    'a:5:2:0',
    'a:5:2:01',
    'a:5:2:1.0',
    'a:5:2:1 ',
    'a:5:2:1\n',
    'a:9007199254740992:2:1',
    'a:5:2:1?x',
    'a:b:5:2:1',
  ])
    throws(() => LAYOUT.parse(blocked(['attachments', 'attachments:' + invalid])))
})
