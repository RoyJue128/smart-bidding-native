// 并排展示招标原文与当前规则依据，候选与已绑定证据分开显示。
// 点击才取当前证据水印页，缺少锚点不猜测章节、页码或来源。
import { createElement as h, useState } from 'react'

import { citation } from '../application/interpret.ts'
import {
  type Decision,
  type Evidence,
  type Finding,
  OPTIONS,
  riskLabel,
  sourceOf,
} from '../application/matching.ts'
import { SourceDialog } from './clausePreview.ts'
import { failure, icon, useAction } from './controls.ts'
import { DecisionDialog } from './decisions.ts'
import type { MatchView } from './matchFlow.ts'
import { PreviewDialog } from './ocr.ts'

const TONES = { red: 'risk-0', amber: 'risk-1', green: 'risk-2' }
const METHODS = {
  added_asset: 'asset',
  referenced_history: 'history',
  manual_note: 'note',
  deferred: 'defer',
} as const
type Props = { view: MatchView; item: Finding }

/** 输入一条规则结论和最新处理记录，返回含风险及操作文字的标签，颜色只取原始风险。 */
export function badges(item: Finding, record?: Decision) {
  const method = record ? METHODS[record.action] : null
  return h(
    'span',
    { className: 'badges' },
    h('span', { className: 'chip ' + TONES[item.risk] }, riskLabel(item.risk, method)),
    method
      ? h(
          'span',
          { className: 'chip' },
          OPTIONS[method],
          record?.reviewStage === 6 ? ' · 转阶段 6 复核' : '',
        )
      : item.risk !== 'green' && h('span', { className: 'chip' }, '待人工裁决'),
  )
}

type Frame = Awaited<ReturnType<MatchView['api']['evidence']>>
/** 输入证据和授权读取器，返回单页水印入口。错版时提示重新加载。 */
export function Proof({ view, source }: { view: Pick<MatchView, 'api' | 'refresh'>; source: Evidence }) {
  const [frame, show] = useState<Frame>()
  const action = useAction()
  const name =
    (source.kind === 'asset' ? '企业资料' : '历史投标书') +
    ' #' +
    source.id +
    ' · 版本 ' +
    source.revision +
    ' · 第 ' +
    source.page +
    ' 页'
  function open() {
    void action.run(async () => show(await view.api.evidence(source)))
  }
  return h(
    'div',
    null,
    h('button', { disabled: action.busy, onClick: open }, icon('document'), name),
    action.busy && h('p', { role: 'status' }, '正在核对资料版本…'),
    action.error && failure(action.error, view.refresh),
    frame && h(PreviewDialog, { ...frame, catalog: view.api.catalog, close: () => show(undefined) }),
  )
}
function proofs(rows: Evidence[], view: MatchView) {
  return rows.map((source, index) => h(Proof, { view, source, key: index }))
}
const MISSING: Record<string, string> = {
  expiry: '证书有效期',
  certificate: '有效证书',
  catalog: '数据库目录',
  screenshot: '目录截图',
  commitment: '信创承诺',
  compatLetter: '监控兼容承诺',
  compatProof: '兼容测试证明',
  scope: '供货范围页',
  stamp: '盖章页',
  date: '签订日期页',
  powerW: '输入功率',
  windMs: '抗风速度',
  shell: '外壳材质',
}
function missing(item: Finding) {
  const labels = item.missing.flatMap((key) => (Object.hasOwn(MISSING, key) ? [MISSING[key]] : []))
  if (!item.missing.length) return null
  return h(
    'p',
    { className: 'proof-gaps' },
    '待核依据 ' + item.missing.length + ' 项',
    labels.length ? ' · ' + labels.join('、') : '',
  )
}
function Compare({ view, item }: Props) {
  const [open, show] = useState(false)
  const row = sourceOf(view, item)
  return h(
    'div',
    { className: 'match-pair' },
    h(
      'div',
      null,
      h('strong', null, '招标要求'),
      row ? h('p', null, row.text) : h('p', null, '当前未提供可核对的原文位置。'),
      row &&
        h(
          'button',
          { onClick: () => show(true), 'aria-label': '核对原文' },
          icon('document'),
          '核对原文 · ' + citation(row),
        ),
      row &&
        open &&
        h(SourceDialog, { api: view.api.tender, doc: view.doc, clause: row, close: () => show(false) }),
    ),
    h(
      'div',
      null,
      h('strong', null, '我方响应与证据'),
      h('p', null, item.reason),
      missing(item),
      item.evidence.length ? proofs(item.evidence, view) : h('small', null, '此项暂无已绑定的材料页。'),
    ),
  )
}
function prior(view: MatchView, record: Decision) {
  return h(
    'section',
    { className: 'resolution' },
    h('strong', null, '已记录 · ' + OPTIONS[METHODS[record.action]]),
    record.reason && h('p', null, record.reason),
    record.source && h(Proof, { view, source: record.source }),
    record.reviewStage === 6 && h('p', { className: 'risk-1' }, '! 暂不响应，阶段 6 仍须复核。'),
  )
}

/** 输入选中的当前条目，返回双栏证据和人工处理入口。绿色项不提供补救建议或裁决入口。 */
export function MatchDetail({ view, item }: Props) {
  const [open, show] = useState(false)
  const record = view.set.decisions.findLast((row) => row.finding === item.id)
  const gap = item.risk !== 'green'
  return h(
    'section',
    { 'aria-label': '匹配详情', className: 'card match-detail' },
    h('div', { className: 'between' }, badges(item, record), h('small', null, '规则判断 · ' + item.rule)),
    h('h2', null, '匹配依据'),
    h(Compare, { view, item }),
    item.candidates.length > 0 &&
      h('details', null, h('summary', null, '候选材料 · 未采纳'), proofs(item.candidates, view)),
    gap &&
      item.advice &&
      h(
        'section',
        { className: 'resolution' },
        h('strong', null, item.fallback ? '本机兜底建议' : '核对建议'),
        h('p', null, item.advice),
      ),
    record && prior(view, record),
    gap &&
      h(
        'div',
        { className: 'resolution between' },
        h('small', null, '缺口须人工核对，说明和引用不消除风险。'),
        h('button', { onClick: () => show(true) }, '处理缺口'),
      ),
    open && h(DecisionDialog, { view, item, close: () => show(false) }),
  )
}
