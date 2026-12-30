// 阶段二报价与技术参数编辑。手填先核对全量变更，导入先向服务端预检。
// 确认只能提交当前预览，金额、舍入和风险一律以服务端计算为准。
import { type ChangeEvent, createElement as h, useState } from 'react'

import {
  type ImportKind,
  type Offer,
  PARAMS,
  type Review,
  ROLES,
  type Totals,
} from '../application/imports.ts'
import { choice, Modal, table } from './catalog.ts'
import { failure, useAction } from './controls.ts'
import type { Panel } from './matchFlow.ts'
import { field, PriceFields, SheetPicker } from './priceFields.ts'

export const EDITORS = { manual: '编辑报价与技术参数', sheet: '导入报价与参数' } as const
const FILES = { prices: '分项报价', parameters: '技术参数' }
type Props = Panel & { mode: keyof typeof EDITORS }
type Key = keyof typeof PARAMS
const KEYS = Object.keys(PARAMS) as Key[]

function params(offer: Offer, key: Key) {
  return offer.parameters.find((row) => row.key === key)?.value ?? ''
}
function manual(offer: Offer, change: (value: Offer) => void) {
  function set(key: Key, value: string) {
    const rest = offer.parameters.filter((row) => row.key !== key)
    change({ ...offer, parameters: value ? [...rest, { key, value }] : rest })
  }
  return h(
    'div',
    null,
    h(PriceFields, { rows: offer.rows, change: (rows) => change({ ...offer, rows }) }),
    h('h3', null, '技术参数与缺漏金额'),
    h(
      'div',
      { className: 'price-fields' },
      KEYS.map((key) =>
        h(
          'label',
          { key },
          PARAMS[key],
          field({
            label: PARAMS[key],
            value: params(offer, key),
            type: key === 'shell' ? 'text' : 'decimal',
            set: (text) => set(key, text),
          }),
        ),
      ),
      h(
        'label',
        null,
        '缺漏金额（万元）',
        field({
          label: '缺漏金额（万元）',
          value: offer.omittedWan,
          type: 'decimal',
          set: (omittedWan) => change({ ...offer, omittedWan }),
        }),
      ),
    ),
  )
}

/** 输入服务端报价与小计，返回只读明细。无报价则提示下一步，不推算缺失的价格。 */
export function PriceSummary({ offer, totals }: { offer: Offer; totals?: Totals | undefined }) {
  return h(
    'section',
    { 'aria-label': '报价明细' },
    offer.rows.length
      ? table(
          ['分项名称', '类型', '数量', '单价（万元）', '小计（万元）'],
          offer.rows.map((row, index) =>
            h(
              'tr',
              { key: index },
              h('td', null, row.itemName),
              h('td', null, ROLES[row.role]),
              h('td', null, row.qty),
              h('td', null, row.unitPriceWan),
              h('td', null, totals?.subtotalsWan[index] ?? '待核算'),
            ),
          ),
        )
      : h('p', null, '暂无分项，请填写或导入报价。'),
    h('p', null, '缺漏金额 ' + offer.omittedWan + ' 万元'),
    h('p', null, KEYS.map((key) => PARAMS[key] + ' ' + (params(offer, key) || '未填')).join(' · ')),
    totals &&
      h(
        'strong',
        null,
        '总报价 ' +
          totals.totalWan +
          ' 万元 · 配件合计 ' +
          totals.partsWan +
          ' 万元 · 零整比 ' +
          (totals.ratio ?? '待核对'),
      ),
  )
}

function useEditor({ view, mode }: Props) {
  const { set, api } = view
  const [offer, edit] = useState(set.offer)
  const [file, pick] = useState<File>()
  const [kind, select] = useState<ImportKind>('prices')
  const [review, show] = useState<Review>()
  const [rounding, accept] = useState(false)
  const action = useAction()
  function inspect() {
    void action.run(async () => {
      if (mode === 'manual') show(api.imports.manual(set, offer))
      else if (file) show(await api.imports.preview(set, file, kind))
    })
  }
  function back() {
    accept(false)
    action.dismiss()
    show(undefined)
    if (mode === 'sheet') pick(undefined)
  }
  function save() {
    if (!review) return
    void action.run(async () => {
      const result = await api.imports.save(set, review, rounding)
      view.done('报价与技术参数已保存。当前总报价 ' + result.totals.totalWan + ' 万元，请核对最新匹配。')
    })
  }
  const disabled = review ? !!review.totals?.roundingRequired && !rounding : mode === 'sheet' && !file
  return {
    offer,
    edit,
    pick,
    kind,
    select,
    review,
    rounding,
    accept,
    action,
    inspect,
    back,
    save,
    disabled,
  }
}

function preview(props: Props, form: ReturnType<typeof useEditor>, review: Review) {
  return h(
    'section',
    { 'aria-label': '变更预览', className: 'price-review' },
    h('h3', null, '变更预览 · 待确认'),
    h('small', null, '项目版本 ' + props.view.set.revision + ' · 规则版本 ' + props.view.set.ruleVersion),
    h('p', null, '确认后将整体替换当前版本的报价与参数，并重新核对受影响的结果。'),
    h(
      'details',
      null,
      h('summary', null, '对照保存前的内容'),
      h(PriceSummary, { offer: props.view.set.offer }),
    ),
    h(PriceSummary, { offer: review.offer, totals: review.totals }),
    !review.totals &&
      h('p', null, '手填分项将在确认时由服务端核算。需要舍入且未勾选时，本次写入将被拒绝。'),
    review.totals?.roundingRequired &&
      h('p', { className: 'risk-1' }, '! 部分小计需要舍入，请核对金额后再勾选。'),
    h(
      'label',
      { className: 'line' },
      h('input', {
        type: 'checkbox',
        checked: form.rounding,
        onChange: (event: ChangeEvent<HTMLInputElement>) => form.accept(event.target.checked),
      }),
      '接受分项小计四舍五入至两位小数',
    ),
  )
}

/** 输入当前匹配快照和编辑方式，返回预览与确认弹窗。任何错误不自动提交，也不修改旧记录。 */
export function PriceDialog(props: Props) {
  const { close, mode, view } = props
  const form = useEditor(props)
  const { action, review } = form
  const content =
    mode === 'manual'
      ? manual(form.offer, form.edit)
      : h(
          'div',
          null,
          h('label', null, '导入内容', choice('导入内容', FILES, form.kind, form.select)),
          h(SheetPicker, { pick: form.pick }),
        )
  return h(
    Modal,
    { name: EDITORS[mode], busy: action.busy, close, wide: true },
    h(
      'div',
      { className: 'price-editor' },
      h('fieldset', { disabled: action.busy }, review ? preview(props, form, review) : content),
      action.error && failure(action.error, view.refresh),
      h(
        'footer',
        null,
        h(
          'button',
          { disabled: action.busy, onClick: review ? form.back : close },
          review ? '返回修改' : '取消',
        ),
        h(
          'button',
          {
            className: 'primary',
            disabled: form.disabled || action.busy,
            onClick: review ? form.save : form.inspect,
          },
          action.busy ? '正在处理…' : review ? '确认保存' : '校验并预览',
        ),
      ),
    ),
  )
}
