// 阶段一按十二板块串联条款、六张底表、原文及补遗对照。
// 选择条款只读取水印页。写入、撤销和阶段确认必须由明确的用户动作触发。
import { createElement as h, useState } from 'react'

import {
  batchPlan,
  citation,
  type Clause,
  clauses,
  fallbackClause,
  lowConfidence,
  SECTIONS,
} from '../application/interpret.ts'
import { stageLabel, stageState } from '../application/projects.ts'
import { AddendumDialog, Impact } from './addenda.ts'
import { ClausePreview } from './clausePreview.ts'
import { empty, failure, icon } from './controls.ts'
import { fallbackNotice } from './fallback.ts'
import { useChange, type View } from './flow.ts'
import { packageName, Tables } from './tables.ts'

const RISK = {
  red: ['risk-0', '✕ 废标风险'],
  amber: ['risk-1', '! 待人工确认'],
  green: ['risk-2', '✓ 已满足'],
} as const

function Navigation({ view, rows, section }: { view: View; rows: Clause[]; section: string }) {
  return h(
    'nav',
    { 'aria-label': '解读板块', className: 'card sections' },
    h('strong', null, '12 个解读板块'),
    SECTIONS.map((name, index) => {
      const number = String(index + 1).padStart(2, '0')
      const key = 'sec-' + number
      const items = rows.filter((row) => row.section === key)
      const local = items.some(fallbackClause)
      const pending = items.filter((row) => !row.confirmed).length
      const label = number + ' ' + name
      return h(
        'button',
        {
          key,
          'aria-label': label,
          'aria-description': local ? '含本机兜底条款' : undefined,
          'aria-pressed': section === key,
          onClick: () => view.select({ section: key }),
        },
        h('span', null, label, local && h('small', { className: 'risk-1' }, ' · 本机兜底')),
        h(
          'small',
          { className: pending ? 'risk-1' : '', title: pending ? '待确认' : '条款数' },
          pending || items.length,
        ),
      )
    }),
  )
}

function confidence(row: Clause) {
  if (row.isolated) return '仅本机处理'
  if (fallbackClause(row)) return '! 本机兜底'
  return row.confidence === null ? '! 缺置信度' : '置信度 ' + row.confidence + '%'
}

function tags(row: Clause) {
  const [tone, label] = RISK[row.risk]
  return h(
    'div',
    { className: 'badges' },
    h('span', { className: 'chip ' + tone }, label),
    row.critical && h('span', { className: 'chip risk-0' }, '关键项'),
    row.star && h('span', { className: 'chip' }, '★ 星号条款'),
    h('span', { className: 'chip' }, row.source === 'ai' ? 'AI 建议' : '规则判断'),
    h('span', { className: lowConfidence(row.confidence) ? 'chip risk-1' : 'chip' }, confidence(row)),
    row.uncertain && h('span', { className: 'chip risk-1' }, '! 定位存疑'),
  )
}

function ClauseCard({ row, active, view }: { row: Clause; active: boolean; view: View }) {
  const select = () => view.select({ section: row.section, id: row.id })
  return h(
    'article',
    {
      'aria-label': '条款 ' + (row.number || row.id),
      className: 'card clause-card',
      'data-selected': active,
    },
    h(
      'button',
      { className: 'plain clause-text', onClick: select, 'aria-pressed': active },
      tags(row),
      h('strong', null, row.text),
    ),
    h('button', { className: 'plain source-link', onClick: select }, icon('document'), citation(row)),
    h(
      'div',
      { className: 'between' },
      h('small', null, row.package ? '所选标包' : '公共条款'),
      h(
        'span',
        { className: row.confirmed ? 'risk-2' : 'risk-1' },
        row.confirmed ? '✓ 已确认' : '! 待核对',
      ),
    ),
  )
}

