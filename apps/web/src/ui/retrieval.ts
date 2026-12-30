// 两库共享人工发起的检索，结果必须与当前列表中的可用版本吻合。
// 选择出处仅跳转同一授权对象的水印页，不将结果解释为操作。
import { createElement as h, useState } from 'react'

import {
  type Asset,
  type Bid,
  type Catalog,
  type Hit,
  resolveHit,
  type Scope,
} from '../application/library.ts'
import { Modal, searchBox } from './catalog.ts'
import { empty, icon, useRead } from './controls.ts'
import { PreviewDialog } from './ocr.ts'

type Props = { kind: Scope; catalog: Catalog; rows: Asset[] | Bid[] }
function Hits({ kind, catalog, rows, term }: { term: string } & Props) {
  const results = useRead(term, () => catalog.search(kind, term))
  const [current, select] = useState<Hit>()
  const focus = current && resolveHit(rows, current)
  return results.render('正在检索已入库的内容…', (items) => {
    const matches = items.flatMap((hit, index) => {
      const entry = resolveHit(rows, hit)
      if (!entry) return []
      return h(
        'article',
        { key: index, className: 'snippet' },
        h(
          'button',
          { onClick: () => select(hit) },
          icon('document'),
          entry.doc.title + ' · 第 ' + entry.page + ' 页',
        ),
        h('p', null, hit.text),
      )
    })
    if (!matches.length) return empty('未找到可用片段', '请更换关键词或刷新资料后重试。', 'search')
    return h(
      'section',
      { 'aria-label': '检索结果' },
      matches,
      focus && h(PreviewDialog, { kind, catalog, ...focus, close: () => select(undefined) }),
    )
  })
}

/** 输入库和当前可见版本，返回检索入口。只有用户提交关键词才请求同源服务，失败可重试。 */
export function Retrieval(props: Props) {
  const [open, show] = useState(false)
  const [query, edit] = useState('')
  const [term, search] = useState('')
  function close() {
    show(false)
    edit('')
    search('')
  }
  const start = h('button', { onClick: () => show(true) }, icon('search'), '检索正文')
  return h(
    'div',
    null,
    start,
    open &&
      h(
        Modal,
        { name: '检索正文', close },
        h('p', null, '仅检索已就绪的最新内容。点击匹配项查看带水印原件。'),
        h(
          'div',
          { className: 'line' },
          searchBox('正文关键词', query, (next) => {
            edit(next)
            search('')
          }),
          h('button', { disabled: !query.trim(), onClick: () => search(query.trim()) }, '检索'),
        ),
        term && h(Hits, { ...props, term, key: term }),
      ),
  )
}
