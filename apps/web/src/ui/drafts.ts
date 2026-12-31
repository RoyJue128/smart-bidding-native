// 人工编辑、逐段采纳和待补充快填。保留原始空白及占位位置。
// 候选与正文独立渲染，不根据建议、服务期限或文件内容自动写入或确认。
import { type ChangeEvent, createElement as h, useEffect, useRef, useState } from 'react'

import { fill, type Mark, paragraphs, pendingText, placeholders } from '../application/sections.ts'
import { Modal } from './catalog.ts'
import { failure, useAction } from './controls.ts'
import type { Editor } from './versions.ts'
import { proof } from './writingSource.ts'

type TextProps = Editor & { text: string; update: (text: string) => void }
type Close = { close: () => void }
function QuickFill({ mark, text, update, close }: { mark: Mark } & TextProps & Close) {
  const [value, set] = useState('')
  const action = useAction()
  const apply = () =>
    void action.run(async () => {
      update(fill(text, mark, value))
      close()
    })
  return h(
    Modal,
    { name: '填写待补充项', close },
    h('p', { className: 'risk-1' }, mark.label),
    h(
      'label',
      { className: 'fields' },
      '核实后的内容',
      h('textarea', {
        value,
        rows: 4,
        onChange: (event: ChangeEvent<HTMLTextAreaElement>) => set(event.target.value),
      }),
    ),
    action.error && failure(action.error),
    h(
      'footer',
      null,
      h('button', { onClick: close }, '取消'),
      h('button', { onClick: apply, disabled: !value.trim(), className: 'primary' }, '填入正文'),
    ),
  )
}
function useReviewLine({ view, row }: Editor) {
  const field = useRef<HTMLTextAreaElement>(null)
  const target = view.remedy
  useEffect(() => {
    const input = field.current
    if (!input || view.edit || !target?.spot || target.issue.section !== row.id) return
    const { before, text } = target.spot
    input.focus()
    input.setSelectionRange(before.length, before.length + text.length)
  }, [target, row.id, view.edit])
  return field
}
function Manual(props: TextProps) {
  const { view, row, text, update } = props
  const [mark, select] = useState<Mark>()
  const edit = view.edit
  const input = useReviewLine(props)
  return h(
    'section',
    { 'aria-label': '人工编辑', className: 'human-copy' },
    h(
      'div',
      { className: 'between' },
      h('strong', null, '人工正文区'),
      h('small', null, edit ? '未保存' : '版本 v' + row.version),
    ),
    h('textarea', {
      ref: input,
      'aria-label': '人工正文区',
      value: text,
      rows: 10,
      placeholder: '请核对来源后填写正文。缺少依据时保留【待补充：说明】。',
      onChange: (e: ChangeEvent<HTMLTextAreaElement>) => update(e.target.value),
    }),
    h(
      'div',
      { className: 'line' },
      placeholders(text).map((item) =>
        h('button', { key: item.start, className: 'gap', onClick: () => select(item) }, item.label),
      ),
    ),
    h(Save, { view, row, text, update }),
    mark && h(QuickFill, { ...props, mark, close: () => select(undefined) }),
  )
}
function Save({ view, row, text }: TextProps) {
  const [prompt, ask] = useState<'save' | 'discard'>()
  const close = () => ask(undefined)
  const edit = view.edit
  function save() {
    if (!edit) return
    close()
    view.submit(
      () => view.api.save(view.book, row, edit, !!row.human),
      '已保存版本快照，请逐章确认。',
      () => view.setEdit(undefined),
    )
  }
  const discard = () => {
    view.setEdit(undefined)
    close()
  }
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'line' },
      h(
        'button',
        {
          disabled: !edit || !text.trim() || view.book.status === 'processing',
          onClick: () => (row.human ? ask('save') : save()),
        },
        '保存版本快照',
      ),
      edit && h('button', { onClick: () => ask('discard') }, '放弃修改'),
    ),
    prompt && savePrompt(prompt, close, save, discard),
  )
}
function savePrompt(prompt: 'save' | 'discard', close: () => void, save: () => void, discard: () => void) {
  return h(
    Modal,
    { name: '核对正文修改', close },
    h(
      'p',
      null,
      prompt === 'save' ? '将以人工编辑的全文保存新快照，下游须重新核对。' : '要放弃未保存的修改吗？',
    ),
    h(
      'footer',
      null,
      h('button', { onClick: close }, '取消'),
      h(
        'button',
        { onClick: prompt === 'save' ? save : discard },
        prompt === 'save' ? '确认保存' : '确认放弃',
      ),
    ),
  )
}
function historySources({ view, row }: Editor) {
  if (!row.history.length) return null
  return h(
    'div',
    null,
    h('strong', null, '已清洗历史来源'),
    row.history.map((item) => proof(view, item)),
  )
}

