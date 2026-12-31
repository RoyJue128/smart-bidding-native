// 版式编辑与本地规则建议。采纳只用本版完整建议，忽略不回写参数。
// 顶距保留输入文本，实际格式、字体、页数和零字差异均须重新渲染核对。
import { type ChangeEvent, createElement as h } from 'react'

import { type Config, FONTS, type Rendered, SPACING } from '../application/layout.ts'
import { icon } from './controls.ts'
import type { Tools } from './layoutFlow.ts'

export type Panel = { data: Rendered; tools: Tools; config: Config }
function choice<T extends string>(
  name: string,
  list: readonly T[],
  selected: T,
  change: (item: T) => void,
) {
  const onChange = (event: ChangeEvent<HTMLSelectElement>) => {
    const item = list.find((entry) => entry === event.target.value)
    if (item) change(item)
  }
  return h(
    'label',
    null,
    name,
    h(
      'select',
      { 'aria-label': name, value: selected, onChange },
      list.map((value) => h('option', { value, key: value }, value)),
    ),
  )
}

function parameters(config: Config, change: (value: Config) => void) {
  return h(
    'div',
    { className: 'print-fields' },
    h(
      'label',
      null,
      '上边距（厘米）',
      h('input', {
        type: 'text',
        inputMode: 'decimal',
        value: config.marginTop,
        'aria-describedby': 'margin-hint',
        onChange: (event: ChangeEvent<HTMLInputElement>) =>
          change({ ...config, marginTop: event.target.value }),
      }),
    ),
    h('small', { id: 'margin-hint' }, '1.00–5.00 厘米，最多两位小数'),
    choice('正文字体', FONTS, config.fontLabel, (fontLabel) => change({ ...config, fontLabel })),
    choice('正文行距', SPACING, config.lineHeight, (lineHeight) => change({ ...config, lineHeight })),
    h(
      'label',
      { className: 'line' },
      h('input', {
        type: 'checkbox',
        checked: config.showSealBox,
        onChange: (event: ChangeEvent<HTMLInputElement>) =>
          change({ ...config, showSealBox: event.target.checked }),
      }),
      '显示封面电子签章预留位',
    ),
  )
}
function suggestion({ data, tools }: Panel) {
  const rule = data.suggestion
  if (!rule || tools.ignored === data.revision) return null
  const { config } = rule
  const apply = () => tools.render(data, config, 'suggestion')
  return h(
    'section',
    { className: 'card print-rule', 'aria-label': '样式建议' },
    h(
      'div',
      { className: 'between' },
      h('strong', { className: 'line' }, icon('settings'), '样式建议'),
      h('small', null, '本机版式规则'),
    ),
    h('p', null, rule.reason),
    h(
      'p',
      null,
      '顶距 ' +
        config.marginTop +
        ' 厘米 · ' +
        config.lineHeight +
        ' 倍行距 · ' +
        (config.showSealBox ? '保留' : '关闭') +
        '签章位',
    ),
    h(
      'small',
      null,
      tools.edit
        ? '请先撤销本地修改或生成预览，再采纳建议。'
        : '采纳后将重新排版并复验，正文和字体选择保持不变。',
    ),
    h(
      'div',
      { className: 'line' },
      h('button', { disabled: tools.busy || !!tools.edit, onClick: apply }, '一键采纳'),
      h('button', { className: 'plain', disabled: tools.busy, onClick: () => tools.ignore(data) }, '忽略'),
    ),
  )
}
/** 输入当前版本和参数副本，返回受控设置与建议卡。错版需先确认放弃旧参数。 */
export function LayoutForm(panel: Panel) {
  const { data, tools, config } = panel
  const { busy, edit, setEdit } = tools
  const conflict = edit && (edit.package !== data.package || edit.revision !== data.revision)
  function set(value: Config) {
    setEdit({ revision: data.revision, package: data.package, config: value })
  }
  return h(
    'div',
    { className: 'print-stack' },
    h(
      'section',
      { 'aria-label': '排版参数', className: 'card print-config' },
      h('div', { className: 'between' }, h('h2', null, '排版参数'), h('small', null, 'A4 · 12 pt')),
      h('p', null, '下、左、右边距固定为 2.54 厘米。'),
      h(
        'fieldset',
        { disabled: busy || !!conflict },
        parameters(config, set),
        h(
          'button',
          { className: 'primary', onClick: () => tools.render(data, config, 'manual') },
          icon('document'),
          '生成排版预览',
        ),
      ),
      conflict &&
        h(
          'p',
          { role: 'alert', className: 'risk-1' },
          '项目已更新。下方操作将放弃旧版参数，请按当前版本重新设置。',
        ),
      edit &&
        h(
          'button',
          {
            className: 'plain',
            disabled: busy,
            onClick: () => {
              setEdit(undefined)
            },
          },
          conflict ? '放弃旧版参数' : '撤销参数修改',
        ),
    ),
    suggestion(panel),
  )
}
