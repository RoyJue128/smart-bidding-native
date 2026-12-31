// 以本包章节树呈现待补充、证据、候选、人工版本与确认状态。
// 固定模板和数字表格仅展示服务端结果，不允许手填单元格或直接替用户承诺。
import { createElement as h, Fragment, useState } from 'react'

import { levels } from '../application/outline.ts'
import { NO_ANCHOR } from '../application/remedy.ts'
import { canFinish, MODES, placeholders, sameBase, type Section } from '../application/sections.ts'
import { empty } from './controls.ts'
import { Drafts, marked } from './drafts.ts'
import { marker, position } from './remedy.ts'
import { type Editor, Recovery, Versions } from './versions.ts'
import type { BookView } from './writingFlow.ts'
import { sources } from './writingSource.ts'

function tree(view: BookView, row?: Section) {
  const depths = levels(view.book.sections)
  return h(
    'nav',
    { className: 'card chapter-tree', 'aria-label': '章节树' },
    h('strong', null, '章节树 · ' + view.book.sections.length + ' 章'),
    view.book.sections.map((item, index) =>
      h(
        'button',
        {
          key: item.id,
          'aria-label': item.title,
          'aria-description': item.fallback ? '本章含本机兜底内容' : undefined,
          'aria-pressed': item.id === row?.id,
          className: 'level-' + depths[index],
          disabled: !!view.edit && item.id !== view.edit.section,
          onClick: () => view.select(item.id),
        },
        h('span', null, item.title),
        item.fallback && h('small', { className: 'risk-1' }, '! 本机兜底'),
        h(
          'small',
          { className: item.confirmed ? 'risk-2' : 'risk-1' },
          item.confirmed ? '✓ 已确认' : '! 待确认',
          ' · v' + item.version,
        ),
        h(
          'small',
          null,
          MODES[item.mode],
          item.placeholders.length ? ' · ' + item.placeholders.length + ' 处待补充' : '',
        ),
      ),
    ),
  )
}
function gaps(view: BookView) {
  const missing = view.book.sections.flatMap((item, index) => {
    const labels =
      view.edit?.section === item.id
        ? placeholders(view.edit.text).map((mark) => mark.label)
        : item.placeholders
    return labels.map((label, position) => ({ item, index, position, label }))
  })
  if (!missing.length) return h('p', null, '当前正文未列出待补充项。')
  function locate(item: Section, position: number) {
    view.select(item.id)
    requestAnimationFrame(() => {
      const target = document.querySelectorAll<HTMLElement>('.chapter-body .gap')[position]
      target?.scrollIntoView({ block: 'center' })
      target?.focus()
    })
  }
  return h(
    'section',
    { className: 'line gaps', 'aria-label': '待补充清单' },
    h('strong', null, '! 待补充清单 · ' + missing.length + ' 处'),
    missing.map(({ item, index, position, label }) =>
      h(
        'button',
        {
          key: item.id + ':' + position,
          onClick: () => locate(item, position),
          disabled: !!view.edit && view.edit.section !== item.id,
        },
        '第 ' + (index + 1) + ' 章 · ' + label,
      ),
    ),
    h('small', null, '待补充项保留至终审。请按依据填写。'),
  )
}
function focusHit(node: HTMLElement | null) {
  node?.scrollIntoView({ block: 'center', inline: 'nearest' })
  node?.focus({ preventScroll: true })
}
function fixedText({ view, row }: Editor) {
  const point = view.remedy
  if (!row.human) return h('p', { className: 'risk-1' }, '! 暂无已核实内容，请回看来源。')
  if (!point?.spot || point.issue.section !== row.id) return h('pre', null, marked(row.human))
  const { before, text, after } = point.spot
  return h(
    'pre',
    null,
    marked(before),
    // 位置名称由可聚焦的组承载，保留原生 mark 标示当前原文。
    h(
      'span',
      {
        role: 'group',
        ref: focusHit,
        tabIndex: -1,
        'aria-label': '终审位置 · ' + position(point.issue),
      },
      h('mark', { className: 'review-location', 'aria-current': 'location' }, text),
    ),
    marked(after),
  )
}
function sourceEntry({ row, view }: Editor) {
  const template = row.mode === 'template'
  const point = view.remedy
  if (point && (!point.spot || point.issue.section !== row.id))
    return h('small', null, '当前章节没有本次问题的精确位置。请按章节依据人工核对。')
  if (template && point && !point.anchor) return h('p', { className: 'risk-1' }, '! ' + NO_ANCHOR)
  function back() {
    void view.run(async () => {
      const path = await view.session.projects.enter(view.project.id, template ? 1 : 2)
      location.assign(path + (point ? marker() : ''))
    })
  }
  return h(
    'div',
    null,
    template && point && h('p', null, '仅可核对本版范本原文。当前没有槽位赋值入口，校正条款不会补填槽位。'),
    h('button', { onClick: back }, template ? '回阶段 1 核对范本' : '回阶段 2 修改源数据'),
  )
}
function Fixed({ row, view }: Editor) {
  const template = row.mode === 'template'
  return h(
    'section',
    { className: 'fixed-copy', 'aria-label': MODES[row.mode] },
    h('strong', null, template ? '官方范本 · 固定内容只读' : '系统生成 · 与阶段 2 数据同源'),
    template && h('p', null, '按范本字段套打 · ', row.fields.join('、') || '未列字段'),
    fixedText({ row, view }),
    row.placeholders.map((label, index) =>
      h('p', { key: index, className: 'risk-1 gap', tabIndex: -1 }, '! ' + label + ' · 请回到来源核对'),
    ),
    sourceEntry({ row, view }),
  )
}
function currentPoint({ view, row }: Editor) {
  const point = view.remedy
  if (!point?.spot || row.id !== point.issue.section || view.edit) return null
  return h(
    'strong',
    { className: 'risk-1' },
    '! 终审整改 · ' + position(point.issue) + ' · ' + point.issue.title,
  )
}
function evidence({ view, row }: Editor) {
  const point = view.remedy
  if (row.mode === 'template' && point?.issue.section === row.id && !point.anchor)
    return h('p', null, NO_ANCHOR)
  return sources(view, row, view.book.sections)
}
function chapterWarnings({ view, row }: Editor) {
  return h(
    Fragment,
    null,
    row.fallback && h('p', { className: 'risk-1' }, '! 本章草稿或扫描提示含本机兜底内容，请对照依据核对。'),
    currentPoint({ view, row }),
    row.hints.map((hint, index) => h('p', { key: index, className: 'risk-1' }, '! 待人工核对 · ', hint)),
  )
}
function Chapter({ view, row }: Editor) {
  const [compare, open] = useState(false)
  const running = view.book.status === 'processing'
  const canConfirm = !view.edit && !running && !row.confirmed && !!row.human.trim()
  const confirm = () =>
    view.submit(() => view.api.confirm(view.book, row), '已确认本章，正在刷新章节状态。')
  return h(
    'section',
    { className: 'card chapter-body', 'aria-label': '章节核对' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, row.title),
      h(
        'small',
        { className: row.confirmed ? 'risk-2' : 'risk-1' },
        row.confirmed ? '✓ 已确认' : '! 待核对',
        ' · v' + row.version,
      ),
    ),
    h(
      'div',
      { className: 'line' },
      row.mode === 'text' &&
        h('button', { onClick: () => open(true), disabled: running || !row.version }, '版本比较'),
      h('button', { disabled: !canConfirm, onClick: confirm }, '确认本章'),
    ),
    h(
      'details',
      null,
      h('summary', null, '查看本章依据 · 法定来源、评分项和材料'),
      evidence({ view, row }),
    ),
    chapterWarnings({ view, row }),
    row.mode === 'text' ? h(Drafts, { view, row }) : h(Fixed, { view, row }),
    compare && h(Versions, { view, row, close: () => open(false) }),
  )
}
function selectChapter({ edit, selected, remedy, book }: BookView) {
  const id = edit?.section ?? (selected || remedy?.issue.section)
  if (id) return book.sections.find((item) => item.id === id)
  if (!remedy) return book.sections[0]
  return undefined
}
/** 输入当前项目和本页编辑，返回章节核对面板。冲突只提供比较与人工恢复。 */
export function Sections({ view }: { view: BookView }) {
  const { book, edit } = view
  const point = view.remedy
  const row = selectChapter(view)
  if (['stale', 'empty'].includes(book.status))
    return empty('当前目录尚不可用', '请回阶段 3 重新核对并确认大纲。')
  if (edit && (!row || !sameBase(edit, book, row) || row.mode !== 'text')) return h(Recovery, { view })
  if (!row && point)
    return h(
      'div',
      { className: 'author-grid' },
      tree(view),
      h(
        'section',
        { 'aria-label': '范围核对', className: 'card chapter-body' },
        h('strong', null, point.issue.title),
        h('p', null, '终审仅提示核对范围，未提供具体章节或行列。请从章节树选择内容，按本版依据逐章核对。'),
      ),
    )
  if (!row) return empty('暂无章节', '请先核对大纲或查看当前任务进度。')
  const confirmed = book.sections.filter((item) => item.confirmed).length
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'between toolbar' },
      h('strong', null, '已确认 ' + confirmed + ' / ' + book.sections.length + ' 章'),
      h(
        'button',
        { className: 'primary', disabled: !!edit || !canFinish(book), onClick: view.advance },
        '确认内容填充，进入格式排版',
      ),
    ),
    h('p', { className: 'book-total' }, '阶段 2 总报价 · ', book.totalWan, ' 万元 · ', book.rmbUpper),
    gaps(view),
    h('div', { className: 'author-grid' }, tree(view, row), h(Chapter, { view, row, key: row.id })),
  )
}
