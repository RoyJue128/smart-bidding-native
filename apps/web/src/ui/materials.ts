// 匹配材料和补件均只引用当前可用资料。合同额外绑定人工填写的签约日期、电压和范围。
// 默认不勾选新材料，整批替换需再次确认，不在此判断业绩能否计分。
import { createElement as h, useState } from 'react'

import type { Asset, Catalog } from '../application/library.ts'
import { fits, type Material, type Purpose, PURPOSES } from '../application/matching.ts'
import { choice, Modal, searchBox } from './catalog.ts'
import { empty, failure, useAction, useRead } from './controls.ts'
import type { Panel } from './matchFlow.ts'
import { PreviewDialog } from './ocr.ts'
import { field } from './priceFields.ts'

function purposes(doc: Asset) {
  return (Object.keys(PURPOSES) as Purpose[]).filter((key) => fits(doc, key))
}
function select(doc: Asset, purpose: Purpose): Material {
  const { id, revision } = doc
  return purpose === 'contract'
    ? { id, revision, purpose, signedDate: '', voltageKv: '', scope: '' }
    : { id, revision, purpose }
}
type SetOne = (value: Material) => void
function contract(row: Extract<Material, { purpose: 'contract' }>, set: SetOne) {
  return h(
    'div',
    { className: 'price-fields' },
    h(
      'label',
      null,
      '签约日期',
      field({
        label: '签约日期',
        type: 'date',
        value: row.signedDate,
        set: (signedDate) => set({ ...row, signedDate }),
      }),
    ),
    h(
      'label',
      null,
      '电压等级（kV）',
      field({
        label: '电压等级（kV）',
        value: row.voltageKv,
        type: 'decimal',
        set: (voltageKv) => set({ ...row, voltageKv }),
      }),
    ),
    h(
      'label',
      null,
      '业务范围',
      field({ label: '业务范围', value: row.scope, set: (scope) => set({ ...row, scope }) }),
    ),
  )
}
type Selection = {
  catalog: Catalog
  rows: Material[]
  change: (next: Material[]) => void
  single?: boolean
}
function materialSummary(doc: Asset) {
  return h(
    'small',
    null,
    doc.category + ' · 版本 ' + doc.revision,
    doc.code ? ' · ' + doc.code : '',
    doc.missing.length ? ' · 缺少关键页' : '',
  )
}
function Entry({ doc, options, props }: { doc: Asset; options: Purpose[]; props: Selection }) {
  const [open, show] = useState(false)
  const value = props.rows.find((row) => row.id === doc.id && row.revision === doc.revision)
  const rest = props.single ? [] : props.rows.filter((row) => row.id !== doc.id)
  const set = (item: Material) =>
    props.change(value ? props.rows.map((row) => (row === value ? item : row)) : [...rest, item])
  const available = Object.fromEntries(options.map((key) => [key, PURPOSES[key]])) as Record<
    Purpose,
    string
  >
  function toggle() {
    const first = options[0]
    if (first && !value) set(select(doc, first))
    else props.change(rest)
  }
  return h(
    'article',
    { 'aria-label': doc.title },
    h(
      'div',
      { className: 'between' },
      h(
        'label',
        { className: 'line' },
        h('input', {
          type: props.single ? 'radio' : 'checkbox',
          'aria-label': doc.title,
          checked: !!value,
          onChange: toggle,
        }),
        doc.title,
      ),
      h('button', { onClick: () => show(true) }, '查看材料原件'),
    ),
    materialSummary(doc),
    value &&
      h(
        'label',
        null,
        '材料用途',
        choice('材料用途', available, value.purpose, (next) => set(select(doc, next))),
      ),
    value?.purpose === 'contract' && contract(value, set),
    open &&
      h(PreviewDialog, { catalog: props.catalog, kind: 'library', doc, page: 1, close: () => show(false) }),
  )
}

/** 输入授权目录、已绑定的材料和选择回调，返回单选或多选面板。读取失败可原地重试。 */
export function Materials(props: Selection) {
  const [query, search] = useState('')
  const read = useRead('materials', props.catalog.assets)
  return read.render('正在加载已复核材料…', ({ items }) => {
    const visible = items.filter((doc) => (doc.title + ' ' + (doc.code ?? '')).includes(query.trim()))
    const choices = visible.flatMap((doc) => {
      const options = purposes(doc)
      return options.length ? [h(Entry, { doc, options, props, key: doc.id + ':' + doc.revision })] : []
    })
    const expired = props.rows.filter(
      (row) =>
        !items.some((doc) => doc.id === row.id && doc.revision === row.revision && fits(doc, row.purpose)),
    )
    return h(
      'section',
      { 'aria-label': '可用材料' },
      h(
        'p',
        null,
        '仅可选已复核版本。缺少证明时请先到',
        h('a', { href: '/kb', target: '_blank', rel: 'noopener noreferrer' }, '企业知识库补素材'),
        '。',
      ),
      h(
        'div',
        { className: 'line' },
        searchBox('查找材料', query, search),
        h('button', { onClick: read.refresh }, '刷新材料'),
      ),
      !!expired.length &&
        h(
          'button',
          { onClick: () => props.change(props.rows.filter((item) => !expired.includes(item))) },
          '移除已失效绑定（' + expired.length + '）',
        ),
      h(
        'div',
        { className: 'evidence-list' },
        choices.length ? choices : empty('没有匹配的已复核材料', '请更换关键词，或先上传和复核资料。'),
      ),
    )
  })
}

/** 输入当前项目与关闭动作，返回材料全量替换确认框。错版和写入失败保留选择供复核。 */
export function MaterialDialog({ view, close }: Panel) {
  const [rows, change] = useState(view.set.materials)
  const [review, show] = useState(false)
  const action = useAction()
  function submit() {
    if (!review) return show(true)
    void action.run(async () => {
      await view.api.recalculate(view.set, rows)
      view.done('已提交材料绑定和重算，请核对最新结果。')
    })
  }
  return h(
    Modal,
    { name: '选择匹配材料', close, busy: action.busy, wide: true },
    h(
      'div',
      { className: 'price-editor' },
      h(
        'fieldset',
        { disabled: action.busy || review },
        h(Materials, { catalog: view.api.catalog, rows, change }),
      ),
      review &&
        h(
          'p',
          { className: 'risk-1' },
          '将用已选 ' + rows.length + ' 份材料替换全部绑定，未选中的材料将移出本次匹配。请再次确认。',
        ),
      action.error && failure(action.error, view.refresh),
      h(
        'footer',
        null,
        h(
          'button',
          { disabled: action.busy, onClick: review ? () => show(false) : close },
          review ? '返回修改' : '取消',
        ),
        h(
          'button',
          { disabled: action.busy, className: 'primary', onClick: submit },
          review ? '确认并重新匹配' : '核对已选材料',
        ),
      ),
    ),
  )
}
