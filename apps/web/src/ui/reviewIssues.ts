// 按后端五组检查展示结论与整改位置，建议与规则判断分栏。
// 只复用本版已授权的原文锚点，不从建议、标题或正文猜测证据。
import { createElement as h, useState } from 'react'

import { citation, clauses } from '../application/interpret.ts'
import { stageLabel } from '../application/projects.ts'
import { LOST, remedyPath, returnIssue } from '../application/remedy.ts'
import { canWaive, GROUPS, type Issue, mandatory, type Report } from '../application/review.ts'
import { SourceDialog } from './clausePreview.ts'
import { empty, icon } from './controls.ts'
import { marker, position } from './remedy.ts'
import type { ReviewView } from './reviewFlow.ts'
import { decision, Waiver } from './waiver.ts'

const RISKS = {
  red: ['risk-0', '✕ 废标风险'],
  amber: ['risk-1', '! 待人工确认'],
  green: ['risk-2', '✓ 已满足'],
} as const
function badge(issue: Issue) {
  const [tone, name] = RISKS[issue.risk]
  if (issue.waiver) return h('span', { className: 'risk-1' }, '! 已豁免 · 风险保留')
  return h('span', { className: tone }, name)
}
function locationLabel(issue: Issue) {
  const stage = stageLabel(issue.stage)
  return issue.stage === 4 ? stage + ' · ' + position(issue) : stage
}
function Evidence({ view, issue }: Detail) {
  const [show, open] = useState(false)
  const { doc } = view
  if (!issue.anchorId) return null
  if (!doc) return h('p', null, '原文依据已随定稿冻结。请在正式成品中核对。')
  const clause = clauses(doc).find((item) => item.anchorId === issue.anchorId)
  if (!clause) return h('p', null, '原文位置待核实，请返回对应阶段核对。')
  return h(
    'div',
    { className: 'review-source' },
    h('p', null, '招标原文 · ' + citation(clause)),
    h('button', { onClick: () => open(true) }, icon('document'), '查看水印原文'),
    show &&
      h(SourceDialog, {
        api: view.api.layout.writing.matching.tender,
        doc,
        clause,
        close: () => open(false),
      }),
  )
}
type Detail = { issue: Issue; view: ReviewView }
/** 输入本版条目及显示位置，返回同一组整改与留痕操作。错误由终审区统一处理。 */
export function Commands({ view, issue, compact }: Detail & { compact?: boolean }) {
  const [confirm, show] = useState(false)
  function go() {
    void view.run(async () => {
      const path = await view.session.projects.enter(view.project.id, issue.stage)
      location.assign(remedyPath(path, view.report, issue))
    })
  }
  return h(
    'div',
    { className: 'review-buttons' },
    h('button', { onClick: go, disabled: view.busy }, compact ? '去整改' : '打开位置去整改', icon('right')),
    canWaive(view.report, issue.id) &&
      h(
        'button',
        { onClick: () => show(true), disabled: view.busy },
        compact ? '豁免留痕' : '填写豁免理由并放行',
      ),
    confirm && h(Waiver, { view, issue, close: () => show(false) }),
  )
}
function IssueDetail({ issue, view }: Detail) {
  const { report } = view
  return h(
    'section',
    { 'aria-label': '问题详情', className: 'card review-detail' },
    h('div', { className: 'between' }, h('h2', null, '问题详情'), badge(issue)),
    h('small', null, '规则判断 · ' + GROUPS[issue.kind] + ' · ' + issue.rule),
    h('strong', null, issue.title),
    h('p', null, locationLabel(issue)),
    issue.finding && h('p', null, '匹配项 ' + issue.finding),
    h(Evidence, { issue, view }),
    issue.hint &&
      h(
        'div',
        { className: 'review-tip' },
        h('strong', null, 'AI 建议，请以原文和规则校验为准'),
        h('p', null, issue.hint),
      ),
    decision(issue),
    mandatory(issue) &&
      h(
        'strong',
        { className: 'risk-0' },
        issue.kind === 'diff' ? '正文差异不可豁免，请返回排版复核。' : '此项未处理前无法导出定稿。',
      ),
    report.status === 'ready' && h(Commands, { issue, view }),
  )
}
function reveal(node: HTMLButtonElement | null) {
  node?.scrollIntoView({ block: 'nearest' })
  node?.focus({ preventScroll: true })
}
type List = {
  report: Report
  selected: Issue | undefined
  select: (id: string) => void
  returned: Issue | undefined
}
function issueList({ report, selected, select, returned }: List) {
  return h(
    'section',
    { className: 'card review-list', 'aria-label': '终审问题' },
    h('h2', null, '终审问题'),
    report.checks.map((check) =>
      h(
        'div',
        { key: check.kind },
        h(
          'div',
          { className: 'between review-group' },
          h('strong', null, GROUPS[check.kind]),
          h('small', null, '待处理 ' + check.open + ' · 已闭环 ' + check.closed),
        ),
        report.issues
          .filter((issue) => issue.kind === check.kind)
          .map((issue) =>
            h(
              'button',
              {
                key: issue.id,
                'aria-label': issue.title,
                'aria-pressed': selected?.id === issue.id,
                'aria-description': locationLabel(issue),
                ref: returned === issue ? reveal : undefined,
                onClick: () => select(issue.id),
              },
              h('span', { className: 'between' }, badge(issue), h('small', null, '阶段 ' + issue.stage)),
              h('span', null, issue.title),
              issue.stage === 4 && h('small', null, position(issue)),
            ),
          ),
        !check.open && !check.closed && h('p', null, '本组暂无条目。'),
      ),
    ),
  )
}
/** 输入报告和项目用例，返回分组及当前条目，优先定位必须处理项。没有问题时仍保留五组核对结果。 */
export function Issues({ view }: { view: ReviewView }) {
  const { report } = view
  const [id, select] = useState('')
  const items = report.issues
  const hash = marker()
  const returned = returnIssue(report, hash)
  const selected = id
    ? items.find((item) => item.id === id)
    : hash
      ? returned
      : (items.find(mandatory) ?? items.find((item) => item.state === 'open') ?? items[0])
  if (!items.length) return empty('暂无终检条目', '请核对本版检查范围，再刷新终审。', 'shield')
  return h(
    'div',
    { className: 'review-grid' },
    issueList({ report, selected, select, returned: id ? undefined : returned }),
    selected
      ? h(IssueDetail, { view, issue: selected, key: selected.id })
      : h('p', { role: 'alert', className: 'notice' }, LOST, ' 请选择本次终检的问题。'),
  )
}