function Suggestions({ view, row }: Editor) {
  const [selected, choose] = useState(1)
  const [asking, ask] = useState(false)
  const label = row.fallback ? '候选草稿区' : 'AI 建议草稿区'
  const lines = paragraphs(row.draft)
  const processing = view.book.status === 'processing'
  const disabled = processing || !!view.edit
  const generate = () =>
    view.submit(() => view.api.draft(view.book, row), '草稿任务已提交，人工正文保持独立。')
  function adopt(index: number, replace: boolean) {
    ask(false)
    view.submit(
      () => view.api.adopt(view.book, row, index, replace, replace),
      '已按所选段落保存新版本，请核对正文。',
    )
  }
  return h(
    'section',
    { 'aria-label': label, className: 'candidate' },
    h(
      'div',
      { className: 'between' },
      h('strong', null, label),
      h('button', { onClick: generate, disabled }, '生成草稿'),
    ),
    h(
      'p',
      null,
      processing ? '正在生成，上一份候选暂停采纳。' : '候选待核 · AI 建议，请以原文和规则校验为准。',
    ),
    h('p', { className: 'risk-1' }, '! 试运行期限等要求如有冲突，请先人工核对，勿直接承诺更严条件。'),
    !lines.length && h('p', null, '尚无候选，请先生成草稿。'),
    candidateLines(lines, selected, choose, disabled, adopt),
    !!lines.length &&
      h(
        'button',
        { disabled: disabled || !lines[selected - 1]?.trim(), onClick: () => ask(true) },
        '替换正文',
      ),
    view.edit && h('small', null, '请先保存或放弃人工修改，再操作草稿。'),
    historySources({ view, row }),
    asking && replacePrompt(selected, lines, ask, adopt),
  )
}
type Adopt = (index: number, replace: boolean) => void
function candidateLines(
  lines: string[],
  selected: number,
  choose: (key: number) => void,
  disabled: boolean,
  adopt: Adopt,
) {
  return lines.map(
    (text, i) =>
      text.trim() &&
      h(
        'div',
        { key: i, className: 'draft-line' },
        h(
          'label',
          null,
          h('input', {
            type: 'radio',
            name: 'candidate',
            checked: selected === i + 1,
            onChange: () => choose(i + 1),
            'aria-label': '选择第 ' + (i + 1) + ' 段',
          }),
          marked(text),
        ),
        h('button', { disabled, onClick: () => adopt(i + 1, false) }, '插入第 ' + (i + 1) + ' 段'),
      ),
  )
}
function replacePrompt(selected: number, lines: string[], ask: (value: boolean) => void, adopt: Adopt) {
  return h(
    Modal,
    { name: '替换正文', close: () => ask(false) },
    h('p', null, '将以第 ' + selected + ' 段替换整章人工正文，生成新版本。请核对承诺和依据。'),
    h('pre', null, lines[selected - 1]),
    h(
      'footer',
      null,
      h('button', { onClick: () => ask(false) }, '取消'),
      h('button', { onClick: () => adopt(selected, true) }, '确认替换'),
    ),
  )
}
/** 输入纯文本，返回逐处标黄的占位符与原始文字，不解析任何标记语言。 */
export function marked(text: string) {
  return text
    .split(/(【待补充[^【】\n]*】)/gu)
    .map((part, index) => (index % 2 ? h('mark', { key: index }, part) : part))
}
/** 输入可编辑章节，返回物理分离的人工区与候选区。重读仍保留同版人工修改。 */
export function Drafts({ view, row }: Editor) {
  const text = view.edit?.text ?? row.human
  function update(value: string) {
    view.setEdit(value === row.human ? undefined : pendingText(view.book, row, value))
  }
  return h(
    'div',
    { className: 'drafts' },
    h(Manual, { view, row, text, update }),
    h(Suggestions, { view, row, key: view.book.revision + ':' + row.id }),
  )
}
