// 只允许用户手动发送一次当前提问。问答按纯文本渲染，来源由独立按钮显式打开。
// 消息和选择仅在当前范围内存中存在，切换项目、会话或版本后清除。
import {
  type ChangeEvent,
  createElement as h,
  type ReactNode,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'

import {
  type AssistantApi,
  LABEL,
  LIMIT,
  OFFLINE,
  type Scope,
  SECRET_WARNING,
  sensitive,
  type Source,
  type Thread,
  type Transcript,
  type Turn,
} from '../application/assistant.ts'
import { TABLES } from '../application/interpret.ts'
import { Modal } from './catalog.ts'
import { Page } from './clausePreview.ts'
import { useRead } from './controls.ts'

export type Chat = { api: AssistantApi; member: string; offline: boolean }
type Props = Chat & Scope & { intro: ReactNode; visible: boolean }
function sourceName(source: Source) {
  return source.ref + ' · ' + TABLES[source.table] + ' · 第 ' + source.page + ' 页'
}
function Citation({ source, thread, close }: { source: Source; thread: Thread; close: () => void }) {
  const [local] = useState(() => new AbortController())
  useLayoutEffect(() => () => local.abort(), [local])
  const page = useRead(source.anchorId, () => thread.preview(source, local.signal))
  return h(
    Modal,
    { name: '原文核对', close, wide: true },
    h(
      'div',
      { className: 'source-pane' },
      h('strong', null, sourceName(source)),
      page.render('正在读取带水印原文…', (value) =>
        h(Page, { value, shown: () => undefined, retry: page.refresh }),
      ),
      h('small', null, '仅授权查看 · 账号水印'),
    ),
  )
}
function turnView({ question, answer }: Turn, index: number, view: (source: Source) => void) {
  return h(
    'article',
    { key: index, className: 'exchange' },
    h('div', { className: 'question' }, question),
    h(
      'div',
      { className: 'bubble' },
      h('strong', null, answer.mode === 'online' ? 'DeepSeek 助手' : answer.label),
      h('div', null, answer.answer),
      answer.sources.map((source) =>
        h('button', { key: source.ref, onClick: () => view(source) }, '查看来源 ' + sourceName(source)),
      ),
    ),
  )
}
function useThread(props: Props) {
  const [log, show] = useState<Transcript>({ turns: [] })
  const [source, view] = useState<Source>()
  const [thread] = useState(() => props.api.open({ target: props.target, member: props.member }, show))
  useLayoutEffect(() => {
    window.addEventListener('pagehide', thread.close)
    return () => {
      window.removeEventListener('pagehide', thread.close)
      thread.close()
    }
  }, [thread])
  return { log, source, view, thread }
}
type Panel = ReturnType<typeof useThread>
function historyView({ log, view, thread }: Panel) {
  return h(
    'div',
    { role: 'log', 'aria-label': '对话记录', 'aria-live': 'polite' },
    log.turns.map((turn, index) => turnView(turn, index, view)),
    log.pending && h('div', { className: 'question' }, log.pending),
    log.pending && h('p', { role: 'status' }, '正在生成建议…'),
    log.failed && h('div', { className: 'question' }, log.failed),
    log.error &&
      h(
        'div',
        { role: 'alert', className: 'notice' },
        log.error,
        log.expired
          ? h('button', { onClick: () => location.reload() }, '刷新页面')
          : retry(log.failed, thread),
      ),
  )
}
function retry(text: string | undefined, thread: Thread) {
  if (!text) return null
  return h(
    'div',
    null,
    h('small', null, '重试将作为新问题发送，不会自动重放。'),
    h('button', { onClick: () => void thread.send(text) }, '重试发送'),
  )
}
function Composer({ log, thread, offline }: Pick<Panel, 'log' | 'thread'> & { offline: boolean }) {
  const [draft, edit] = useState('')
  const [warning, warn] = useState(false)
  const count = Array.from(draft.trim()).length
  const disabled = offline || !!log.pending || log.expired
  function change(event: ChangeEvent<HTMLTextAreaElement>) {
    const text = event.currentTarget.value
    const unsafe = sensitive(text)
    warn(unsafe)
    edit(unsafe ? '' : text)
  }
  function send() {
    if (disabled || !count || count > LIMIT) return
    void thread.send(draft)
    edit('')
  }
  return h(
    'div',
    { className: 'composer' },
    h('small', null, LABEL),
    offline && h('p', null, OFFLINE),
    warning && h('p', { role: 'alert' }, SECRET_WARNING),
    h('textarea', {
      disabled,
      rows: 2,
      value: draft,
      onChange: change,
      autoComplete: 'off',
      spellCheck: false,
      'aria-label': '助手消息',
      placeholder: offline ? '离线模式' : '就当前阶段提问，请勿输入敏感信息',
    }),
    h(
      'div',
      { className: 'between' },
      h('small', { 'aria-live': 'polite' }, count > LIMIT ? '问题不能超过 1000 字' : count + ' / ' + LIMIT),
      h(
        'button',
        { className: 'primary', disabled: disabled || !count || count > LIMIT, onClick: send },
        '发送',
      ),
    ),
  )
}
/** 输入已授权的会话范围和阶段提示，返回对话面板。发送及来源异常仅在本页提示。 */
export function Conversation(props: Props) {
  const panel = useThread(props)
  const { log, source, thread, view } = panel
  const scroll = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const area = scroll.current
    if (props.visible && area && (log.turns.length || log.error || log.pending))
      area.scrollTop = area.scrollHeight
  }, [log, props.visible])
  return h(
    'div',
    { className: 'chat' },
    h('div', { className: 'chat-scroll', ref: scroll }, props.intro, historyView(panel)),
    h(Composer, { key: String(!!log.expired), log, thread, offline: props.offline }),
    source && !log.expired && h(Citation, { source, thread, close: () => view(undefined) }),
  )
}
