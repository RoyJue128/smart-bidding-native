// 补遗上传、增量对照与人工消解。旧版来源限当前差异明示的锚点。
// 不用文档中的目标名称自动替换，覆盖与删除须再次核对具体目标。
import { type ChangeEvent, createElement as h, useState } from 'react'

import {
  checkTender,
  citation,
  type Clause,
  clauses,
  type Delta,
  fallbackClause,
  type Resolution,
} from '../application/interpret.ts'
import { stageLabel } from '../application/projects.ts'
import { choice, Modal } from './catalog.ts'
import { SourceDialog } from './clausePreview.ts'
import { failure, icon } from './controls.ts'
import { useChange, type View } from './flow.ts'
import { FileInput } from './tenderForm.ts'

const CHANGES = { add: '新增', delete: '删除', replace: '替换', uncertain: '待人工判定' }
const OPTIONS = { add: '新增条款', replace: '替换条款', delete: '删除条款' }
type Props = { view: View; delta: Delta }

/** 输入当前项目与关闭回调，返回补遗表单。重复内容提示原回执，拒绝时保留文件供核对。 */
export function AddendumDialog({ view, close }: { view: View; close: () => void }) {
  const [file, pick] = useState<File>()
  const action = useChange(view)
  const hint = file ? checkTender(file) : ''
  function submit() {
    if (!file || hint) return
    action.change(async () => {
      const result = await view.api.add(view.doc, file)
      return result.revision <= view.doc.revision
        ? '这份补遗已导入，未重复创建任务。'
        : '补遗已提交，正在对比变更。'
    })
  }
  return h(
    Modal,
    { name: '导入补遗/澄清通知', busy: action.busy, close },
    h('p', null, '开标前可导入补遗。只更新本包和公共条款，受影响的内容需重新核对。'),
    h('fieldset', { className: 'fields', disabled: action.busy }, h(FileInput, { name: '补遗文件', pick })),
    hint && failure(hint),
    action.error && failure(action.error, view.refresh),
    h(
      'footer',
      null,
      h('button', { disabled: action.busy, onClick: close }, '取消'),
      h(
        'button',
        { className: 'primary', disabled: action.busy || !file || !!hint, onClick: submit },
        action.busy ? '正在提交…' : '确认导入',
      ),
    ),
  )
}

function Difference({ view, clause, label }: { view: View; clause: Clause | null; label: string }) {
  const [open, show] = useState(false)
  return h(
    'div',
    null,
    h('small', null, label),
    clause && fallbackClause(clause) && h('strong', { className: 'risk-1' }, ' · 本机兜底'),
    h('p', null, clause?.text ?? '—'),
    clause &&
      h('button', { onClick: () => show(true) }, icon('document'), label + ' · ' + citation(clause)),
    open && clause && h(SourceDialog, { api: view.api, doc: view.doc, clause, close: () => show(false) }),
  )
}

function Target({ view, value, change }: { view: View; value: string; change: (target: string) => void }) {
  return h(
    'label',
    null,
    '对应原条款',
    h(
      'select',
      {
        value,
        'aria-label': '对应原条款',
        onChange: (event: ChangeEvent<HTMLSelectElement>) => change(event.target.value),
      },
      h('option', { value: '' }, '请选择原条款'),
      clauses(view.doc).map((item) =>
        h('option', { key: item.id, value: item.id }, citation(item) + ' · ' + item.text),
      ),
    ),
  )
}

function confirmation(mode: Resolution, delta: Delta, item: Clause | undefined) {
  return '请再次确认' + OPTIONS[mode] + '。' + (mode === 'add' ? delta.after?.text : item?.text)
}

function ResolutionForm({ view, delta }: Props) {
  const [mode, set] = useState<Resolution>('replace')
  const [target, change] = useState('')
  const [confirm, check] = useState(false)
  const action = useChange(view)
  const item = clauses(view.doc).find((row) => row.id === target)
  function submit() {
    if (!confirm) return check(true)
    action.change(async () => {
      await view.api.resolve(view.doc, delta, mode, target)
      return '差异处理已保存，请重新核对变动条款。'
    })
  }
  return h(
    'div',
    { className: 'resolve' },
    h(
      'fieldset',
      { disabled: action.busy || confirm },
      choice('差异处理方式', OPTIONS, mode, set),
      mode !== 'add' && h(Target, { view, value: target, change }),
    ),
    confirm && h('p', { className: 'risk-1' }, confirmation(mode, delta, item)),
    action.error && failure(action.error, view.refresh),
    h(
      'div',
      { className: 'line' },
      confirm && h('button', { onClick: () => check(false), disabled: action.busy }, '返回修改'),
      h(
        'button',
        { onClick: submit, disabled: action.busy || (mode !== 'add' && !item) },
        confirm ? '确认处理差异' : '核对处理方式',
      ),
    ),
  )
}

function ChangeRow({ view, delta }: Props) {
  return h(
    'article',
    { className: 'delta-row' },
    h('strong', null, CHANGES[delta.action]),
    h(
      'div',
      { className: 'delta-pair' },
      h(Difference, { view, clause: delta.before, label: '变更前' }),
      h(Difference, { view, clause: delta.after, label: '变更后' }),
    ),
    delta.action === 'uncertain' &&
      view.doc.status === 'review_delta' &&
      h(ResolutionForm, { view, delta }),
  )
}

/** 输入当前快照，返回标黄阶段和增量对照。待判定时展开人工处理，无差异时隐藏。 */
export function Impact(view: View) {
  const { doc } = view
  const stages = doc.states.flatMap((state, index) =>
    state === 'needs_review' ? [stageLabel(index + 1)] : [],
  )
  const pending = doc.status === 'review_delta'
  if (!doc.changes.length && !stages.length && !pending) return null
  return h(
    'section',
    { 'aria-label': '补遗影响范围', className: 'card impact' },
    h(
      'details',
      { open: pending },
      h('summary', null, '补遗影响范围 · ' + doc.changes.length + ' 处' + (pending ? ' · 待人工判定' : '')),
      h(
        'p',
        null,
        stages.length
          ? '! 需重新确认 · ' + stages.join('、')
          : '请对照补遗原文核对变更，未受影响的确认保留。',
      ),
      doc.changes.map((delta, index) => h(ChangeRow, { view, delta, key: doc.revision + '-' + index })),
    ),
  )
}
