// 逐项豁免保留原风险和不可删除的决定，必须先核对原文和理由再确认。
// 决定生效以重新读取的本次扫描为准，不在内存拼装放行记录。
import { type ChangeEvent, createElement as h, useState } from 'react'

import { type Issue, MIN_REASON, waiverLength } from '../application/review.ts'
import { Modal } from './catalog.ts'
import type { ReviewView } from './reviewFlow.ts'

function reasonBox(text: string, change: (event: ChangeEvent<HTMLTextAreaElement>) => void) {
  return h(
    'label',
    { className: 'waiver-entry' },
    '豁免理由',
    h('textarea', {
      'aria-label': '豁免理由',
      value: text,
      onChange: change,
      rows: 4,
      placeholder: '请写明核对依据和接受风险的原因',
    }),
  )
}
type Props = { issue: Issue; view: ReviewView; close: () => void }
/** 输入本版未处理问题，返回理由与独立确认。未满足字数或勾选时不提交。 */
export function Waiver({ issue, view, close }: Props) {
  const [text, edit] = useState('')
  const [approved, approve] = useState(false)
  const length = waiverLength(text)
  const complete = length >= MIN_REASON
  function change(event: ChangeEvent<HTMLTextAreaElement>) {
    edit(event.target.value)
    approve(false)
  }
  function submit() {
    close()
    view.submit(
      () => view.api.waive(view.report, issue.id, text, approved),
      '已提交人工决定，正在核对最新终审。',
    )
  }
  return h(
    Modal,
    { name: '豁免确认', close },
    h('strong', null, issue.title),
    h(
      'p',
      null,
      '仅放行当前扫描中的这一项。理由、操作人和时间将永久留痕，并写入定稿首页《未闭环风险自查提示页》。',
    ),
    reasonBox(text, change),
    h('small', { 'aria-live': 'polite' }, '已填写 ' + length + ' 字，至少 ' + MIN_REASON + ' 字，空白不计'),
    h(
      'label',
      { className: 'line' },
      h('input', {
        type: 'checkbox',
        checked: approved,
        disabled: !complete,
        onChange: () => approve(!approved),
      }),
      '我已核对原文与废标风险',
    ),
    h(
      'div',
      { className: 'between review-buttons' },
      h('button', { onClick: close }, '返回处理'),
      h(
        'button',
        { className: 'primary', disabled: !approved || !complete || view.busy, onClick: submit },
        '二次确认并永久留痕',
      ),
    ),
  )
}
/** 输入本版问题，返回后端已留痕的决定。没有决定时不显示放行。 */
export function decision(issue: Issue) {
  const row = issue.waiver
  if (!row) return null
  return h(
    'article',
    { key: row.id, className: 'waiver-log' },
    h('strong', null, '已豁免 · ' + issue.title),
    h('p', null, row.reason),
    h(
      'small',
      null,
      row.alias + ' · ' + new Date(row.at).toLocaleString('zh-CN') + ' · 决定 #' + row.id + ' · 不可删除',
    ),
  )
}
