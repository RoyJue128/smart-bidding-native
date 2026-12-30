// 复用当前项目的条款定位与资料水印页。仅明确点击时请求授权预览。
// 无法定位的来源提示核对，不推断页码或向文档授予操作权限。
import { createElement as h, useState } from 'react'

import { citation } from '../application/interpret.ts'
import type { Evidence } from '../application/matching.ts'
import { type Chapter, citationFor } from '../application/outline.ts'
import { SourceDialog } from './clausePreview.ts'
import { icon } from './controls.ts'
import { Proof } from './matchDetail.ts'
import type { View } from './writingFlow.ts'

/** 输入本轮快照和锚点，返回已确认原文入口。缺失则提示核对，没有可执行动作。 */
export function Anchor({ view, anchor }: { view: View; anchor: string }) {
  const [open, show] = useState(false)
  const clause = citationFor(view, anchor)
  if (!clause) return h('small', { className: 'risk-1' }, '! 原文位置待核对')
  return h(
    'span',
    null,
    h(
      'button',
      { onClick: () => show(true), title: clause.text },
      icon('document'),
      '核对原文 · ' + citation(clause),
    ),
    open &&
      h(SourceDialog, { api: view.api.matching.tender, doc: view.doc, clause, close: () => show(false) }),
  )
}
/** 输入当前授权证据，返回绑定原版本和页码的入口。拒绝访问时可重读。 */
export function proof(view: View, source: Evidence) {
  return h(Proof, {
    view: { api: view.api.matching, refresh: view.refresh },
    source,
    key: JSON.stringify(source),
  })
}
/** 输入章节与快照，返回法定来源、评分锚点及绑定材料。无可靠位置时不显示猜测值。 */
export function sources(view: View, row: Chapter, nodes: Chapter[]) {
  const parent = nodes.find((item) => item.id === row.parent)
  const root = nodes.find((item) => item.id === parent?.parent)
  const anchor = row.anchor || parent?.anchor || root?.anchor || ''
  const assets = 'book' in view ? row.assets : []
  const refs = [...new Set([anchor, ...('book' in view ? row.scores : [])].filter(Boolean))]
  return h(
    'div',
    { className: 'author-sources' },
    refs.map((id) => h(Anchor, { key: id, view, anchor: id })),
    assets.map((source) => proof(view, source)),
    !refs.length && !assets.length && h('small', null, '尚无可核对的来源。'),
  )
}
