// 按已保存报价单独请求假设试算。输入或版本变化后丢弃上次结果。
// 不将基准价、偏差率或得分回写，也不按输入在本地预估。
import { createElement as h, useState } from 'react'

import type { Trial } from '../application/imports.ts'
import { choice } from './catalog.ts'
import { failure, useAction } from './controls.ts'
import type { MatchView } from './matchFlow.ts'
import { field } from './priceFields.ts'
import { PriceSummary } from './pricing.ts'

const MODES = { benchmark: '假设评标基准价（万元）', bids: '有效报价序列（万元）' }

/** 输入当前版本和试算端口，返回独立试算面板。无报价、基准价无效或版本冲突时禁止展示结果。 */
export function PriceTrials({ view }: { view: MatchView }) {
  const [mode, select] = useState<keyof typeof MODES>('benchmark')
  const [text, edit] = useState('')
  const [result, report] = useState<Trial>()
  const action = useAction()
  function set(value: string) {
    edit(value)
    report(undefined)
    action.dismiss()
  }
  function run() {
    report(undefined)
    void action.run(async () => report(await view.api.imports.trial(view.set, mode, text)))
  }
  return h(
    'section',
    { className: 'card sheet', 'aria-label': '报价与基准价试算' },
    h('h2', null, '已保存的分项报价'),
    h(PriceSummary, { offer: view.set.offer, totals: view.set.totals }),
    h(
      'fieldset',
      { disabled: action.busy },
      h('h3', null, '假设试算 · 不写回报价'),
      h(
        'div',
        { className: 'line' },
        choice('试算方式', MODES, mode, (next) => {
          select(next)
          set('')
        }),
        field({ label: MODES[mode], value: text, set, type: mode === 'benchmark' ? 'decimal' : 'text' }),
        h('button', { onClick: run, disabled: !text.trim() || !view.set.offer.rows.length }, '试算'),
      ),
      mode === 'bids' && h('small', null, '用逗号分隔多笔有效报价。'),
    ),
    action.error && failure(action.error, view.refresh),
    result &&
      h(
        'p',
        { role: 'status' },
        '假设基准价 ' +
          result.benchmarkWan +
          ' 万元 · 偏差率 ' +
          result.deviationPct +
          '% · 试算得分 ' +
          result.score +
          ' 分',
      ),
  )
}
