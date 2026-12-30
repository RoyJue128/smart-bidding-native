// 阶段五只展示当前授权快照与服务端实测。参数编辑、错版与任务期间不展示旧证明。
// 完成任务后重新加载，下载须二次确认，进入终审仍由服务端检查前置阶段。
import { createElement as h, useState } from 'react'

import { eligible, groupPages, type Page, previewScope, type Rendered } from '../application/layout.ts'
import { stageState } from '../application/projects.ts'
import { Modal } from './catalog.ts'
import { empty, failure, icon, loading } from './controls.ts'
import { Running } from './decompose.ts'
import { type LayoutProps, type Tools, useLayout } from './layoutFlow.ts'
import { LayoutForm, type Panel } from './layoutForm.ts'
import { LayoutPreview } from './layoutPreview.ts'
import { LayoutChecks } from './layoutProof.ts'

function options(data: Rendered, changed: boolean) {
  if (changed) return empty('排版待更新', '请生成排版预览或刷新当前版本，再核对正文差异。', 'refresh')
  if (data.status === 'stale')
    return empty('排版依据已变更', '请按重新确认的正文生成排版预览。此前的排版仅供追溯。', 'refresh')
  if (data.pages.length && previewScope(data) === 'none')
    return empty('本版暂不可预览', '请核对分页、水印和复验证明，重新排版后再查看。', 'shield')
  if (!data.pages.length)
    return empty('暂无排版预览', '生成后可按分区查看目录、正文与附件扫描件。', 'document')
  return null
}
function attachment(page: Page | undefined) {
  if (page?.area !== 'attachment') return null
  return h(
    'p',
    { className: 'scan-source' },
    '章节 ' +
      page.section +
      ' · 资料 ' +
      page.asset +
      ' · 版本 ' +
      page.revision +
      ' · 原件第 ' +
      page.sourcePage +
      ' 页',
  )
}
function Download({ panel, disabled }: { panel: Panel; disabled: boolean }) {
  const [open, show] = useState(false)
  const { data, tools, config } = panel
  function confirm() {
    show(false)
    tools.draft(data, config)
  }
  return h(
    'div',
    null,
    h('button', { disabled, onClick: () => show(true) }, '导出草稿（带水印）'),
    open &&
      !disabled &&
      h(
        Modal,
        { name: '导出草稿', close: () => show(false) },
        h('p', null, '此文件尚未通过合规终审，不能用于交标。'),
        h('p', null, '将下载本版 DOCX，逐页带有“草稿-仅供内部核对”水印。请确认仅在授权范围内使用。'),
        h(
          'div',
          { className: 'toolbar' },
          h('button', { onClick: () => show(false) }, '取消'),
          h('button', { className: 'primary', onClick: confirm }, '二次确认导出草稿'),
        ),
      ),
  )
}
function actions(panel: Panel, disabled: boolean) {
  const { data, tools, config } = panel
  return h(
    'div',
    { className: 'print-actions' },
    h(Download, { panel, disabled }),
    data.status === 'confirmed'
      ? h('p', null, '已确认，请从阶段导航进入合规审查。')
      : h(
          'button',
          { className: 'primary', disabled, onClick: () => tools.advance(data, config) },
          '确认排版，进入合规审查',
        ),
  )
}
function Editor({ data, tools }: { data: Rendered; tools: Tools }) {
  const [fault, unavailable] = useState('')
  const panel = { data, tools, config: tools.edit?.config ?? data.config }
  const changed = !!fault || !!tools.edit || !!tools.error || tools.busy
  const scope = previewScope(data)
  const disabled = changed || !eligible(data)
  return h(
    'div',
    { className: 'print-editor', key: data.revision },
    h('div', { className: 'print-stack' }, h(LayoutForm, panel), h(LayoutChecks, { data, changed })),
    h(
      'div',
      { className: 'print-preview-stack' },
      actions(panel, disabled),
      h(LayoutPreview, {
        key: [data.id, data.revision, data.proof?.proofId, scope].join(':'),
        attachmentsBlocked: scope !== 'all',
        pages: groupPages(data.pages),
        unavailable,
        emptyView: fault ? failure(fault, tools.refresh) : options(data, changed),
        info: (page) => attachment(data.pages[page - 1]),
        read: (page) => tools.api.preview(data, page),
      }),
    ),
  )
}
function screen(data: Rendered, tools: Tools) {
  const { session, refresh, completed } = tools
  const job = data.job
  const state = data.states[4]
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'between print-heading' },
      h(
        'h2',
        { className: 'line' },
        '格式排版',
        state && h('span', { className: 'chip ' + state }, stageState(state)),
      ),
      h('small', null, '标包 ' + data.package + ' · 版本 ' + data.revision),
      h('button', { onClick: refresh, disabled: tools.busy }, icon('refresh'), '刷新排版'),
    ),
    job !== null
      ? h(Running, {
          session,
          id: job,
          kind: '排版',
          refresh,
          completed,
          load: () => tools.api.job(job, data.id),
        })
      : h(Editor, { key: data.revision, data, tools }),
  )
}
/** 输入阶段五项目上下文，返回按项目和版次隔离的排版视图。错误仅允许显式恢复。 */
export function LayoutWorkspace(props: LayoutProps) {
  const { tools, read, note, leaving } = useLayout(props)
  if (leaving) return loading('排版已确认，正在进入合规审查…')
  return h(
    'section',
    { 'aria-label': '格式排版', className: 'formatting' },
    note && h('p', { role: 'status', className: 'notice' }, note),
    tools.busy && h('p', { role: 'status' }, '正在核对本版排版…'),
    tools.error && failure(tools.error, tools.refresh),
    read.render('正在读取标包、正文和本版排版…', (value) => screen(value.layout, tools)),
  )
}
