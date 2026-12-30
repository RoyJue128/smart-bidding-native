// 只允许从当前红黄项发起人工裁决。补件引用已复核版本，历史引用已清洗块。
// 不把补件提交、历史引用或人工说明显示成已满足，红项保留终审提示。
import { type ChangeEvent, createElement as h, useState } from 'react'

import type { Bid, Catalog } from '../application/library.ts'
import {
  type Choice,
  type DecisionInput,
  type Evidence,
  type Finding,
  historyBlocks,
  type Material,
  OPTIONS,
  riskLabel,
} from '../application/matching.ts'
import { Modal, searchBox } from './catalog.ts'
import { empty, failure, useAction, useRead } from './controls.ts'
import type { Panel } from './matchFlow.ts'
import { Materials } from './materials.ts'
import { PreviewDialog } from './ocr.ts'

const GUIDES = {
  asset: '选择一份已复核资料，补件后须经规则重算变绿才算闭环。',
  history: '仅可引用已清洗的历史片段。引用不会改变原风险。',
  defer: '理由至少 8 个字，自动转阶段 6 复核。超限和缺漏项否决不能放行。',
  note: '说明仅供记录，不会改变原风险。',
}
type HistoryProps = { catalog: Catalog; chosen: Evidence | undefined; choose: (source: Evidence) => void }
function History({ catalog, chosen, choose }: HistoryProps) {
  const [query, search] = useState('')
  const [preview, show] = useState<{ doc: Bid; page: number }>()
  const read = useRead('history', catalog.history)
  return read.render('正在读取已清洗的历史片段…', ({ items }) => {
    const rows = historyBlocks(items).filter(({ doc, block }) =>
      (doc.title + block.text + block.chapter).includes(query.trim()),
    )
    return h(
      'div',
      null,
      searchBox('查找历史片段', query, search),
      h(
        'div',
        { className: 'evidence-list' },
        !rows.length && empty('没有可引用的历史片段', '请更换关键词，或先在历史投标书库完成清洗。'),
        rows.map(({ doc, block, index }) => {
          const { id, revision } = doc
          const page = block.page
          const selected = chosen?.id === id && chosen.revision === revision && chosen.page === page
          return h(
            'article',
            { key: id + '-' + index },
            h(
              'label',
              { className: 'line' },
              h('input', {
                type: 'radio',
                name: 'block',
                checked: selected,
                onChange: () => choose({ kind: 'history', id, revision, page }),
              }),
              doc.title + ' · ' + block.chapter + ' · 第 ' + page + ' 页',
            ),
            h('p', null, block.text),
            h('button', { onClick: () => show({ doc, page }) }, '查看历史原件'),
          )
        }),
      ),
      preview && h(PreviewDialog, { ...preview, catalog, kind: 'history', close: () => show(undefined) }),
    )
  })
}

function method(value: Choice | undefined, set: (next: Choice) => void) {
  return h(
    'div',
    { className: 'options', role: 'radiogroup', 'aria-label': '处理方式' },
    (Object.keys(OPTIONS) as Choice[]).map((key) =>
      h(
        'label',
        { key },
        h('input', { type: 'radio', name: 'method', checked: value === key, onChange: () => set(key) }),
        OPTIONS[key],
      ),
    ),
  )
}

function useChoice() {
  const [value, set] = useState<Choice>()
  const [reason, edit] = useState('')
  const [materials, change] = useState<Material[]>([])
  const [source, choose] = useState<Evidence>()
  function input(): DecisionInput | undefined {
    if (value === 'asset')
      return materials[0] ? { action: 'added_asset', material: materials[0] } : undefined
    if (value === 'history') return source ? { action: 'referenced_history', source } : undefined
    if (value === 'note' || value === 'defer')
      return { action: value === 'note' ? 'manual_note' : 'deferred', reason }
    return undefined
  }
  return { value, set, reason, edit, materials, change, source, choose, input }
}

function extra(catalog: Catalog, form: ReturnType<typeof useChoice>) {
  if (form.value === 'asset')
    return h(Materials, { catalog, rows: form.materials, change: form.change, single: true })
  if (form.value === 'history') return h(History, { catalog, chosen: form.source, choose: form.choose })
  if (!form.value) return null
  return h(
    'label',
    null,
    '处理理由或说明',
    h('textarea', {
      'aria-label': '处理理由或说明',
      rows: 4,
      autoComplete: 'off',
      value: form.reason,
      onChange: (event: ChangeEvent<HTMLTextAreaElement>) => form.edit(event.target.value),
    }),
  )
}

function useDecision(view: Panel['view'], item: Finding) {
  const form = useChoice()
  const action = useAction()
  const input = form.input()
  const [review, show] = useState(false)
  const previous = view.set.decisions.some((row) => row.finding === item.id)
  function submit() {
    if (!input) return
    if (previous && !review) return show(true)
    void action.run(async () => {
      const result = await view.api.decide(view.set, item, input)
      const note = result.reviewStage === 6 ? '已转阶段 6 复核。' : '请核对最新规则结果。'
      view.done('人工裁决已保存，' + riskLabel(result.risk, form.value ?? null) + '。' + note)
    })
  }
  return { form, action, input, review, show, submit }
}
/** 输入当前条目和调用上下文，返回四选一弹窗。提交拒绝时保留本条输入，重新选择才更改动作。 */
export function DecisionDialog({ view, item, close }: Panel & { item: Finding }) {
  const { form, action, input, review, show, submit } = useDecision(view, item)
  return h(
    Modal,
    { name: '人工处理方式', busy: action.busy, close },
    h(
      'div',
      { className: 'decision' },
      h('strong', null, item.reason),
      item.risk === 'red' &&
        h('p', { className: 'risk-0' }, '✕ 红项须补件重算变绿，或明确暂不响应并转终审复核。'),
      h(
        'fieldset',
        { disabled: action.busy || review },
        method(form.value, (next) => {
          form.set(next)
          action.dismiss()
        }),
        form.value && h('p', null, GUIDES[form.value]),
        extra(view.api.catalog, form),
      ),
      review && h('p', { className: 'risk-1' }, '将更新本条原有处理记录，请再次确认。'),
      action.error && failure(action.error),
      h(
        'footer',
        null,
        h(
          'button',
          { onClick: review ? () => show(false) : close, disabled: action.busy },
          review ? '返回修改' : '取消',
        ),
        h(
          'button',
          { className: 'primary', disabled: action.busy || !input, onClick: submit },
          review ? '确认更新裁决' : '保存人工裁决',
        ),
      ),
    ),
  )
}
