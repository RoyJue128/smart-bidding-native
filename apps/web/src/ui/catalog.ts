// 两库共享的标题、统计、筛选、确认与侧栏读取器。只把已授权的摘要交给页面。
// 不在本地计算业务结论，不从文档内容构造操作或地址。
import {
  type ChangeEvent,
  createElement as h,
  type ReactNode,
  type SyntheticEvent,
  useEffect,
  useRef,
  useState,
} from 'react'

import { type Catalog, type Original, type Scope, type Status } from '../application/library.ts'
import type { Session } from '../application/session.ts'
import { failure, icon, useAction, useRead } from './controls.ts'

const NOTICE_MS = 4000
/** 输入无，返回本轮写入提示及更新入口。自动收起，页面销毁时取消定时器。 */
export function useNotice() {
  const [notice, write] = useState<{ text: string }>()
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => write(undefined), NOTICE_MS)
    return () => clearTimeout(timer)
  }, [notice])
  return [notice?.text, (text: string) => write({ text })] as const
}

export const STATUS: Record<Status, string> = {
  processing: '解析中',
  indexing: '索引中',
  pending_review: '待人工复核',
  ready: '已就绪',
  blocked: '暂不可用',
}
export type Shelf = ReturnType<typeof useShelf>
export type ShelfProps = { shelf: Shelf }
export type End = (id?: number) => void

/** 输入已验证会话、资料用例和当前页面。返回两库的视图状态，非当前库只保留计数，加载错误各自隔离。 */
export function useShelf(catalog: Catalog, session: Session, page: string) {
  const assets = useRead('assets', async () => {
    const data = await catalog.assets()
    return page === 'library' ? data : { ...data, items: [] }
  })
  const history = useRead('history', async () => {
    const data = await catalog.history()
    return page === 'history' ? data : { ...data, items: [] }
  })
  return { catalog, session, assets, history }
}

/** 输入页面标题、介绍和新增动作，返回单一主要入口，无异常。 */
export function heading(title: string, copy: string, label: string, open: () => void) {
  return h(
    'div',
    { className: 'between title' },
    h('div', null, h('h1', null, title), h('p', null, copy)),
    h('button', { className: 'primary', onClick: open }, icon('add'), label),
  )
}

/** 输入标题、数字和可选语义色，返回统计卡。未统计时调用方提供空值提示。 */
export function totals(items: [string, string | number, string?][]) {
  return h(
    'div',
    { className: 'totals' },
    items.map(([label, value, tone]) =>
      h(
        'div',
        { className: 'card', key: label },
        h('span', { className: 'muted' }, label),
        h('strong', { className: tone }, value),
      ),
    ),
  )
}

/** 输入控件名、枚举和回调，返回带名称的下拉选项，无业务异常。 */
export function choice<T extends string>(
  name: string,
  options: Record<T, string>,
  value: T,
  select: (next: T) => void,
  disabled = false,
) {
  return h(
    'select',
    {
      'aria-label': name,
      value,
      disabled,
      onChange: (event: ChangeEvent<HTMLSelectElement>) => {
        const next = event.target.value
        if (Object.hasOwn(options, next)) select(next as T)
      },
    },
    Object.entries<string>(options).map(([key, label]) => h('option', { key, value: key }, label)),
  )
}

/** 输入筛选标题、枚举及选中值，输出互斥筛选项，无业务异常。 */
export function filters<T extends string>(
  title: string,
  options: Record<T, string>,
  current: T,
  select: (next: T) => void,
) {
  return h(
    'div',
    { role: 'group', 'aria-label': title, className: 'segment' },
    (Object.keys(options) as T[]).map((key) =>
      h('button', { key, 'aria-pressed': current === key, onClick: () => select(key) }, options[key]),
    ),
  )
}

/** 输入关键词和回调，返回本地筛选框，不提交表单，无异常。 */
export function searchBox(name: string, query: string, update: (text: string) => void) {
  return h(
    'label',
    { className: 'search' },
    icon('search'),
    h('input', {
      type: 'search',
      maxLength: 120,
      'aria-label': name,
      placeholder: name,
      value: query,
      onChange: (event: ChangeEvent<HTMLInputElement>) => update(event.target.value),
    }),
  )
}

/** 输入列名和表格行，返回可横向滚动的结果表格，无异常。 */
export function table(columns: string[], rows: ReactNode) {
  return h(
    'div',
    { className: 'table' },
    h(
      'table',
      null,
      h(
        'thead',
        null,
        h(
          'tr',
          null,
          columns.map((column) => h('th', { key: column, scope: 'col' }, column)),
        ),
      ),
      h('tbody', null, rows),
    ),
  )
}

type ModalProps = { name: string; close: () => void; busy?: boolean; wide?: boolean; children?: ReactNode }
/** 输入可访问名称、关闭动作、提交状态和内容。返回原生模态框，提交时阻止误关闭。 */
export function Modal({ name, busy, close, wide, children }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return h(
    'dialog',
    {
      ref,
      'aria-label': name,
      className: wide ? 'catalog-dialog wide' : 'catalog-dialog',
      onCancel: (event: SyntheticEvent<HTMLDialogElement>) => {
        event.preventDefault()
        if (!busy) close()
      },
    },
    h(
      'header',
      { className: 'between' },
      h('h2', null, name),
      h(
        'button',
        { className: 'plain', onClick: close, disabled: busy, 'aria-label': '关闭' },
        icon('close'),
      ),
    ),
    children,
  )
}

/** 输入目标库、当前资料与关闭回调，返回删除二次确认框。失败留在原位，成功清除选择。 */
export function DeleteDialog({
  catalog,
  kind,
  doc,
  done,
  close,
}: {
  catalog: Catalog
  kind: Scope
  doc: Original
  done: End
  close: () => void
}) {
  const action = useAction()
  function remove() {
    void action.run(async () => {
      await catalog.remove(kind, doc, true)
      done()
    })
  }
  return h(
    Modal,
    { name: '确认删除', busy: action.busy, close },
    h(
      'p',
      null,
      '删除「' + doc.title + '」（版本 ' + doc.revision + '）后，该条目将从列表及检索结果中移除。',
    ),
    action.error && failure(action.error),
    h(
      'footer',
      null,
      h('button', { onClick: close, disabled: action.busy }, '取消'),
      h(
        'button',
        { className: 'primary', disabled: action.busy, onClick: remove },
        action.busy ? '正在删除…' : '确认删除',
      ),
    ),
  )
}
