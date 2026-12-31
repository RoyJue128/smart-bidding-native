// 在 A4 三个分区按制品原页序取授权页图，切页立即销毁上一页。
// 只显示服务器已有水印的 PNG，不在浏览器拼装附件、重画正文或请求原件。
import { type ChangeEvent, createElement as h, type ReactNode, useEffect, useState } from 'react'

import { selectSheet } from '../application/layout.ts'
import { message } from '../application/session.ts'
import { Modal } from './catalog.ts'
import { empty, icon, loading, tabs } from './controls.ts'

const ZONES = { cover: '封面与目录', body: '正文与确定性偏离表', attachments: '附件页' }
type Zone = keyof typeof ZONES
export type Groups = Record<Zone, number[]>
type Props = {
  unavailable: (text: string) => void
  attachmentsBlocked: boolean
  pages: Groups
  read: (page: number) => Promise<string>
  info: (page: number) => ReactNode
  emptyView?: ReactNode
}
type Leaf = { page: number } & Pick<Props, 'read' | 'unavailable'>
function Picture({ page, read, unavailable }: Leaf) {
  const [shown, change] = useState(false)
  const [large, show] = useState(false)
  const [encoded, setImage] = useState<string>()
  useEffect(() => {
    let active = true
    void read(page).then(
      (result) => {
        if (active) setImage(result)
      },
      (error) => {
        if (active) unavailable(message(error))
      },
    )
    return () => {
      active = false
    }
  }, [page])
  if (!encoded) return loading('正在读取第 ' + page + ' 页…')
  const src = 'data:image/png;base64,' + encoded
  const alt = '带水印排版预览第 ' + page + ' 页'
  return h(
    'div',
    { className: 'paper-frame' },
    !shown && loading('正在显示预览页…'),
    h('img', {
      src,
      alt,
      draggable: false,
      hidden: !shown,
      onError: () => unavailable('本页无法显示，请重新加载水印预览。'),
      onLoad: () => change(true),
    }),
    shown && h('button', { onClick: () => show(true) }, icon('search'), '放大查看'),
    large &&
      h(
        Modal,
        { name: '放大预览', wide: true, close: () => show(false) },
        h('img', { src, alt: '放大预览第 ' + page + ' 页', className: 'paper-zoom', draggable: false }),
      ),
  )
}
function Pages({
  pages,
  read,
  info,
  unavailable,
}: { pages: number[] } & Pick<Props, 'read' | 'info' | 'unavailable'>) {
  const [index, set] = useState(0)
  if (!pages.length) return empty('此分区暂无页面', '请核对本次排版的目录和附件绑定。', 'document')
  const { page, previous, next } = selectSheet(pages, index)
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'between pagination' },
      h('button', { disabled: !previous, onClick: () => set(index - 1) }, '上一页'),
      h(
        'select',
        {
          'aria-label': '跳至预览页',
          value: index,
          onChange: (event: ChangeEvent<HTMLSelectElement>) => set(Number(event.target.value)),
        },
        pages.map((number, i) => h('option', { key: number, value: i }, '第 ' + number + ' 页')),
      ),
      h('small', null, '本区 ' + (index + 1) + ' / ' + pages.length),
      h('button', { disabled: !next, onClick: () => set(index + 1) }, '下一页'),
    ),
    info(page),
    h(Picture, { key: page, page, read, unavailable }),
  )
}
/** 输入已核实的实页分区、受保护的读取器和空态，返回分页预览。失败联动停用当前证明。 */
export function LayoutPreview({ pages, read, info, emptyView, unavailable, attachmentsBlocked }: Props) {
  const [zone, select] = useState<Zone>('cover')
  const blocked = zone === 'attachments' && attachmentsBlocked
  const content = blocked
    ? empty('附件核验未通过', '全部附件页暂停预览，请核对格式检查清单中的附件绑定。', 'shield')
    : h(Pages, { key: zone, pages: pages[zone], read, info, unavailable })
  return h(
    'section',
    { 'aria-label': 'A4 预览', className: 'card layout-preview' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, 'A4 预览'),
      h('small', { className: 'line' }, icon('shield'), '授权水印页'),
    ),
    tabs('预览分区', ZONES, zone, select),
    h('div', { role: 'tabpanel', 'aria-label': ZONES[zone] }, emptyView ?? content),
  )
}
