// 左侧原件仅展示授权页图，换页时立即移除上一页。右侧允许逐项校正。
// 输入按对象版本隔离，提交时由服务端重新检查资料版本和完整字段。
import { type ChangeEvent, createElement as h, useState } from 'react'

import {
  type Asset,
  type Catalog,
  type Field,
  FIELDS,
  type Original,
  type Scope,
} from '../application/library.ts'
import { type End, Modal } from './catalog.ts'
import { failure, icon, useAction, useRead } from './controls.ts'

type Frame = { catalog: Catalog; kind: Scope; doc: Original; page: number }
type ViewerProps = Frame & { select: (page: number) => void; shown?: (page: number) => void }
type ReviewProps = { catalog: Catalog; doc: Asset; close: () => void; done: End }

function PageImage({ catalog, kind, doc, page, shown }: ViewerProps) {
  const [broken, setBroken] = useState(false)
  const preview = useRead('original', () => catalog.preview(kind, doc, page))
  function retry() {
    setBroken(false)
    preview.refresh()
  }
  if (broken) return failure('此页未能显示，请重试。', retry)
  return preview.render('正在读取带水印原件…', (value) =>
    h('img', {
      src: 'data:image/png;base64,' + value.imageBase64,
      alt: '带水印原件第 ' + page + ' 页',
      draggable: false,
      onLoad: () => shown?.(page),
      onError: () => setBroken(true),
    }),
  )
}

function Viewer(props: ViewerProps) {
  const { kind, doc, page, select } = props
  return h(
    'section',
    { 'aria-label': '带水印原件', className: 'viewer' },
    h(
      'div',
      { className: 'between' },
      h('button', { onClick: () => select(page - 1), disabled: page <= 1 }, '上一页'),
      h('span', null, '第 ' + page + ' / ' + doc.pages + ' 页'),
      h('button', { onClick: () => select(page + 1), disabled: page >= doc.pages }, '下一页'),
    ),
    h(
      'div',
      { className: 'page-image' },
      h(PageImage, { ...props, key: [kind, doc.id, doc.revision, page].join(':') }),
    ),
    h(
      'small',
      { className: 'line' },
      icon('shield'),
      '账号水印 · 版本 ' + doc.revision + ' · ' + doc.title,
    ),
  )
}

/** 输入授权对象、初始页和关闭动作，返回只读预览。加载或解码失败显示重试。 */
export function PreviewDialog(props: Frame & { close: () => void }) {
  const [page, select] = useState(props.page)
  return h(
    Modal,
    { name: '原文预览', close: props.close, wide: true },
    h(Viewer, { ...props, page, select }),
  )
}

/** 输入资料分类和字段描述，返回面向用户的名称。不存在动态字段或异常。 */
export function fieldName(doc: Asset, field: Field) {
  return doc.category === '业绩合同' && field.name === 'code' ? '合同编号' : FIELDS[field.name]
}

type Entry = {
  title: string
  field: Field
  value: string
  update: (value: string) => void
  select: (page: number) => void
}
function editor({ title, field, value, update, select }: Entry) {
  const large = field.name === 'parameters' || field.name === 'summary'
  const props = {
    'aria-label': title,
    value,
    autoComplete: 'off',
    onChange: (event: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => update(event.target.value),
  }
  return h(
    'div',
    { className: field.warn ? 'ocr-entry low' : 'ocr-entry', key: field.name },
    h(
      'div',
      { className: 'between' },
      h('strong', null, title),
      h(
        'button',
        { className: 'plain', onClick: () => select(field.page) },
        '原件第 ' + field.page + ' 页',
      ),
    ),
    large
      ? h('textarea', { ...props, rows: 5 })
      : h('input', { ...props, placeholder: field.name === 'expires' ? '年-月-日' : '请按原件填写' }),
    h(
      'small',
      { className: field.warn ? 'risk-1' : '' },
      field.warn ? '! 低置信度，请核对 · ' : '识别置信度 ',
      field.label,
    ),
  )
}

function useReview({ catalog, doc, done }: ReviewProps) {
  const [fields, edit] = useState<Record<string, string>>(() =>
    Object.fromEntries(doc.fields.map((item) => [item.name, item.value])),
  )
  const [page, setPage] = useState(1)
  const [loaded, shown] = useState(0)
  const action = useAction()
  function select(next: number) {
    if (next === page) return
    shown(0)
    setPage(next)
  }
  function save() {
    if (loaded !== page) return
    void action.run(async () => {
      const result = await catalog.review(doc, fields, true)
      done(result.id)
    })
  }
  const entries = doc.fields.map((field) =>
    editor({
      field,
      select,
      title: fieldName(doc, field),
      value: fields[field.name] ?? '',
      update: (value) => edit((current) => ({ ...current, [field.name]: value })),
    }),
  )
  return { action, entries, page, select, shown, save, disabled: action.busy || loaded !== page }
}

/** 输入资料快照、目录和完成动作，返回双栏复核框。原件加载失败时禁止提交。 */
export function ReviewDialog(props: ReviewProps) {
  const { doc, close, catalog } = props
  const { action, entries, page, select, shown, save, disabled } = useReview(props)
  return h(
    Modal,
    { name: '复核 OCR 字段', close, busy: action.busy, wide: true },
    h(
      'div',
      { className: 'review-columns' },
      h(Viewer, { catalog, kind: 'library', doc, page, select, shown }),
      h(
        'div',
        null,
        h('strong', null, '逐项核对识别结果'),
        h(
          'p',
          null,
          doc.category === '业绩合同'
            ? '请填写关键页所在的页码，原件缺页时留空。'
            : '黄色字段的置信度低于 85% 或缺少读数，请对照左侧原件校正。',
        ),
        h(
          'div',
          { className: 'ocr-fields', role: 'region', 'aria-label': '识别字段' },
          h('fieldset', { disabled: action.busy }, entries),
        ),
        action.error && failure(action.error),
        h(
          'footer',
          null,
          h(
            'button',
            { className: 'primary', disabled, onClick: save },
            action.busy ? '正在提交…' : '确认核对无误并落库',
          ),
        ),
      ),
    ),
  )
}
