// 复核最新正文与按章版本记录，回退只提交已选的旧版本号。
// 不在浏览器合并或覆盖远端原文。保留本轮未提交文本，显式选择后才切换编辑基线。
import { type ChangeEvent, createElement as h, useState } from 'react'

import { pendingText, type Section, type Version } from '../application/sections.ts'
import { Modal } from './catalog.ts'
import { empty, failure, useRead } from './controls.ts'
import type { BookView } from './writingFlow.ts'

export type Editor = { view: BookView; row: Section }

function column(title: string, text: string) {
  return h('div', null, h('strong', null, title), h('pre', null, text || '（空正文）'))
}
/** 输入当前章节与关闭动作，返回历史对比和二次确认。读取失败不允许回退。 */
export function Versions({ view, row, close }: Editor & { close: () => void }) {
  const read = useRead(row.id + ':' + view.book.revision, () => view.api.versions(view.book, row))
  const [selected, select] = useState<number>()
  const [ask, request] = useState(false)
  function compare(versions: Version[]) {
    return compareVersions({ view, row, close }, versions, selected, select, ask, request)
  }
  return h(Modal, { name: '版本比较', wide: true, close }, read.render('正在读取章节快照…', compare))
}

function compareVersions(
  { view, row, close }: Editor & { close: () => void },
  versions: Version[],
  selected: number | undefined,
  select: (version: number) => void,
  ask: boolean,
  request: (value: boolean) => void,
) {
  const source =
    versions.find((item) => item.version === selected) ??
    versions.findLast((item) => item.version < row.version) ??
    versions.at(-1)
  if (!source) return empty('暂无历史快照', '请先保存一版正文。')
  function restore(source: Version) {
    close()
    view.submit(
      () => view.api.restore(view.book, row, source, true),
      '已回退为新版本，请重新确认本章并核对下游。',
    )
  }
  return h(
    'div',
    null,
    h(
      'label',
      null,
      '历史版本',
      h(
        'select',
        {
          'aria-label': '历史版本',
          value: source.version,
          disabled: ask,
          onChange: (event: ChangeEvent<HTMLSelectElement>) => select(Number(event.target.value)),
        },
        versions.map((item) => h('option', { key: item.version, value: item.version }, 'v' + item.version)),
      ),
    ),
    h(
      'div',
      { className: 'comparison' },
      column('历史版本 v' + source.version, source.text),
      column('当前版本 v' + row.version, row.human),
    ),
    view.edit && column('本地未保存', view.edit.text),
    h('p', null, source.text === row.human ? '两版正文相同。' : '两版正文有差异，请逐段核对。'),
    restorePrompt(ask, request, source, restore, !!view.edit || source.version >= row.version),
  )
}

function restorePrompt(
  ask: boolean,
  request: (value: boolean) => void,
  source: Version,
  restore: (value: Version) => void,
  disabled: boolean,
) {
  return ask
    ? h(
        'div',
        { className: 'notice' },
        h(
          'strong',
          null,
          '将 v' + source.version + ' 复制为新版本，保留原快照。须重新核对本章及下游内容。',
        ),
        h(
          'footer',
          null,
          h('button', { onClick: () => request(false) }, '取消'),
          h('button', { className: 'primary', onClick: () => restore(source) }, '确认回退'),
        ),
      )
    : h('footer', null, h('button', { onClick: () => request(true), disabled }, '回退到此版本'))
}
/** 输入已刷新的同包章节和内存副本，返回显式恢复入口。章节不再有效时仅允许放弃。 */
export function Recovery({ view }: { view: BookView }) {
  const [action, ask] = useState<'restore' | 'discard'>()
  const [compare, open] = useState(false)
  const edit = view.edit
  if (!edit) return null
  const same = sameBook(view)
  const row = currentText(view, edit.section)
  const text = edit.text
  const restore = action === 'restore'
  function apply() {
    if (restore && row) view.setEdit(pendingText(view.book, row, text))
    else view.setEdit(undefined)
    ask(undefined)
  }
  return h(
    'section',
    { className: 'card sheet', 'aria-label': '保存冲突' },
    failure('项目或章节已更新。本地编辑仍在，请比较后选择。'),
    same &&
      h(
        'div',
        { className: 'comparison' },
        column('本地修改 · 基于 v' + edit.version, edit.text),
        column('最新正文', row?.human ?? '章节不可用'),
      ),
    h(
      'div',
      { className: 'line' },
      row && h('button', { onClick: () => open(true) }, '版本比较'),
      row && h('button', { onClick: () => ask('restore') }, '保留本地编辑'),
      h('button', { onClick: () => ask('discard') }, '放弃本地编辑'),
    ),
    compare && row && h(Versions, { view, row, close: () => open(false) }),
    action && recoveryPrompt(restore, apply, () => ask(undefined)),
  )
}

function currentText(view: BookView, id: string) {
  return sameBook(view)
    ? view.book.sections.find((item) => item.id === id && item.mode === 'text')
    : undefined
}
function sameBook(view: BookView) {
  return view.book.package === view.edit?.package && view.book.id === view.edit.project
}
function recoveryPrompt(restore: boolean, apply: () => void, close: () => void) {
  return h(
    Modal,
    { name: '核对本地编辑', close },
    h(
      'p',
      null,
      restore
        ? '将本地文本带入新版编辑框。请逐段核对后另行保存。'
        : '放弃本页尚未保存的正文，重新使用服务端内容？',
    ),
    h(
      'footer',
      null,
      h('button', { onClick: close }, '取消'),
      h('button', { onClick: apply }, restore ? '确认保留' : '确认放弃'),
    ),
  )
}
