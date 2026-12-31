// 成品标书独立于企业静态资料和在编项目。来源、清洗状态与积木块只取服务端返回值。
// 按章预览清洗结果，原文另走授权页图。结果更新后重新读取并跟进索引任务。
import { createElement as h, useState } from 'react'

import {
  type Bid,
  historyMatches,
  historyTotals,
  type Outcome,
  OUTCOMES,
  selectedRow,
  type Source,
  SOURCES,
} from '../application/library.ts'
import {
  choice,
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
import { empty, failure, icon, useAction, useRead } from './controls.ts'
import { Jobs } from './libraryJobs.ts'
import { PreviewDialog } from './ocr.ts'
import { Retrieval } from './retrieval.ts'
import { UploadDialog } from './upload.ts'

type Selected = ShelfProps & { doc: Bid; done: End }
const ORIGINS = { all: '全部来源', ...SOURCES }
const RESULTS = { all: '全部', ...OUTCOMES }

function overview(items: Bid[]) {
  const { total, won, blocks, coverage } = historyTotals(items)
  return totals([
    ['历史投标书总数', total],
    ['已中标', won],
    ['可复用方案积木块', blocks],
    ['防串标清洗覆盖率', coverage],
  ])
}

function cleanliness(doc: Bid) {
  if (doc.clean) return h('span', { className: 'chip risk-2' }, '✓ 已清洗')
  return h('span', { className: 'chip risk-1' }, '! 待清洗 · ' + STATUS[doc.status])
}

function Blocks({ doc, preview }: { doc: Bid; preview: (page: number) => void }) {
  if (!doc.clean) return h('p', { role: 'status' }, '清洗和索引尚未完成，暂不展示或复用方案积木块。')
  return h(
    'section',
    { 'aria-label': '防串标清洗证明' },
    h('strong', null, '防串标清洗证明'),
    h('p', null, '已执行旧甲方、项目编号、报价和日期清洗。复用前仍须核对占位符、无标签名称及别名。'),
    h('h2', null, '方案积木块 · ' + doc.count),
    !doc.count && h('p', null, '此版本暂无可复用片段。'),
    doc.blocks.map((block, index) =>
      h(
        'details',
        { key: index, className: 'snippet' },
        h('summary', null, block.chapter),
        h('p', null, block.text),
        h('button', { onClick: () => preview(block.page) }, '查看原文第 ' + block.page + ' 页'),
      ),
    ),
  )
}

function OutcomeForm({ shelf, doc, done }: Selected) {
  const [value, select] = useState(doc.outcome)
  const action = useAction()
  function save() {
    void action.run(async () => {
      const result = await shelf.catalog.outcome(doc, value)
      done(result.id)
    })
  }
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'between' },
      choice('更新投标结果', OUTCOMES, value, select, action.busy),
      h(
        'button',
        { disabled: action.busy || value === doc.outcome, onClick: save },
        action.busy ? '正在保存…' : '保存投标结果',
      ),
    ),
    action.error && failure(action.error),
  )
}

function Detail(props: Selected) {
  const { doc, done, shelf } = props
  const [page, preview] = useState(0)
  const [deleting, remove] = useState(false)
  const catalog = shelf.catalog
  return h(
    'section',
    { className: 'card sheet catalog-detail', 'aria-label': '历史投标书详情' },
    h(
      'div',
      { className: 'between' },
      h('strong', null, '历史投标书详情'),
      h('small', null, '版本 ' + doc.revision + ' · ' + doc.pages + ' 页'),
    ),
    h('h2', null, doc.title),
    h(
      'small',
      null,
      [SOURCES[doc.source], doc.bidCode, '投标日期 ' + (doc.submittedAt ?? '未提供')]
        .filter(Boolean)
        .join(' · '),
    ),
    h(OutcomeForm, props),
    h('div', null, cleanliness(doc)),
    h(Blocks, { doc, preview }),
    h('button', { onClick: () => preview(1), disabled: !doc.pages }, icon('document'), '查看归档原文预览'),
    h('button', { className: 'plain risk-0', onClick: () => remove(true) }, '删除'),
    page > 0 && h(PreviewDialog, { doc, catalog, kind: 'history', page, close: () => preview(0) }),
    deleting && h(DeleteDialog, { catalog, doc, kind: 'history', close: () => remove(false), done }),
  )
}

