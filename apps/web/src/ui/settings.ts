// 展示组织离线偏好、只读引擎与技能清单、两类台账及后台任务。
// 不接收模型凭证，不提供删除记录或尚未交付的技能执行入口。
import { type ChangeEvent, createElement as h, useState } from 'react'

import { type Entry, isOffline, type Ledger, type Mode, type Session } from '../application/session.ts'
import { Tasks, useJobs } from './assistant.ts'
import type { ShelfProps } from './catalog.ts'
import { empty, failure, icon, tabs, useAction, useRead } from './controls.ts'
import { Rules } from './rules.ts'

const VIEWS = { rules: '校验规则', engine: 'AI 引擎与技能', records: '操作与外发记录', jobs: '后台任务' }
const LEDGERS = { audit: '业务操作记录', outbound: 'AI 脱敏外发记录' }
const DAYS = [1, 7, 30, 90, 365]
const SKILLS = [
  ['招标条款提取', 'tender-clause-extract'],
  ['缺口补救建议', 'gap-remediation-advisor'],
  ['偏离表草稿', 'deviation-table-draft'],
  ['大纲规划', 'outline-planner'],
  ['章节草稿', 'section-draft-writer'],
  ['一致性与占位符检查', 'consistency-and-placeholder-scan'],
  ['终审简报', 'supervisor-review-brief'],
]
type Props = ShelfProps & { session: Session; mode: Mode; update: (mode: Mode) => void }
function ModeCard({ session, mode, update }: Props) {
  const { run, busy, error } = useAction()
  const [saved, setSaved] = useState(false)
  function toggle() {
    setSaved(false)
    void run(async () => {
      update(await session.toggle(mode))
      setSaved(true)
    })
  }
  return h(
    'section',
    { className: 'card sheet' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, 'DeepSeek API'),
      h('span', { className: 'chip' }, mode.connected ? '受控连接已就绪' : '未连接'),
    ),
    h(
      'div',
      { className: 'between' },
      offlineDescription(mode),
      h(
        'button',
        {
          role: 'switch',
          'aria-label': '离线演示旁路',
          'aria-checked': mode.offline,
          disabled: busy,
          onClick: toggle,
        },
        busy ? '保存中…' : mode.offline ? '已开启' : '已关闭',
      ),
    ),
    error && failure(error, () => location.reload()),
    saved && h('p', { role: 'status' }, '离线偏好已保存。'),
    h(
      'div',
      { className: 'line' },
      icon('shield'),
      '安全裁剪与工具守卫已开启。终端、插件管理和本机文件访问已禁用。',
    ),
  )
}

function Engine(props: Props) {
  return h(
    'div',
    null,
    h(ModeCard, props),
    h(
      'section',
      { className: 'card sheet' },
      h('h2', null, '阶段技能 · 只读'),
      SKILLS.map(([title, code]) =>
        h(
          'div',
          { key: code, className: 'between skill' },
          h('div', null, h('strong', null, title), h('small', null, code)),
          h('span', { className: 'muted' }, '暂未开放'),
        ),
      ),
    ),
  )
}

function ledger(entries: Entry[], outbound: boolean) {
  if (!entries.length)
    return outbound
      ? empty(
          '所选时段暂无 AI 外发记录',
          '离线演练不会发起模型请求。请在业务操作记录中查看终审与归档操作。',
          'shield',
        )
      : empty('所选时段暂无业务操作记录', '请调整时间范围或刷新。', 'document')
  const headings = ['时间', '操作人', outbound ? '技能' : '操作', outbound ? '项目 / 段落' : '对象', '结果']
  return h(
    'div',
    { className: 'table' },
    h(
      'table',
      null,
      h('caption', null, '当前组织 · 只读记录'),
      h(
        'thead',
        null,
        h(
          'tr',
          null,
          headings.map((title) => h('th', { key: title, scope: 'col' }, title)),
        ),
      ),
      h(
        'tbody',
        null,
        entries.map((row) =>
          h(
            'tr',
            { key: row.id },
            h('td', null, new Date(row.at).toLocaleString('zh-CN')),
            h('td', null, row.alias),
            h('td', null, row.action),
            h('td', null, row.target),
            h('td', null, row.result),
          ),
        ),
      ),
    ),
  )
}

function Records({ session }: { session: Session }) {
  const [kind, setKind] = useState<Ledger>('audit')
  const [days, setDays] = useState(30)
  const data = useRead(kind + days, () => session.records(kind, days))
  return h(
    'section',
    null,
    h(
      'div',
      { className: 'between toolbar' },
      tabs('台账类别', LEDGERS, kind, setKind),
      h(
        'select',
        {
          'aria-label': '记录时间范围',
          value: days,
          onChange: (event: ChangeEvent<HTMLSelectElement>) => setDays(Number(event.target.value)),
        },
        DAYS.map((day) => h('option', { key: day, value: day }, '最近 ' + day + ' 天')),
      ),
      h('button', { onClick: data.refresh }, icon('refresh'), '刷新'),
    ),
    data.render('正在加载只读记录…', (entries) => ledger(entries, kind === 'outbound')),
  )
}

function Queue({ session }: { session: Session }) {
  const queue = useJobs(session)
  return h(Tasks, { queue })
}

/** 输入当前组织模式、设置用例和保存回调，返回四页签。请求失败原位提示。 */
export function Settings(props: Props) {
  const [tab, select] = useState<keyof typeof VIEWS>(location.hash === '#audit' ? 'records' : 'engine')
  const pages = {
    engine: h(Engine, props),
    records: h(Records, { session: props.session }),
    jobs: h(Queue, { session: props.session }),
    rules: h(Rules, { shelf: props.shelf }),
  }
  return h(
    'main',
    { className: 'settings' },
    h('h1', null, '系统设置'),
    tabs('系统设置', VIEWS, tab, select),
    h('section', { role: 'tabpanel', 'aria-label': VIEWS[tab] }, pages[tab]),
  )
}

function offlineDescription(mode: Mode) {
  return h(
    'div',
    null,
    h('strong', null, '离线演示旁路'),
    h(
      'p',
      null,
      isOffline(mode)
        ? '当前不发起外部模型请求。关闭旁路后，未连接时仍保持离线。'
        : '启用后，本组织将暂停模型请求。',
    ),
  )
}
