// 企业知识库的分类、预警和资料详情。分类与预警筛选互斥，任务独立于筛选。
// 所有写入完成后重新读取列表，当前选中项再按其版本读取详情。
import { createElement as h, useState } from 'react'

import {
  type Asset,
  assetMatches,
  assetTotals,
  CATEGORIES,
  type Category,
  PAGES,
  selectedRow,
  type Warning,
} from '../application/library.ts'
import {
  DeleteDialog,
  type End,
  filters,
  heading,
  searchBox,
  type ShelfProps,
  STATUS,
  table,
  totals,
  useNotice,
} from './catalog.ts'
import { empty, icon, tabs, useRead } from './controls.ts'
import { Jobs } from './libraryJobs.ts'
import { fieldName, PreviewDialog, ReviewDialog } from './ocr.ts'
import { Retrieval } from './retrieval.ts'
import { UploadDialog } from './upload.ts'

const ALERTS = {
  current: '当前分类',
  warnings: '全部预警',
  expired: '已过期',
  expiring: '即将到期',
  missing: '缺页',
  review: '待复核',
}
const WIKI: Record<Category, string> = {
  企业信息与证照: '维护营业执照及企业登记资料，逐项核对编号、发证机构和有效期。',
  资质与检测报告: '上传资质证书和检测报告，核对证书有效期与发证机构。',
  业绩合同: '每份合同单独上传，核对盖章、签订日期和供货范围所在页。',
  供应商与产品参数: '按产品型号整理供应商和技术参数，避免混用不同型号。',
  公共方案与模板: '收录通用技术方案、服务承诺和经复核的公共模板。',
}
const EXPIRY = { expired: '✕ 已过期', expiring: '! 即将到期', valid: '✓ 有效', unknown: '有效期待核对' }
type Selected = ShelfProps & { doc: Asset; done: End }

function alerts(doc: Asset) {
  const expiry = doc.expiry
  const tone = expiry === 'expired' ? 'risk-0' : expiry === 'valid' ? 'risk-2' : 'risk-1'
  return h(
    'div',
    { className: 'badges' },
    expiry && h('span', { className: 'chip ' + tone }, EXPIRY[expiry]),
    doc.missing.length > 0 && h('span', { className: 'chip risk-1' }, '! 缺页'),
    h('span', { className: doc.review ? 'chip risk-1' : 'chip' }, STATUS[doc.status]),
  )
}

function overview(rows: Asset[]) {
  const { total, expiring, expired, pending } = assetTotals(rows)
  return totals([
    ['企业资产总数', total],
    ['即将到期', expiring, 'risk-1'],
    ['已过期', expired, 'risk-0'],
    ['待复核或缺页', pending, 'risk-1'],
  ])
}

function description(doc: Asset) {
  return h(
    'div',
    null,
    h('strong', null, doc.category === '业绩合同' ? '合同关键页完整性核查' : '结构化字段'),
    doc.missing.length > 0 &&
      h(
        'p',
        { className: 'risk-1' },
        '! 缺少' + doc.missing.map((key) => PAGES[key]).join('、') + '，请补齐后上传新版本。',
      ),
    h(
      'dl',
      { className: 'catalog-fields' },
      doc.fields.map((field) =>
        h(
          'div',
          { key: field.name },
          h('dt', null, fieldName(doc, field)),
          h(
            'dd',
            null,
            field.value || '未填写',
            field.warn && doc.review && h('small', { className: 'risk-1' }, ' ! 低置信度 · ' + field.label),
          ),
        ),
      ),
    ),
    !doc.fields.length && h('p', null, '解析完成后将在此显示字段。'),
  )
}

function actions({ shelf, doc, done }: Selected) {
  const catalog = shelf.catalog
  const kind = 'library'
  return {
    preview: (close: () => void) => h(PreviewDialog, { kind, catalog, doc, page: 1, close }),
    review: (close: () => void) => h(ReviewDialog, { catalog, doc, close, done }),
    replace: (close: () => void) => h(UploadDialog, { catalog, kind, target: doc, close, done }),
    remove: (close: () => void) => h(DeleteDialog, { catalog, kind, doc, close, done }),
  }
}

function Detail(props: Selected) {
  const { doc } = props
  const [active, open] = useState<keyof ReturnType<typeof actions>>()
  const review = doc.fields.length > 0 && doc.pages > 0 && ['ready', 'pending_review'].includes(doc.status)
  return h(
    'section',
    { className: 'card sheet catalog-detail', 'aria-label': '资料详情' },
    h(
      'div',
      { className: 'between' },
      h('strong', null, '资料详情'),
      h('small', null, '版本 ' + doc.revision + ' · ' + doc.pages + ' 页'),
    ),
    h('h2', null, doc.title),
    h('small', null, doc.category),
    alerts(doc),
    description(doc),
    doc.review && h('p', null, '复核并建立索引后才会参与检索。'),
    review && h('button', { onClick: () => open('review') }, '双栏复核 OCR 字段'),
    h(
      'button',
      { onClick: () => open('preview'), disabled: !doc.pages },
      icon('document'),
      '查看带水印原件',
    ),
    h(
      'div',
      { className: 'between' },
      h('button', { onClick: () => open('replace') }, '上传新版本'),
      h('button', { className: 'plain risk-0', onClick: () => open('remove') }, '删除'),
    ),
    active && actions(props)[active](() => open(undefined)),
  )
}