function SelectedBid(props: Selected) {
  const { doc, shelf } = props
  const read = useRead([doc.id, doc.revision, doc.status].join(':'), () => shelf.catalog.bid(doc))
  return read.render('正在读取历史投标书详情…', (value) =>
    h(Detail, { ...props, doc: value, key: value.id + ':' + value.revision }),
  )
}

function list(rows: Bid[], active: number, select: (id: number) => void) {
  return table(
    ['投标文件 / 项目编号', '来源', '投标日期', '结果', '清洗状态'],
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
          h('small', null, row.bidCode || '—'),
        ),
        h('td', null, SOURCES[row.source]),
        h('td', null, row.submittedAt ?? '未提供'),
        h('td', null, OUTCOMES[row.outcome]),
        h('td', null, cleanliness(row)),
      ),
    ),
  )
}

function useFilter({ shelf }: ShelfProps) {
  const [source, choose] = useState<Source | 'all'>('all')
  const [outcome, show] = useState<Outcome | 'all'>('all')
  const [query, edit] = useState('')
  const [selected, select] = useState<number | undefined>(() => {
    const id = Number(/^#archive-([1-9][0-9]*)$/.exec(location.hash)?.[1])
    return Number.isSafeInteger(id) ? id : undefined
  })
  const [upload, open] = useState(false)
  const [note, notify] = useNotice()
  function done(id?: number) {
    if (id) {
      choose('all')
      show('all')
      edit('')
    }
    open(false)
    select(id)
    notify(id ? '已提交，请查看清洗和索引进度。' : '历史投标书已删除。')
    shelf.history.refresh()
  }
  return { source, choose, outcome, show, query, edit, selected, select, upload, open, done, note }
}

function collection({ shelf }: ShelfProps, f: ReturnType<typeof useFilter>, items: Bid[]) {
  const rows = items.filter((row) => historyMatches(row, f.source, f.outcome, f.query))
  const doc = selectedRow(rows, f.selected)
  return h(
    'div',
    null,
    overview(items),
    doc?.source === 'system_archive' &&
      location.hash === '#archive-' + doc.id &&
      h('p', { role: 'status', className: 'notice' }, '已定位系统归档。请核对成品信息及清洗状态。'),
    h(Jobs, { shelf, rows: items, refresh: shelf.history.poll }),
    h(
      'div',
      { className: 'line toolbar' },
      searchBox('搜索投标文件名称或项目编号', f.query, f.edit),
      filters('投标结果筛选', RESULTS, f.outcome, f.show),
      choice('来源筛选', ORIGINS, f.source, f.choose),
      h(Retrieval, { kind: 'history', catalog: shelf.catalog, rows: items }),
      h('button', { onClick: shelf.history.refresh }, icon('refresh'), '刷新'),
    ),
    doc
      ? h(
          'div',
          { className: 'catalog-grid' },
          list(rows, doc.id, f.select),
          h(SelectedBid, { doc, shelf, done: f.done }),
        )
      : items.length
        ? empty('没有匹配的投标书', '请调整关键词、投标结果或来源。', 'search')
        : empty(
            '还没有沉淀的历史投标书。',
            '点击「上传历史投标书」导入已投文件，或在项目定稿后归档。',
            'archive',
          ),
  )
}

/** 输入会话与历史库用例，返回成品库。清洗或任务失败保留摘要和恢复入口。 */
export function History({ shelf }: ShelfProps) {
  const f = useFilter({ shelf })
  return h(
    'main',
    { className: 'catalog' },
    heading(
      '历史投标书库',
      '集中管理系统归档与历史上传的成品投标书。清洗旧项目信息后，按章复用方案。',
      '上传历史投标书',
      () => f.open(true),
    ),
    f.note && h('p', { role: 'status' }, f.note),
    shelf.history.render('正在加载历史投标书与清洗状态…', ({ items }) => collection({ shelf }, f, items)),
    f.upload &&
      h(UploadDialog, {
        kind: 'history',
        catalog: shelf.catalog,
        close: () => f.open(false),
        done: f.done,
      }),
  )
}
