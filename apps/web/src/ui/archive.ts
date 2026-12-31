// 项目卡片和正式成品共用归档对话框。归档方式与二次确认均无默认选项。
// 只读取当前项目已发布的成品代号，归档和中止不互相回退。
import { createElement as h, useState } from 'react'

import type { Project } from '../application/projects.ts'
import type { ArchiveMode, Review } from '../application/review.ts'
import { Modal } from './catalog.ts'
import { icon, useAction, useRead } from './controls.ts'

type Props = { api: Review; project: Project }
type Choice = ArchiveMode | ''
function options(snapshot: number | null, mode: Choice, choose: (value: ArchiveMode) => void) {
  return h(
    'fieldset',
    { className: 'archive-choices' },
    h('legend', null, '归档方式'),
    h(
      'label',
      null,
      h('input', {
        type: 'radio',
        name: 'archive',
        checked: mode === 'submitted',
        disabled: snapshot === null,
        onChange: () => choose('submitted'),
      }),
      '线下已投',
    ),
    h(
      'p',
      null,
      snapshot === null
        ? '暂无已发布成品，不能按已投归档。'
        : '归档定稿快照 #' + snapshot + '，在历史投标书库生成系统归档并发起清洗。',
    ),
    h(
      'label',
      null,
      h('input', {
        type: 'radio',
        name: 'archive',
        checked: mode === 'abandoned',
        onChange: () => choose('abandoned'),
      }),
      '中止 / 放弃本次投标',
    ),
    h('p', null, '仅移出进行中列表，不写入历史投标书库。'),
  )
}
function Confirm({ api, project, close }: { close: () => void } & Props) {
  const [mode, choose] = useState<Choice>('')
  const [approved, check] = useState(false)
  const action = useAction()
  const read = useRead(String(project.revision), () => api.published(project))
  function submit(snapshot: number | null) {
    void action.run(async () => {
      const result = await api.archive(project, mode, snapshot, approved)
      location.assign(result.mode === 'submitted' ? '/history-bids#archive-' + result.history : '/projects')
    })
  }
  return h(
    Modal,
    { name: '归档项目确认', busy: action.busy, close },
    h('h3', null, project.title),
    h('small', null, '项目 #' + project.id + ' · 版本 ' + project.revision),
    read.render('正在核对正式成品…', (snapshot) =>
      h(
        'fieldset',
        { disabled: action.busy },
        options(snapshot, mode, (value) => {
          choose(value)
          check(false)
        }),
        h(
          'label',
          { className: 'line' },
          h('input', {
            type: 'checkbox',
            checked: approved,
            disabled: !mode,
            onChange: () => check(!approved),
          }),
          '我已核对项目与归档方式',
        ),
        action.error && h('p', { role: 'alert', className: 'notice' }, action.error),
        h(
          'div',
          { className: 'between review-buttons' },
          h('button', { onClick: close }, '取消'),
          h(
            'button',
            { className: 'primary', disabled: !approved || !mode, onClick: () => submit(snapshot) },
            '二次确认归档',
          ),
        ),
      ),
    ),
  )
}
/** 输入当前授权项目与终审用例，返回归档入口。已归档或已中止不再展示写操作。 */
export function Archive(props: Props) {
  const [open, show] = useState(false)
  if (['archived', 'abandoned'].includes(props.project.status)) return null
  return h(
    'div',
    { className: 'archive-action' },
    h('button', { onClick: () => show(true) }, icon('archive'), '归档沉淀'),
    open && h(Confirm, { ...props, close: () => show(false) }),
  )
}
