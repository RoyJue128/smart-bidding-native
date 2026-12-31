// 分开展示内容差异、格式检查和实际字体证据，不能用零增删替代整体验证。
// 按服务端段落与单元格定位读取摘要，不复制正文，不自行推断中文地区字形。
import { createElement as h, useState } from 'react'

import {
  CHECKS,
  eligible,
  type FontEvidence,
  missingPage,
  type Proof,
  type Rendered,
  where,
} from '../application/layout.ts'
import { Modal } from './catalog.ts'
import { icon } from './controls.ts'

function label(key: string) {
  return Object.hasOwn(CHECKS, key) ? CHECKS[key as keyof typeof CHECKS] : '其他检查项'
}
function row(title: string, value: string) {
  return h('div', null, h('dt', null, title), h('dd', null, value))
}
function fonts(font: FontEvidence) {
  const actual = font.actual.trim() ? font.actual : '尚无实测证据'
  const mark = font.substituted === null ? '尚未核实' : font.substituted ? '使用替代字体' : '未替代'
  return h(
    'div',
    { className: 'font-evidence' },
    h(
      'dl',
      null,
      row('所选字体', font.selected),
      row('实际用字', actual),
      row('字体替代', mark),
      row('硬性要求', font.required.join('、') || '未列出硬性指定'),
    ),
    font.actual.trim() && h('small', null, '实际用字为 PDF 嵌入字体自述名，字形以核验结果为准。'),
    font.message && h('p', { className: font.substituted === false ? '' : 'risk-1' }, font.message),
  )
}
function summary(proof: Proof) {
  return '新增 ' + proof.added + ' 字 · 删除 ' + proof.deleted + ' 字'
}
function changes(proof: Proof) {
  return h(
    'div',
    { className: 'table proof-list' },
    h(
      'table',
      { 'aria-label': '逐项 SHA-256 对照' },
      h(
        'thead',
        null,
        h(
          'tr',
          null,
          ...['章节与位置', '排版前', '排版后', '新增 / 删除'].map((text) => h('th', { key: text }, text)),
        ),
      ),
      h(
        'tbody',
        null,
        proof.comparisons.map((item, index) => {
          const changed = !item.before || item.before !== item.after || item.added + item.deleted > 0
          return h(
            'tr',
            { key: index, className: changed ? 'risk-1' : '' },
            h('th', { scope: 'row' }, changed ? '! ' : '', where(item)),
            h('td', null, h('code', null, item.before || '缺少原段')),
            h('td', null, h('code', null, item.after || '缺少排版段')),
            h('td', null, item.added + ' / ' + item.deleted),
          )
        }),
      ),
    ),
  )
}
function ProofDialog({ proof, close }: { proof: Proof; close: () => void }) {
  const [only, toggle] = useState(false)
  const rows = proof.comparisons.filter(
    (row) => !row.before || row.before !== row.after || row.added || row.deleted,
  )
  return h(
    Modal,
    { name: '正文 Diff 证明', wide: true, close },
    h('p', null, summary(proof) + ' · 共 ' + proof.comparisons.length + ' 项'),
    h('p', { className: 'digest' }, '证明编号 ', h('code', null, proof.proofId)),
    h(
      'div',
      { className: 'between' },
      h('h3', null, '逐项 SHA-256 对照'),
      h(
        'button',
        { 'aria-pressed': only, disabled: !rows.length, onClick: () => toggle(!only) },
        only ? '查看全部' : '只看差异（' + rows.length + '）',
      ),
    ),
    proof.comparisons.length
      ? changes(only ? { ...proof, comparisons: rows } : proof)
      : h('p', null, '缺少逐项摘要，不能确认。'),
  )
}
function failures(codes: string[]) {
  const reasons = codes.filter((key) => Object.hasOwn(CHECKS, key)).map(label)
  const missing = codes.map(missingPage).filter((item) => item !== null)
  return h(
    'div',
    null,
    h('p', null, '请核对 ' + reasons.join('、')),
    codes.includes('attachments') &&
      h(
        'section',
        { 'aria-label': '漏附件定位' },
        missing.length
          ? missing.map(({ section, asset, revision, page }, index) =>
              h(
                'p',
                { key: index, className: 'risk-1' },
                '缺少附件 · 章节 ' +
                  section +
                  ' · 资料 ' +
                  asset +
                  ' · 版本 ' +
                  revision +
                  ' · 原件第 ' +
                  page +
                  ' 页',
              ),
            )
          : h('p', { className: 'risk-1' }, '附件核验未通过，暂无可靠定位，请核对附件绑定。'),
      ),
  )
}
function proofStatus(data: Rendered, show: () => void) {
  const { proof } = data
  if (!proof) return h('p', { className: 'risk-1' }, '尚无本版 Diff 证明，不能确认或导出。')
  const ok = eligible(data)
  return h(
    'div',
    { className: 'proof-status' },
    h(
      'strong',
      { className: ok ? 'risk-2' : 'risk-1' },
      ok ? '✓ 正文 0 字变更 · 复验通过' : '! 本版复验未通过',
    ),
    h('div', null, summary(proof)),
    !!proof.failures.length && failures(proof.failures),
    h('button', { onClick: show }, icon('document'), '查看正文 Diff 证明'),
  )
}
function items({ checks }: Rendered) {
  const passed = checks.filter((row) => row.passed).length
  return h(
    'details',
    { className: 'print-items', open: passed !== checks.length },
    h('summary', null, '检查明细 · ' + passed + ' / ' + checks.length + ' 项通过'),
    h(
      'ul',
      null,
      checks.map((row, index) =>
        h(
          'li',
          { key: index, className: row.passed ? '' : 'risk-1' },
          h('span', null, label(row.key)),
          h('span', null, row.passed ? '✓ 通过' : '! 未通过'),
        ),
      ),
    ),
  )
}
/** 输入本版检查结果与显示许可，返回可访问的证据清单。参数变化或证据缺失时不显示历史通过标记。 */
export function LayoutChecks({ data, changed }: { data: Rendered; changed: boolean }) {
  const [open, show] = useState(false)
  return h(
    'section',
    { className: 'card print-checks', 'aria-label': '格式检查清单' },
    h('h2', null, '格式检查清单'),
    changed
      ? h('p', { className: 'risk-1' }, '请重新生成预览，核对本版正文与格式。')
      : h(
          'div',
          null,
          proofStatus(data, () => show(true)),
          fonts(data.font),
          !!data.checks.length && items(data),
          data.proof && open && h(ProofDialog, { proof: data.proof, close: () => show(false) }),
        ),
  )
}
