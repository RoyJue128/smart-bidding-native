// 展示组织离线偏好、可选引擎与技能清单、两类台账及后台任务。
// 不接收模型凭证，不提供删除记录或手动触发任意技能的入口。
import { type ChangeEvent, createElement as h, useState } from 'react'

import { type Entry, isOffline, type Ledger, type Mode, type Session } from '../application/session.ts'
import { Tasks, useJobs } from './assistant.ts'
import type { ShelfProps } from './catalog.ts'
import { empty, icon, tabs, useRead } from './controls.ts'
import { type EngineProps, PreferencesPanel } from './engine.ts'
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
type Props = ShelfProps & EngineProps & { session: Session; mode: Mode }
function Engine(props: Props) {
  return h(
    'div',
    null,
    h(PreferencesPanel, props),
    h(
      'section',
      { className: 'card sheet' },
      h('h2', null, '阶段技能 · 只读'),
      SKILLS.map(([title, code]) =>
        h(
          'div',
          { key: code, className: 'between skill' },
          h('div', null, h('strong', null, title), h('small', null, code)),
          h('span', { className: 'muted' }, isOffline(props.mode) ? '离线模式' : '按阶段调用'),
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
  const headings = outbound
    ? ['时间', '操作人', '技能', '项目 / 段落', '实际型号', '结果']
    : ['时间', '操作人', '操作', '对象', '结果']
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
            outbound && h('td', null, row.model ?? '未记录'),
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
