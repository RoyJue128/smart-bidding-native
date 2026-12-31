// 报价输入与表格选择。仅保留当前弹窗的可编辑字段，提交前由服务端预检。
// 表格不在浏览器解析，金额不经数值控件、浮点数或自动格式化。
import { type ChangeEvent, createElement as h } from 'react'

import { type PriceRow, ROLES } from '../application/imports.ts'
import { choice, table } from './catalog.ts'
import { icon } from './controls.ts'

type Lines = { rows: PriceRow[]; change: (rows: PriceRow[]) => void }
type FormField = {
  label: string
  value: string
  set: (value: string) => void
  type?: 'decimal' | 'date' | 'text'
}

/** 输入名称、原字符串、回调和输入模式，返回受控文本或日期框，无业务异常。 */
export function field({ label, value, set, type = 'text' }: FormField) {
  return h('input', {
    'aria-label': label,
    autoComplete: 'off',
    type: type === 'date' ? 'date' : 'text',
    inputMode: type === 'decimal' ? 'decimal' : undefined,
    value,
    onChange: (event: ChangeEvent<HTMLInputElement>) => set(event.target.value),
  })
}

function line(row: PriceRow, index: number, { rows, change }: Lines) {
  const name = '第 ' + (index + 1) + ' 行'
  function update(patch: Partial<PriceRow>) {
    change(rows.map((record, at) => (at === index ? { ...record, ...patch } : record)))
  }
  return h(
    'tr',
    { key: index },
    h('th', { scope: 'row' }, index + 1),
    h(
      'td',
      null,
      field({ label: name + '分项名称', value: row.itemName, set: (itemName) => update({ itemName }) }),
    ),
    h(
      'td',
      null,
      field({ label: name + '数量', value: row.qty, type: 'decimal', set: (qty) => update({ qty }) }),
    ),
    h(
      'td',
      null,
      field({
        label: name + '单价（万元）',
        value: row.unitPriceWan,
        type: 'decimal',
        set: (unitPriceWan) => update({ unitPriceWan }),
      }),
    ),
    h(
      'td',
      null,
      choice(name + '类型', ROLES, row.role, (role) => update({ role })),
    ),
    h(
      'td',
      null,
      h(
        'button',
        { 'aria-label': '移除' + name, onClick: () => change(rows.filter((_, at) => at !== index)) },
        '移除',
      ),
    ),
  )
}

/** 输入临时报价行和更新动作，返回可增删的分项表。增删只影响草稿，不请求保存。 */
export function PriceFields(props: Lines) {
  const { rows, change } = props
  function add() {
    change([...rows, { itemName: '', role: 'item', qty: '1', unitPriceWan: '' }])
  }
  return h(
    'section',
    { className: 'price-lines', 'aria-label': '分项报价' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, '分项报价'),
      h('button', { onClick: add }, icon('add'), '新增分项'),
    ),
    h(
      'p',
      null,
      '数量最多 2 位小数，单价按万元填写，最多 4 位小数。配件用于计算零整比，不重复计入总报价。',
    ),
    rows.length
      ? table(
          ['行', '分项名称', '数量', '单价（万元）', '类型', '操作'],
          rows.map((row, index) => line(row, index, props)),
        )
      : h('p', null, '暂无报价，请新增分项或导入报价表。'),
  )
}

/** 输入文件选择回调，返回受控上传入口和列名说明。错误由预检流程展示。 */
export function SheetPicker({ pick }: { pick: (value: File | undefined) => void }) {
  return h(
    'section',
    { className: 'fields' },
    h(
      'label',
      null,
      '报价与参数文件',
      h('input', {
        type: 'file',
        'aria-label': '报价与参数文件',
        accept: '.csv,.xlsx,.xls',
        onChange: (event: ChangeEvent<HTMLInputElement>) => pick(event.target.files?.[0]),
      }),
    ),
    h('small', null, '支持 CSV、XLSX、XLS，单个文件不超过 20 MB。只读取数据值，请勿使用公式。'),
    h(
      'p',
      null,
      '报价表头按顺序填写 itemName,qty,unitPriceWan,role。数量最多 2 位小数，万元单价最多 4 位小数。',
    ),
    h('p', null, '普通分项填 item，整机填 whole，配件填 part。配件不重复计入总报价。'),
    h('p', null, '技术参数表头按顺序填写 key,value。'),
  )
}