function SelectedAsset(props: Selected) {
  const { doc, shelf } = props
  const read = useRead([doc.id, doc.revision, doc.status].join(':'), () => shelf.catalog.asset(doc))
  return read.render('正在读取资料详情…', (value) =>
    h(Detail, { ...props, doc: value, key: value.id + ':' + value.revision }),
  )
}

function list(rows: Asset[], active: number, select: (id: number) => void) {
  return table(
    ['资料名称 / 编号', '分类', '版本', '状态与预警'],
    rows.map((row) =>
      h(
        'tr',
        { key: row.id, 'data-selected': active === row.id },
        h(
          'td',
          null,
          h(
            'button',
            { className: 'plain', onClick: () => select(row.id), 'aria-pressed': active === row.id },
            icon('document'),
            row.title,
          ),
          h('small', null, row.code || '—'),
        ),
        h('td', null, row.category),
        h('td', null, 'v' + row.revision),
        h('td', null, alerts(row)),
      ),
    ),
  )
}

function useFilter({ shelf }: ShelfProps) {
  const [category, choose] = useState<Category>('企业信息与证照')
  const [filter, show] = useState<Warning>('current')
  const [query, edit] = useState('')
  const [selected, select] = useState<number>()
  const [upload, open] = useState(false)
  const [note, notify] = useNotice()
  function chooseCategory(value: Category) {
    choose(value)
    show('current')
    edit('')
    select(undefined)
  }
  function done(id?: number, group?: Category) {
    if (group) chooseCategory(group)
    if (id && !group && (query || filter !== 'current')) {
      const doc = shelf.assets.value?.items.find((row) => row.id === id)
      if (doc) chooseCategory(doc.category)
    }
    open(false)
    select(id)
    notify(id ? '已提交，请查看解析与索引进度。' : '资料已删除。')
    shelf.assets.refresh()
  }
  return { category, chooseCategory, filter, show, query, edit, selected, select, upload, open, done, note }
}

function collection({ shelf }: ShelfProps, f: ReturnType<typeof useFilter>, items: Asset[]) {
  const rows = items.filter((row) => assetMatches(row, f.category, f.filter, f.query))
  const doc = selectedRow(rows, f.selected)
  const filtered = !!f.query || f.filter !== 'current'
  return h(
    'div',
    null,
    overview(items),
    h(Jobs, { shelf, rows: items, refresh: shelf.assets.poll }),
    tabs('资料分类', CATEGORIES, f.category, f.chooseCategory),
    h(
      'p',
      { className: 'wiki' },
      f.filter === 'current' ? WIKI[f.category] : '正在查看所有分类的预警。选择分类可回到分类视图。',
    ),
    h(
      'div',
      { className: 'line toolbar' },
      searchBox('搜索资料名称或编号', f.query, f.edit),
      filters('预警筛选', ALERTS, f.filter, f.show),
      h(Retrieval, { kind: 'library', catalog: shelf.catalog, rows: items }),
      h('button', { onClick: shelf.assets.refresh }, icon('refresh'), '刷新'),
    ),
    doc
      ? h(
          'div',
          { className: 'catalog-grid' },
          list(rows, doc.id, f.select),
          h(SelectedAsset, { doc, shelf, done: f.done }),
        )
      : filtered
        ? empty('没有匹配的资料', '请清空关键词或调整预警筛选。', 'search')
        : empty('当前分类下还没有企业资料。', '点击「上传资料」，支持 PDF、Word 与图片扫描件。', 'library'),
  )
}

/** 输入会话和资料用例，返回带上传、复核和版本化维护的知识库，读取失败原位重试。 */
export function Library({ shelf }: ShelfProps) {
  const f = useFilter({ shelf })
  return h(
    'main',
    { className: 'catalog' },
    heading(
      '企业知识库',
      '扫描件由本机 OCR 识别，原图留在服务器。请对照带水印原件核对字段。',
      '上传资料 / 新版本',
      () => f.open(true),
    ),
    f.note && h('p', { role: 'status' }, f.note),
    shelf.assets.render('正在加载企业资料与预警…', ({ items }) => collection({ shelf }, f, items)),
    f.upload &&
      h(UploadDialog, {
        kind: 'library',
        catalog: shelf.catalog,
        category: f.category,
        close: () => f.open(false),
        done: f.done,
      }),
  )
}
