// 六张拆解底表共享当前快照。元数据和格式槽位直接使用已发布值。
// 不合成官方格式，不把未定位行绑定到猜测的页码。
import { createElement as h, useState } from 'react'

import {
  citation,
  type Clause,
  fallbackClause,
  type Table,
  TABLES,
  type Tender,
} from '../application/interpret.ts'
import { Modal, table } from './catalog.ts'
import { SourceDialog } from './clausePreview.ts'
import { empty, icon, tabs } from './controls.ts'
import type { View } from './flow.ts'

/** 输入当前拆解快照，返回选包名称或待选提示，无异常。 */
export function packageName(doc: Tender) {
  return doc.packages.find((option) => option.ref === doc.package)?.name ?? '待选标包'
}

function row(item: Clause, preview: () => void) {
  const template = item.table === 'templates' && !item.isolated
  return h(
    'tr',
    { key: item.id },
    h('td', null, item.package ? '所选包' : '公共'),
    h(
      'td',
      null,
      template ? h('strong', null, item.template) : item.text,
      template &&
        h('p', null, item.fields.length ? '填充位置 · ' + item.fields.join('、') : '官方原生格式'),
    ),
    h(
      'td',
      null,
      item.source === 'rule' ? '规则判断' : 'AI 建议',
      fallbackClause(item) && h('p', { className: 'risk-1' }, '! 本机兜底'),
      h('p', null, item.confirmed ? '✓ 已确认' : '! 待核对'),
    ),
    h('td', null, h('button', { onClick: preview }, icon('document'), citation(item))),
  )
}

function metadata({ doc, project }: View) {
  return h(
    'dl',
    { className: 'meta-table' },
    [
      ['项目名称', project.title],
      ['项目编号', doc.tenderCode || '未提供'],
      ['所选标包', packageName(doc)],
      ['最高投标限价', doc.maxBidLimitWan ? doc.maxBidLimitWan + ' 万元' : '未提供'],
      ['开标时间', project.deadline ? new Date(project.deadline).toLocaleString('zh-CN') : '未提供'],
    ].map(([name, value]) => h('div', { key: name }, h('dt', null, name), h('dd', null, value))),
  )
}

/** 输入当前项目、底表与关闭动作，返回可切换的六表。无记录明确展示空态，预览失败可重试。 */
export function Tables({ view, close }: { view: View; close: () => void }) {
  const [active, set] = useState<Table>('metadata')
  const [source, show] = useState<Clause>()
  const rows = view.doc.tables[active]
  return h(
    Modal,
    { name: '拆解底表与格式范本', close, wide: true },
    h('p', null, packageName(view.doc) + ' · 项目版本 ' + view.doc.revision),
    tabs('拆解底表', TABLES, active, set),
    h(
      'section',
      { role: 'tabpanel', 'aria-label': TABLES[active], className: 'tender-table' },
      active === 'metadata' && metadata(view),
      active === 'templates' && h('p', null, '仅列第六章原生格式范本，后续按原格式填充。'),
      rows.length
        ? table(
            ['适用范围', TABLES[active], '来源与确认', '原文位置'],
            rows.map((item) => row(item, () => show(item))),
          )
        : active !== 'metadata' && empty('当前底表没有记录', '请核对所选标包和原文件。', 'document'),
    ),
    source &&
      h(SourceDialog, { api: view.api, doc: view.doc, clause: source, close: () => show(undefined) }),
  )
}
