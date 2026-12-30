// 组织规则只开放四组参数。沿用服务端版本提交，禁止本地计算业务结论。
// 保存后以新版本回执说明知识库及在编项目重算范围，重新读取规则和侧栏预警。
import { type ChangeEvent, createElement as h, useState } from 'react'

import { PAGES, type RuleInput, SYMBOLS, warningDays } from '../application/library.ts'
import type { ShelfProps } from './catalog.ts'
import { failure, icon, useAction, useRead } from './controls.ts'

function checks(
  title: string,
  options: Record<string, string>,
  values: string[],
  set: (next: string[]) => void,
) {
  function toggle(key: string) {
    set(values.includes(key) ? values.filter((item) => item !== key) : [...values, key])
  }
  return h(
    'fieldset',
    { className: 'rule-row' },
    h('legend', null, title),
    h(
      'div',
      { className: 'line' },
      Object.entries(options).map(([key, name]) =>
        h(
          'label',
          { key, className: 'line' },
          h('input', { type: 'checkbox', checked: values.includes(key), onChange: () => toggle(key) }),
          name,
        ),
      ),
    ),
  )
}

function parameter(title: string, hint: string, current: string, edit: (next: string) => void) {
  return h(
    'label',
    { className: 'between rule-row' },
    h('span', null, h('strong', null, title), h('small', null, hint)),
    h('input', {
      'aria-label': title,
      inputMode: 'decimal',
      value: current,
      maxLength: 12,
      onChange: (event: ChangeEvent<HTMLInputElement>) => edit(event.target.value),
    }),
  )
}

type Props = ShelfProps & {
  rules: RuleInput
  saved: (revision: number) => void
  reset: () => void
  clear: () => void
}
function useParameters({ shelf, rules, saved }: Props) {
  const action = useAction()
  const [days, change] = useState(String(rules.certWarnDays))
  const [percent, limit] = useState(rules.limitWarnPct)
  const [symbols, select] = useState(rules.starSymbols)
  const [pages, requirePages] = useState(rules.requiredContractPages)
  function submit() {
    void action.run(async () => {
      const response = await shelf.catalog.saveRules({
        revision: rules.revision,
        certWarnDays: warningDays(days),
        starSymbols: symbols,
        limitWarnPct: percent.trim(),
        requiredContractPages: pages,
      })
      saved(response.revision)
    })
  }
  return { days, change, symbols, select, percent, limit, pages, requirePages, action, submit }
}

function Form(props: Props) {
  const { rules, reset } = props
  const { days, change, symbols, select, percent, limit, pages, requirePages, action, submit } =
    useParameters(props)
  const options = Object.fromEntries(SYMBOLS.map((symbol) => [symbol, symbol]))
  return h(
    'section',
    { className: 'card sheet rules', 'aria-label': '规则参数' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, '校验规则'),
      h('small', null, '当前版本 ' + rules.revision),
    ),
    h('p', null, '以下设置对本组织生效。硬性废标判定固定，不能在此编辑。'),
    h(
      'fieldset',
      { disabled: action.busy, onChange: props.clear },
      parameter('证书临期预警天数', '1–730 天，含到期当天。', days, change),
      checks('星号识别符号集', options, symbols, select),
      parameter('限价临近提醒（%）', '50–100，最多两位小数。', percent, limit),
      checks('合同必备关键页', PAGES, pages, requirePages),
    ),
    action.error && failure(action.error),
    h(
      'p',
      null,
      '保存后重算企业知识库和本组织符合条件的在编项目。项目须已确认招标解读、标包和依据有效且未定稿。',
    ),
    h(
      'div',
      { className: 'between' },
      h('button', { disabled: action.busy, onClick: reset }, icon('refresh'), '重新读取规则'),
      h(
        'button',
        { disabled: action.busy, className: 'primary', onClick: submit },
        action.busy ? '正在保存并重算…' : '保存并对进行中项目一键重算',
      ),
    ),
  )
}

/** 输入资料目录和预警刷新回调，返回参数页。读取失败重试，版本冲突时可重载最新规则。 */
export function Rules({ shelf }: ShelfProps) {
  const read = useRead('rules', shelf.catalog.rules)
  const [version, record] = useState<number>()
  const clear = () => record(undefined)
  function reset() {
    clear()
    read.refresh()
  }
  function saved(revision: number) {
    record(revision)
    shelf.assets.refresh()
    read.refresh()
  }
  return h(
    'div',
    null,
    version !== undefined &&
      h(
        'p',
        { className: 'notice', role: 'status' },
        '规则配置已保存，已重算企业知识库预警（版本 ' + version + '），已按新规则重算符合条件的在编项目。',
        h('a', { href: '/projects' }, '查看项目结果'),
      ),
    read.render('正在加载校验规则…', (rules) => h(Form, { rules, shelf, saved, reset, clear })),
  )
}
