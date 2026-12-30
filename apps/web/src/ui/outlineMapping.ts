// 展示评分项和材料的可选范围，按已授权的证据页区分绑定。
// 不改变固定内容，不在前端认定证据可用或评分通过。
import { type ChangeEvent, createElement as h } from 'react'

import { type Chapter, editable, samePage } from '../application/outline.ts'
import type { OutlineView } from './writingFlow.ts'
import { Anchor, proof } from './writingSource.ts'
export type Board = {
  view: OutlineView
  nodes: Chapter[]
  row: Chapter
  change: (next: Chapter[], deleted?: boolean) => void
}

/** 输入已选节点，返回可用映射和锁定说明，无业务异常。 */
export function fields({ view, row, nodes, change }: Board) {
  const locked = !editable(row)
  function edit(patch: Partial<Chapter>) {
    change(nodes.map((node) => (node === row ? { ...row, ...patch } : node)))
  }
  return h(
    'div',
    { className: 'author-options' },
    h(
      'label',
      null,
      '章节标题',
      h('input', {
        'aria-label': '章节标题',
        disabled: locked,
        value: row.title,
        onChange: (event: ChangeEvent<HTMLInputElement>) => edit({ title: event.target.value }),
      }),
    ),
    locked && h('p', null, '法定一级、必答章与固定表不可修改。请在文字子章调整映射。'),
    h('strong', null, '关联评分项'),
    view.outline.scores.map(({ anchorId, title }) => {
      const checked = row.scores.includes(anchorId)
      const scores = checked ? row.scores.filter((id) => id !== anchorId) : [...row.scores, anchorId]
      return h(
        'div',
        { key: anchorId, className: 'author-option' },
        h(
          'label',
          null,
          h('input', { type: 'checkbox', checked, disabled: locked, onChange: () => edit({ scores }) }),
          title,
        ),
        h(Anchor, { view, anchor: anchorId }),
      )
    }),
    h('strong', null, '绑定本包材料'),
    !view.outline.assets.length && h('small', null, '暂无可用材料，请先在阶段 2 核对。'),
    materialOptions(view, row, locked, edit),
  )
}

function materialOptions(
  view: OutlineView,
  row: Chapter,
  locked: boolean,
  edit: (patch: Partial<Chapter>) => void,
) {
  return view.outline.assets.map((source) => {
    const checked = row.assets.some((item) => samePage(source, item))
    const assets = checked ? row.assets.filter((item) => !samePage(source, item)) : [...row.assets, source]
    return h(
      'div',
      { key: JSON.stringify(source), className: 'author-option' },
      h(
        'label',
        null,
        h('input', { type: 'checkbox', disabled: locked, checked, onChange: () => edit({ assets }) }),
        '绑定资料 #' + source.id + ' 第 ' + source.page + ' 页',
      ),
      proof(view, source),
    )
  })
}
