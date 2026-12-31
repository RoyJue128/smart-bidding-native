// 合成逐段摘要和页序，验证前端不能把破损或过期证明展示成已通过。
// 不生成投标正文，不代替服务端制品复验。
import { deepEqual, equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import {
  checkBinding,
  fontMeasured,
  identical,
  renderOptions,
  sameConfig,
  selectSheet,
  topMargin,
} from '../../apps/web/src/domain/layout.ts'

const BEFORE = '1'.repeat(64)
const OTHER = '2'.repeat(64)
const SOURCE = { id: 1, revision: 6, package: '2' }
const PROOF = {
  added: 0,
  deleted: 0,
  entriesUnchanged: true,
  attachments: true,
  verified: true,
  segments: [
    { before: BEFORE, after: BEFORE },
    { before: OTHER, after: OTHER },
  ],
}
test('零增删且逐段一致才展示通过，漏字、增字、换序、缺附件、空证据均拒绝', () => {
  equal(identical(PROOF), true)
  for (const change of [
    { added: 1 },
    { deleted: 1 },
    { entriesUnchanged: false },
    { attachments: false },
    { verified: false },
    { segments: [] },
    {
      segments: [
        { before: BEFORE, after: OTHER },
        { before: OTHER, after: BEFORE },
      ],
    },
    { segments: [{ before: BEFORE, after: '' }] },
  ])
    equal(identical({ ...PROOF, ...change }), false)
})
test('标包、项目和版本都须一致，禁止将历史排版当成当前结果', () => {
  checkBinding(SOURCE, SOURCE)
  for (const change of [{ revision: 5 }, { revision: 7 }, { id: 2 }, { package: '1' }])
    throws(() => checkBinding(SOURCE, { ...SOURCE, ...change }))
})
test('附件分散在正文之间，分区翻页使用原始页序，越界与空分区不能退到其他分区', () => {
  const pages = [2, 4, 7]
  deepEqual(selectSheet(pages, 0), { page: 2, previous: false, next: true })
  deepEqual(selectSheet(pages, 1), { page: 4, previous: true, next: true })
  deepEqual(selectSheet(pages, 2), { page: 7, previous: true, next: false })
  for (const out of [3, -1, 0.5, Number.NaN]) throws(() => selectSheet(pages, out))
  throws(() => selectSheet([], 0))
  for (const list of [[0], [1, 1], [3, 2]]) throws(() => selectSheet(list, 0))
})

const CONFIG = { marginTop: '2.54', fontLabel: '宋体', lineHeight: '1.5', showSealBox: true } as const
test('顶距以厘米定点传输，边界 1.00 和 5.00 均可用，拒绝越界和隐式舍入', () => {
  for (const valid of ['1.00', '2.54', '4.99', '5.00']) equal(topMargin(valid), valid)
  equal(topMargin('2.2'), '2.20')
  equal(topMargin('5'), '5.00')
  for (const invalid of ['0.99', '5.01', '-1', '00.01', '2.500', '2e0', 'NaN', 'Infinity', '', ' 2.54'])
    throws(() => topMargin(invalid))
})
test('采纳仅可用同版建议，不能改变字体或带入正文，任一参数改变使原版证明失效', () => {
  const current = { ...CONFIG, marginTop: '2.20', showSealBox: false }
  const input = { ...CONFIG, human: '不可带入' }
  deepEqual(renderOptions(current, input, 'suggestion', CONFIG), CONFIG)
  throws(() => renderOptions(current, { ...CONFIG, lineHeight: '1.25' }, 'suggestion', CONFIG))
  throws(() =>
    renderOptions(current, { ...CONFIG, fontLabel: '黑体' }, 'suggestion', {
      ...CONFIG,
      fontLabel: '黑体',
    }),
  )
  throws(() => renderOptions(current, CONFIG, 'suggestion', null))
  for (const config of [
    current,
    { ...CONFIG, lineHeight: '1.75' },
    { ...CONFIG, fontLabel: '仿宋' },
    { ...CONFIG, showSealBox: false },
  ] as const) {
    equal(sameConfig(config, CONFIG), false)
    deepEqual(renderOptions(CONFIG, config, 'manual', null), config)
  }
})

test('按证据取实际用字，不从字体名推断字形，硬性要求不满足或缺实测结果时拒绝', () => {
  const font = {
    selected: '宋体',
    actual: 'NotoSerifCJKjp-Regular-VKana',
    substituted: true,
    required: [],
    message: '请核对字体',
  }
  equal(fontMeasured(CONFIG, font), true)
  equal(fontMeasured(CONFIG, { ...font, actual: 'Noto Serif CJK SC' }), true)
  equal(fontMeasured(CONFIG, { ...font, required: ['宋体'] }), false)
  equal(fontMeasured(CONFIG, { ...font, actual: '宋体', substituted: false, required: ['宋体'] }), true)
  for (const invalid of [
    null,
    { ...font, selected: '黑体' },
    { ...font, actual: '  ' },
    { ...font, message: '' },
  ])
    equal(fontMeasured(CONFIG, invalid), false)
})
