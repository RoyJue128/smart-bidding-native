// 正式导出仅使用当前扫描授权的格式，排队成功不创建本地快照，也不自动归档。
// 人工留痕和清洗覆盖不足在导出前及成品区持续可见，草稿不进入此入口。
import { createElement as h, useState } from 'react'

import {
  exportAllowed,
  type Format,
  FORMATS,
  legacyWarning,
  mandatory,
  type Report,
} from '../application/review.ts'
import { Archive } from './archive.ts'
import { Modal } from './catalog.ts'
import { icon } from './controls.ts'
import type { ReviewView } from './reviewFlow.ts'
import { Commands } from './reviewIssues.ts'
import { decision } from './waiver.ts'

const LABEL = { docx: 'Word', pdf: 'PDF' }
type Props = { view: ReviewView }
type Dialog = Props & { close: () => void }
/** 输入报告，返回清洗盲区提示，不推断无历史残留。 */
export function legacy(report: Report) {
  if (!legacyWarning(report)) return null
  return h(
    'p',
    { className: 'risk-1' },
    '! 旧名称仍待人工核对。清洗后无法排除无标签旧名称或非精确别名，请核对招标人及项目名称。',
  )
}
function risks(report: Report) {
  const waived = report.issues
    .filter((item) => item.waiver)
    .sort((a, b) => (a.waiver?.id ?? 0) - (b.waiver?.id ?? 0))
  return h(
    'div',
    { className: 'review-risks' },
    legacy(report),
    report.summary.open > 0 &&
      h('p', { className: 'risk-1' }, '! 尚有 ' + report.summary.open + ' 项待人工核对，请逐条查看。'),
    waived.length > 0 &&
      h('div', null, h('strong', null, '首页附《未闭环风险自查提示页》'), waived.map(decision)),
  )
}
function Barrier({ view, close }: Dialog) {
  const blockers = view.report.issues.filter(mandatory)
  return h(
    Modal,
    { name: '导出已被阻断', close },
    h('strong', null, '请先处理未闭环的风险并核对本版终审依据。'),
    blockers.map((issue) =>
      h(
        'article',
        { key: issue.id, 'aria-label': issue.title, className: 'review-blocker' },
        h(
          'p',
          { className: issue.risk === 'red' ? 'risk-0' : 'risk-1' },
          (issue.risk === 'red' ? '✕ ' : '! ') + issue.title,
        ),
        h(Commands, { view, issue, compact: true }),
      ),
    ),
    h('p', null, '前五阶段确认、当前包与版本、有效扫描及正文零字差异不可豁免。'),
    h('button', { className: 'primary', onClick: close }, '返回逐条处理'),
  )
}
function choices(formats: Format[], toggle: (format: Format) => void) {
  return h(
    'fieldset',
    { className: 'final-formats' },
    h('legend', null, '定稿格式'),
    FORMATS.map((format) =>
      h(
        'label',
        { key: format },
        h('input', {
          type: 'checkbox',
          checked: formats.includes(format),
          onChange: () => toggle(format),
        }),
        LABEL[format] + '（.' + format + '）',
      ),
    ),
  )
}
function Finalize({ view, close }: Dialog) {
  const [formats, select] = useState<Format[]>([...FORMATS])
  function toggle(value: Format) {
    select(formats.includes(value) ? formats.filter((format) => format !== value) : [...formats, value])
  }
  function submit() {
    close()
    view.submit(
      () => view.api.publish(view.report, formats, true),
      '定稿任务已入队，请等待全部所选格式核验完成。',
    )
  }
  return h(
    Modal,
    { name: '定稿导出', close },
    h(
      'strong',
      null,
      view.project.title + ' · 标包 ' + view.report.package + ' · 输入版 ' + view.report.inputRevision,
    ),
    h(
      'p',
      null,
      '请核对正文零字差异复验及人工决定。确认后生成不可变快照，正式成品不带草稿水印。需人工交标，导出不会自动标记为已投或归档。',
    ),
    risks(view.report),
    choices(formats, toggle),
    !formats.length && h('p', { role: 'alert' }, '请至少选择一种定稿格式。'),
    h(
      'div',
      { className: 'between review-buttons' },
      h('button', { onClick: close }, '取消'),
      h(
        'button',
        { className: 'primary', onClick: submit, disabled: !formats.length || view.busy },
        '二次确认并生成定稿包',
      ),
    ),
  )
}
/** 输入已完成扫描，返回导出与阻断对话框。不能通过按钮绕过本版授权。 */
export function ExportAction({ view }: Props) {
  const [show, open] = useState(false)
  const allowed = exportAllowed(view.report)
  return h(
    'div',
    null,
    h(
      'button',
      { className: 'primary', disabled: view.busy, onClick: () => open(true) },
      '终审通过并导出定稿',
    ),
    show && h(allowed ? Finalize : Barrier, { view, close: () => open(false) }),
  )
}
/** 输入当前版本，返回已发布清单和人工下载入口，未发布时不创建下载按钮。 */
export function Published({ view }: Props) {
  const { report } = view
  if (report.status !== 'published' || !report.snapshot) return null
  return h(
    'section',
    { className: 'card sheet', 'aria-label': '正式成品' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, '正式成品 · 快照 #' + report.snapshot),
      h('span', { className: 'chip' }, view.project.status === 'archived' ? '已投归档' : '已定稿 · 未归档'),
    ),
    h('p', null, '本次已发布的正式文件不带草稿水印。阶段五水印草稿仅供内部核对。'),
    risks(report),
    h(
      'div',
      { className: 'review-buttons' },
      report.files.map((file) =>
        h(
          'button',
          { key: file.format, disabled: view.busy, onClick: () => view.download(report, file.format) },
          icon('document'),
          '下载 ' + LABEL[file.format] + ' 定稿',
        ),
      ),
      h(Archive, { project: view.project, api: view.api }),
    ),
  )
}
