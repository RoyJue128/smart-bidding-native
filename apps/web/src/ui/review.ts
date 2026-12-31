// 从最后一次确认的排版进入终审。扫描、受阻、导出和发布完全由当前报告驱动。
// 简报只作参考，不把未处理的普通提示、已豁免项或历史名称盲区描述为已消除。
import { createElement as h } from 'react'

import { exportAllowed, type Report } from '../application/review.ts'
import { totals } from './catalog.ts'
import { empty, failure, icon } from './controls.ts'
import { Running } from './decompose.ts'
import { ExportAction, legacy, Published } from './exports.ts'
import { fallbackNotice } from './fallback.ts'
import { type ReviewProps, type ReviewView, useReview } from './reviewFlow.ts'
import { Issues } from './reviewIssues.ts'

const STATUS = {
  empty: '待终检',
  processing: '终检中',
  stale: '依据已更新',
  exporting: '定稿生成中',
  published: '已发布',
}
function stats(report: Report) {
  const { summary } = report
  return h(
    'section',
    { 'aria-label': '终审统计' },
    totals([
      ['待处理', summary.open],
      ['高风险', summary.red, summary.red ? 'risk-0' : ''],
      ['已闭环', summary.closed],
      ['遗留问题', summary.legacy],
    ]),
    h('p', null, '高风险已计入待处理。已闭环含人工豁免，遗留问题含已处置的待补充项与暂不响应项。'),
  )
}
function brief(report: Report) {
  return h(
    'section',
    { className: 'card review-brief', 'aria-label': '一页式简报', id: 'review-brief', tabIndex: -1 },
    h(
      'div',
      { className: 'line' },
      icon('bot'),
      h('h2', null, '一页式简报'),
      h('small', null, '扫描 #' + report.review + ' · 扫描时快照'),
    ),
    h('p', null, report.brief || '本次暂无简报，请逐项核对规则判断。'),
    legacy(report),
    h(
      'small',
      null,
      report.brief.startsWith('AI 建议，请以原文和规则校验为准')
        ? '当前处置结果见终审统计。'
        : 'AI 建议，请以原文和规则校验为准。当前处置结果见终审统计。',
    ),
  )
}
function Toolbar({ view }: { view: ReviewView }) {
  const { report, api } = view
  const ready = report.status === 'ready'
  const allowed = exportAllowed(report)
  const status = report.status === 'ready' ? (allowed ? '待人工定稿' : '导出受阻') : STATUS[report.status]
  function scan() {
    view.submit(() => api.scan(report), '终检已入队，重扫不会沿用此前的豁免。')
  }
  return h(
    'div',
    { className: 'between review-head' },
    h(
      'div',
      null,
      h(
        'h2',
        { className: 'line' },
        icon('shield'),
        '合规审查与定稿导出',
        h('span', { className: ready && !allowed ? 'chip risk-0' : 'chip' }, status),
      ),
      h(
        'p',
        null,
        '标包 ' + report.package + ' · 输入版 ' + report.inputRevision + ' · 项目版 ' + report.revision,
      ),
    ),
    h(
      'div',
      { className: 'review-buttons' },
      h('button', { onClick: view.refresh, disabled: view.busy }, icon('refresh'), '刷新终审'),
      ['ready', 'stale', 'empty'].includes(report.status) &&
        h('button', { onClick: scan, disabled: view.busy, className: ready ? '' : 'primary' }, '运行终检'),
      ready && h(ExportAction, { view }),
    ),
  )
}
function task(view: ReviewView) {
  const { report, api } = view
  if (!report.job) return null
  return h(Running, {
    key: report.job,
    id: report.job,
    load: () => api.job(report),
    kind: report.status === 'processing' ? '终检' : '定稿',
    session: view.session,
    refresh: view.refresh,
    completed: view.completed,
  })
}
function content(view: ReviewView) {
  const { report } = view
  if (report.status === 'empty')
    return empty('等待运行终检', '核对废标项、待补充项、三大致命雷区、前序遗留及正文零字差异。', 'shield')
  if (report.status === 'stale')
    return empty(
      '上游已变更，须重新终检',
      '此前报告、豁免和导出依据已失效。请按本版排版证明重新运行终检。',
      'refresh',
    )
  if (report.status === 'processing') return task(view)
  return h(
    'div',
    null,
    task(view),
    report.fallback && fallbackNotice('本轮终审提示或简报含本机兜底内容，请核对原文和规则判断。'),
    h(Published, { view }),
    report.status === 'ready' &&
      h(
        'p',
        { className: 'review-guide' },
        '重扫将生成新扫描号，旧放行仅留作追溯。',
        h('a', { href: '/settings#audit' }, '查看业务审计'),
      ),
    stats(report),
    brief(report),
    h(Issues, { view }),
  )
}
/** 输入当前项目、会话与阶段用例，返回终检工作区。失效与失败不显示旧版操作。 */
export function ReviewWorkspace(props: ReviewProps) {
  const { read, tools, note } = useReview(props)
  return h(
    'section',
    { 'aria-label': '合规审查与定稿导出', className: 'final-review' },
    note && h('p', { className: 'notice', role: 'status' }, note),
    tools.error
      ? failure(tools.error, tools.refresh)
      : read.render('正在核对终审版本与排版依据…', (value) => {
          const view = { ...value, ...tools }
          const { report } = view
          const key = [report.revision, report.review, report.status].join('/')
          return h('div', { key }, h(Toolbar, { view }), content(view))
        }),
  )
}