function Controls({ view }: { view: View }) {
  const [panel, open] = useState<'tables' | 'add'>()
  const action = useChange(view)
  const plan = batchPlan(clauses(view.doc))
  const blocked = action.busy || view.doc.status !== 'ready'
  function batch() {
    action.change(async () => {
      const result = await view.api.batch(view.doc)
      return '已批量确认 ' + result.accepted + ' 条，跳过 ' + result.skipped + ' 条须逐项核对的内容。'
    })
  }
  function advance() {
    void action.run(async () => {
      const result = await view.api.advance(view.doc)
      location.assign(await view.session.projects.enter(result.id, result.stage))
    })
  }
  return h(
    'div',
    { className: 'interpret-actions' },
    h(
      'div',
      { className: 'line' },
      h('button', { onClick: () => open('tables') }, '查看 6 张拆解底表与格式范本'),
      h('button', { onClick: () => open('add'), disabled: blocked }, '导入补遗/澄清通知'),
      h('button', { onClick: batch, disabled: blocked || !plan.eligible.length }, '批量确认非关键项'),
      h('button', { onClick: view.refresh, disabled: action.busy }, icon('refresh'), '刷新'),
      h(
        'button',
        {
          className: 'primary',
          disabled: blocked || !!plan.manual.length || view.doc.states[0] === 'confirmed',
          onClick: advance,
        },
        '确认招标解读，进入材料匹配',
      ),
    ),
    action.error && failure(action.error, view.refresh),
    panel === 'tables' && h(Tables, { view, close: () => open(undefined) }),
    panel === 'add' && h(AddendumDialog, { view, close: () => open(undefined) }),
  )
}

function tenderNotice(view: View, rows: Clause[]) {
  const { doc } = view
  if (doc.status === 'review_delta' && doc.changes.some(({ after }) => after && fallbackClause(after)))
    return fallbackNotice('补遗含本机兜底条款。请先在补遗影响范围核对变更前后原文，明确适用范围。')
  if (rows.some(fallbackClause))
    return fallbackNotice('请在标有“本机兜底”的板块中对照原文逐条核对，批量确认会跳过这些条款。')
  return null
}

function Overview({ view, rows }: { view: View; rows: Clause[] }) {
  const state = view.doc.states[0]
  const { manual, eligible } = batchPlan(rows)
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'line interpret-title' },
      h('h2', null, stageLabel(1)),
      state && h('span', { className: 'chip ' + state }, stageState(state)),
      h('span', { className: 'chip' }, packageName(view.doc)),
      h('small', null, rows.length + ' 条条款 · 待确认 ' + (manual.length + eligible.length) + ' 条'),
    ),
    tenderNotice(view, rows),
    h(Controls, { view }),
    manual.length > 0 &&
      h(
        'p',
        { className: 'risk-1 manual' },
        '! ' +
          manual.length +
          ' 条须逐项核对。批量确认将跳过仅本机处理的条款、红项、关键项、星号条款、定位存疑和置信度低于 85% 或缺失的条款。',
      ),
    h(Impact, view),
  )
}

/** 输入当前项目、快照和选择，返回板块与原件对照。无条目时展示该板块空态，失败可重读。 */
export function Interpret(view: View) {
  const rows = clauses(view.doc)
  const { section, id } = view.focus
  const filtered = rows.filter((row) => row.section === section)
  const selected = filtered.find((row) => row.id === id)
  const first = filtered[0]
  return h(
    'div',
    null,
    h(Overview, { view, rows }),
    view.remedy?.issue.stage === 4 &&
      h('p', { className: 'notice' }, '范本来源核对 · 请查看本版水印原件。校正条款不会补填范本槽位。'),
    h(
      'div',
      { className: 'read-grid' },
      h(Navigation, { view, rows, section }),
      h(
        'section',
        { 'aria-label': '条款列表', className: 'clause-list' },
        !first && empty('这个板块暂无条款', '请选择其他板块，或在拆解底表中核对资料。', 'document'),
        filtered.map((row) => h(ClauseCard, { key: row.id, row, active: row === selected, view })),
      ),
      selected
        ? h(ClausePreview, {
            view,
            clause: selected,
            key: JSON.stringify([view.doc.revision, selected.id, selected.anchorId]),
          })
        : empty('原文核对', '点击条款或章条页，查看带水印的原文与高亮。', 'document'),
    ),
  )
}
