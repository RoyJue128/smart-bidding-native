// 工作台的线性图标、页签和异步视图。只渲染文本和受控属性。
// 不持有身份或业务快照，切换筛选和销毁页面后丢弃旧请求结果。
import { createElement as h, type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from 'react'

import { message } from '../application/session.ts'

const PATHS = {
  folder: 'M3 6Q3 4 5 4H10L13 7H19Q21 7 21 9V18Q21 20 19 20H5Q3 20 3 18Z M3 10H21',
  archive: 'M3 4H21V9H3Z M5 9V20H19V9 M10 13H14',
  library: 'M4 5V20 M8 5V20 M12 5V20 M16 5L21 20',
  rail: 'M3 4H21V20H3Z M10 4V20 M14 10L16 12L14 14',
  settings:
    'M4 6H8 M12 6H20 M4 12H14 M18 12H20 M4 18H6 M10 18H20 M8 4V8H12V4Z M14 10V14H18V10Z M6 16V20H10V16Z',
  exit: 'M10 4H4V20H10 M9 12H21 M16 7L21 12L16 17',
  add: 'M12 5V19 M5 12H19',
  right: 'M5 12H19 M13 6L19 12L13 18',
  close: 'M6 6L18 18 M18 6L6 18',
  search: 'M17 10A7 7 0 1 1 3 10A7 7 0 1 1 17 10 M15 15L21 21',
  clock: 'M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12 M12 7V12L15 14',
  bot: 'M11 3Q12 11 20 12Q12 13 11 21Q10 13 2 12Q10 11 11 3Z M19 2V8 M16 5H22',
  shield: 'M12 3L20 6V11Q20 17 12 21Q4 17 4 11V6Z M8 12L11 15L16 9',
  refresh: 'M20 10A8 8 0 1 0 20 15 M20 4V10H14',
  theme: 'M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12Z M12 3V21',
  document: 'M5 3H14L19 8V21H5Z M14 3V8H19 M9 12H15 M9 16H14',
}
export type Icon = keyof typeof PATHS
/** 输入静态图标名，返回纯装饰矢量图，无异常。 */
export function icon(name: Icon) {
  return h(
    'svg',
    {
      width: 17,
      height: 17,
      viewBox: '0 0 24 24',
      fill: 'none',
      stroke: 'currentColor',
      strokeWidth: 1.5,
      strokeLinecap: 'round',
      strokeLinejoin: 'round',
      'aria-hidden': true,
    },
    h('path', { d: PATHS[name] }),
  )
}

/** 输入页签组及选择回调，返回支持左右键切换的控件，无业务异常。 */
export function tabs<T extends string>(
  name: string,
  labels: Record<T, string>,
  active: T,
  select: (key: T) => void,
) {
  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    const delta = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0
    if (!delta) return
    event.preventDefault()
    const items = Array.from(event.currentTarget.querySelectorAll('button'))
    const next =
      items[(items.findIndex((item) => item === event.target) + delta + items.length) % items.length]
    next?.focus()
    next?.click()
  }
  return h(
    'div',
    { role: 'tablist', 'aria-label': name, onKeyDown: navigate },
    (Object.keys(labels) as T[]).map((key) =>
      h(
        'button',
        {
          key,
          role: 'tab',
          'aria-selected': key === active,
          tabIndex: key === active ? 0 : -1,
          onClick: () => select(key),
        },
        labels[key],
      ),
    ),
  )
}

/** 输入进度说明，返回加载占位，无异常。 */
export function loading(copy: string) {
  return h('div', { className: 'loading', role: 'status' }, h('progress', { 'aria-label': copy }), copy)
}

/** 输入公开错误与可选重载动作，返回行内提示，无异常。 */
export function failure(copy: string, retry?: () => void) {
  return h(
    'div',
    { className: 'notice', role: 'alert' },
    copy,
    retry && h('button', { onClick: retry }, icon('refresh'), '重新加载'),
  )
}

/** 输入标题、引导和图标，返回无数据视图，无异常。 */
export function empty(title: string, guide: string, name: Icon = 'folder') {
  return h('div', { className: 'empty' }, icon(name), h('strong', null, title), h('p', null, guide))
}
type Result<T> = { key: string; value: T } | { key: string; error: string }

/** 输入包含所有筛选条件的键和只读用例，返回数据与刷新、渲染操作。读取失败转为公开提示。 */
export function useRead<T>(key: string, read: () => Promise<T>, initial?: T) {
  const initialLoad = useRef(true)
  const [revision, reload] = useState(0)
  const [result, set] = useState<Result<T> | undefined>(() =>
    initial === undefined ? undefined : { key, value: initial },
  )
  useEffect(() => {
    const first = initialLoad.current
    initialLoad.current = false
    if (first && initial !== undefined) return
    let active = true
    void read().then(
      (value) => {
        if (active) set({ key, value })
      },
      (error) => {
        if (active) set({ key, error: message(error) })
      },
    )
    return () => {
      active = false
    }
  }, [key, revision])
  const current = result?.key === key ? result : undefined
  const value = current && 'value' in current ? current.value : undefined
  const poll = () => reload((count) => count + 1)
  const refresh = () => {
    set(undefined)
    poll()
  }
  const render = (copy: string, draw: (snapshot: T) => ReactNode) => {
    if (!current) return loading(copy)
    if ('error' in current) return failure(current.error, refresh)
    return draw(current.value)
  }
  return { value, refresh, poll, render }
}

/** 输入用户操作，串行执行并返回忙碌状态和可展示错误，不传播原始异常。 */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function run(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (reason) {
      setError(message(reason))
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run, dismiss: () => setError('') }
}
