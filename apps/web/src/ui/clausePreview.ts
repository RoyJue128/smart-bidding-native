// 章条页选择联动原文核对。由服务端返回水印图，以同一归一化坐标系叠加行框。
// 仅显示所选锚点的结果，未定位、旧版或解码失败时不得沿用上次高亮或确认状态。
import { type ChangeEvent, createElement as h, useId, useState } from 'react'

import { citation, type Clause, fallbackClause, type WatermarkedPage } from '../application/interpret.ts'
import { Modal } from './catalog.ts'
import { failure, icon, loading, useRead } from './controls.ts'
import { type SourceView, useChange, type View } from './flow.ts'

function locate(node: SVGRectElement | null) {
  node?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}

function highlight({ bbox }: WatermarkedPage) {
  return h(
    'svg',
    { viewBox: '0 0 1 1', preserveAspectRatio: 'none', role: 'img', 'aria-label': '条款位置高亮' },
    h('rect', {
      x: bbox.x0,
      y: bbox.y0,
      width: bbox.x1 - bbox.x0,
      height: bbox.y1 - bbox.y0,
      vectorEffect: 'non-scaling-stroke',
      'data-testid': 'preview-highlight',
      ref: locate,
    }),
  )
}

/** 输入已校验水印页和回调，返回带坐标高亮的原图。解码失败只允许原位重读。 */
export function Page({
  value,
  shown,
  retry,
}: {
  value: WatermarkedPage
  shown: () => void
  retry: () => void
}) {
  const [state, change] = useState<'loading' | 'ready' | 'error'>('loading')
  if (state === 'error') return failure('原文页图未能显示，请重试。', retry)
  const ready = state === 'ready'
  return h(
    'div',
    { className: 'source-scroll' },
    !ready && loading('正在解码原文页…'),
    h(
      'figure',
      { hidden: !ready, 'data-anchor': value.anchorId, 'data-revision': value.revision },
      h('img', {
        alt: '带水印原文第 ' + value.page + ' 页',
        src: 'data:image/png;base64,' + value.imageBase64,
        'data-page': value.page,
        'data-testid': 'preview-page',
        draggable: false,
        onLoad: () => {
          change('ready')
          shown()
        },
        onError: () => change('error'),
      }),
      ready && highlight(value),
    ),
  )
}

function Located({ api, doc, clause, shown }: SourceView & { shown: () => void }) {
  const read = useRead(clause.anchorId, () => api.view(doc, clause))
  return read.render('正在读取带水印原文…', (value) => h(Page, { value, shown, retry: read.refresh }))
}

function Source(props: SourceView & { shown: () => void }) {
  const { clause, doc } = props
  return h(
    'div',
    { className: 'source-pane' },
    h('div', { className: 'line' }, icon('document'), h('strong', null, citation(clause))),
    h('small', null, '文档 ' + clause.document + ' · 项目版本 ' + doc.revision + ' · ' + clause.anchorId),
    fallbackClause(clause) && h('p', { className: 'risk-1' }, '! 本机兜底，请对照带水印的原文逐条核对。'),
    clause.uncertain && h('p', { className: 'risk-1' }, '! 定位存疑，需人工核对来源。'),
    clause.page && clause.bbox
      ? h(Located, props)
      : h('p', { className: 'notice' }, '未找到唯一的原文位置。请核对招标文件，当前不能确认。'),
    h('p', { className: 'line' }, icon('shield'), '仅授权查看 · 账号水印'),
    clause.isolated
      ? h('p', { className: 'notice' }, '本条仅可对照水印原件逐条确认，无需修改招标文件。')
      : h('details', null, h('summary', null, '查看原始条文'), h('p', null, clause.original)),
  )
}

/** 输入只读来源和关闭回调，返回旧版或底表原文弹窗。失败只允许重试原锚点。 */
export function SourceDialog({ close, ...props }: SourceView & { close: () => void }) {
  return h(Modal, { name: '原文核对', close, wide: true }, h(Source, { ...props, shown: () => undefined }))
}

type EditorProps = { view: View; clause: Clause }
function useEntry({ view, clause }: EditorProps) {
  const [text, edit] = useState(clause.text)
  const [shown, show] = useState(false)
  const action = useChange(view)
  const dirty = !clause.isolated && text.trim() !== clause.text.trim()
  function save(mode: 'single' | 'revoke') {
    action.change(async () => {
      const result = await view.api.review(view.doc, clause, mode, dirty ? text : undefined)
      if (!result.accepted) return '本次未变更条款，请核对最新状态。'
      if (mode === 'revoke') return '已撤销确认，请重新核对本条和受影响的后续阶段。'
      return dirty ? '校正已保存，已逐条确认。' : '条款已确认。'
    })
  }
  const blocked = action.busy || view.doc.status !== 'ready'
  const cannotSave = blocked || !dirty || !shown || !text.trim()
  const cannotConfirm = blocked || !shown || dirty
  return { text, edit, shown, show, action, dirty, save, blocked, cannotSave, cannotConfirm }
}

/** 输入当前快照和选中的条款，返回原件对照及人工校正入口。读取失败或更换版本后须重新核对。 */
export function ClausePreview({ view, clause }: EditorProps) {
  const help = useId()
  const { text, edit, shown, show, action, dirty, save, blocked, cannotSave, cannotConfirm } = useEntry({
    view,
    clause,
  })
  return h(
    'section',
    { 'aria-label': '原文核对', className: 'source-panel card' },
    h('h2', null, '原文核对'),
    h(Source, { api: view.api, doc: view.doc, clause, shown: () => show(true) }),
    !clause.isolated &&
      h(
        'label',
        null,
        '校正内容',
        h('textarea', {
          'aria-label': '校正内容',
          rows: 3,
          value: text,
          disabled: blocked || !shown,
          autoComplete: 'off',
          onChange: (event: ChangeEvent<HTMLTextAreaElement>) => edit(event.target.value),
        }),
      ),
    dirty &&
      h('p', { id: help, role: 'status', className: 'risk-1' }, '! 保存校正会同时确认本条，请先核对原文。'),
    action.error && failure(action.error, view.refresh),
    h(
      'div',
      { className: 'line' },
      !clause.isolated &&
        h(
          'button',
          {
            disabled: cannotSave,
            'aria-describedby': dirty ? help : undefined,
            onClick: () => save('single'),
          },
          '保存校正',
        ),
      clause.confirmed
        ? h('button', { disabled: blocked || dirty, onClick: () => save('revoke') }, '撤销确认')
        : h('button', { disabled: cannotConfirm, onClick: () => save('single') }, '逐条确认'),
    ),
  )
}
