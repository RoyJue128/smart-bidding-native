// 展示锁定的法定骨架、候选子章与实时去重缺口，支持二三级先序编辑。
// 只提交用户核对过的目录，不修改固定章或用本地覆盖率替代后端门禁。
import { createElement as h, useState } from 'react'

import {
  addChild,
  canAdvance,
  type Chapter,
  coveragePreview,
  editable,
  levels,
  move,
  removeBranch,
} from '../application/outline.ts'
import { MODES } from '../application/sections.ts'
import { Modal } from './catalog.ts'
import { empty, icon } from './controls.ts'
import { type Board, fields } from './outlineMapping.ts'
import type { OutlineView } from './writingFlow.ts'
import { Anchor, sources } from './writingSource.ts'
function missingRows(view: OutlineView, missing: Set<string>) {
  const { scores } = view.outline
  return [...missing].map((anchor) =>
    h(
      'div',
      { className: 'line', key: anchor },
      h(
        'span',
        { className: 'risk-1' },
        '! 未映射 · ',
        scores.find((item) => item.anchorId === anchor)?.title ?? anchor,
      ),
      h(Anchor, { view, anchor }),
    ),
  )
}
function overview({ view, nodes }: Board) {
  const { coverage } = view.outline
  const { preview, missing, valid, summary, count } = coveragePreview(view.outline, nodes, !!view.tree)
  return h(
    'div',
    { className: 'coverage card' },
    h(
      'div',
      { className: 'between' },
      h(
        'strong',
        { className: valid ? 'risk-2' : 'risk-1' },
        valid ? '✓ ' : '! ',
        '评分项覆盖率 · ',
        summary,
        '（',
        count,
        '/',
        preview.total,
        '）',
      ),
      h(
        'span',
        null,
        coverage.mandatoryMissing.length
          ? '! 缺失必答章 ' + coverage.mandatoryMissing.length
          : '✓ 必答章节齐全',
      ),
      h('span', null, preview.empty.length ? '! 空标题 ' + preview.empty.length + ' 处' : '✓ 0 处空标题'),
    ),
    !preview.total && h('p', { className: 'risk-1' }, '! 无有效评分来源，请回到招标解读核对。'),
    missingRows(view, missing),
    missing.size > 0 && h('p', null, '请选择对应文字子章，人工勾选未映射的评分项。'),
    preview.empty.map((id) =>
      h(
        'button',
        { key: id, onClick: () => view.select(id) },
        '定位空标题 · 第 ' + (nodes.findIndex((item) => item.id === id) + 1) + ' 项',
      ),
    ),
  )
}
function tree({ view, nodes, row }: Board) {
  const depths = levels(nodes)
  return h(
    'nav',
    { 'aria-label': '大纲目录', className: 'card chapter-tree' },
    h('strong', null, '第六章法定目录 · ' + nodes.length + ' 章'),
    nodes.map((item, index) =>
      h(
        'button',
        {
          key: item.id,
          'aria-label': item.title || '空标题',
          'aria-pressed': item.id === row.id,
          className: 'level-' + depths[index],
          onClick: () => view.select(item.id),
        },
        h('span', null, item.title || '（空标题）'),
        h(
          'small',
          null,
          !item.parent ? '一级锁定 · ' : '',
          item.mandatory ? '必答 · ' : '',
          MODES[item.mode],
          item.scores.length ? ' · 评分 ×' + item.scores.length : '',
        ),
      ),
    ),
  )
}
function Actions({ panel }: { panel: Board }) {
  const { view, row, nodes, change } = panel
  const [deleting, ask] = useState(false)
  function remove() {
    ask(false)
    void view.run(async () => {
      change(removeBranch(nodes, row), true)
      view.select(row.parent)
    })
  }
  function add() {
    void view.run(async () => {
      const id = 'u-' + crypto.randomUUID().replaceAll('-', '')
      change(addChild(nodes, row, id))
      view.select(id)
    })
  }
  const shift = (delta: 1 | -1) => void view.run(async () => change(move(nodes, row, delta)))
  const locked = !editable(row)
  return h(
    'div',
    { className: 'line' },
    h(
      'button',
      { onClick: add, disabled: levels(nodes)[nodes.indexOf(row)] === 3 },
      icon('add'),
      '添加章节',
    ),
    h('button', { onClick: () => shift(-1), disabled: locked }, '上移'),
    h('button', { onClick: () => shift(1), disabled: locked }, '下移'),
    h('button', { disabled: locked, onClick: () => ask(true) }, '删除章节'),
    deleting &&
      h(
        Modal,
        { name: '删除章节', close: () => ask(false) },
        h('p', null, '将移除「', row.title || '空标题', '」及其子章和映射。保存后下游内容需重新核对。'),
        h(
          'footer',
          null,
          h('button', { onClick: () => ask(false) }, '取消'),
          h('button', { onClick: remove, className: 'primary' }, '确认删除'),
        ),
      ),
  )
}

function Conflict({ view }: { view: OutlineView }) {
  const [discard, ask] = useState(false)
  const draft = view.tree
  if (!draft) return null
  return h(
    'section',
    { className: 'notice', role: 'alert' },
    h('strong', null, '大纲已更新，未覆盖本地修改。请对照新版重新编辑。'),
    draft.package === view.outline.package &&
      h(
        'div',
        { className: 'comparison' },
        [draft.nodes, view.outline.nodes].map((rows, index) =>
          h(
            'div',
            { key: index },
            h('strong', null, index ? '当前目录' : '本地修改'),
            rows.map((item) =>
              h(
                'p',
                { key: item.id },
                item.title,
                ' · ',
                item.scores.join('、'),
                ' · 材料 ',
                item.assets.map((source) => source.id).join('、'),
              ),
            ),
          ),
        ),
      ),
    h('button', { onClick: () => ask(true) }, '使用最新大纲'),
    discard &&
      h(
        Modal,
        { name: '放弃本地大纲', close: () => ask(false) },
        h('p', null, '放弃本页未保存的目录改动？'),
        h(
          'footer',
          null,
          h('button', { onClick: () => ask(false) }, '取消'),
          h('button', { onClick: () => view.setTree(undefined) }, '确认放弃'),
        ),
      ),
  )
}

function toolbar({ view, nodes }: Board) {
  const { outline, tree } = view
  const save = () =>
    view.submit(
      () => view.api.update(outline, nodes, !!tree?.deleted),
      '已保存大纲，请核对最新覆盖率。',
      () => view.setTree(undefined),
    )
  return h(
    'div',
    { className: 'line toolbar' },
    h(
      'span',
      { className: 'muted' },
      tree
        ? '保存后重新核对覆盖率及下游内容'
        : outline.status === 'confirmed'
          ? '✓ 已确认大纲'
          : '候选目录 · 待人工核对',
    ),
    h('button', { onClick: save, disabled: !tree }, '保存大纲'),
    h(
      'button',
      { className: 'primary', disabled: !!tree || !canAdvance(outline), onClick: view.advance },
      '确认大纲，进入内容填充',
    ),
  )
}
/** 输入阶段三快照，返回空态、重建或编辑器。冲突保留本地目录并禁止静默合并。 */
export function OutlinePanel({ view }: { view: OutlineView }) {
  const { outline, tree: local } = view
  if (local && (local.package !== outline.package || local.revision !== outline.revision))
    return h(Conflict, { view })
  if (outline.status === 'processing') return null
  if (['empty', 'stale'].includes(outline.status)) return start(view)
  const nodes = local?.nodes ?? outline.nodes
  const row = nodes.find((item) => item.id === (view.selected || view.remedy?.issue.section)) ?? nodes[0]
  if (!row) return empty('暂无有效目录', '请检查第六章法定来源。')
  function change(next: Chapter[], deleted = false) {
    view.setTree({
      revision: outline.revision,
      package: outline.package,
      nodes: next,
      deleted: deleted || !!local?.deleted,
    })
  }
  const panel = { view, row, nodes, change }
  return h(
    'div',
    null,
    toolbar(panel),
    overview(panel),
    h(
      'div',
      { className: 'author-grid' },
      tree(panel),
      h(
        'section',
        { className: 'card chapter-body', 'aria-label': '章节编辑与评分项映射' },
        h('h2', null, '章节编辑与评分项映射'),
        h(Actions, { panel }),
        fields(panel),
        h('strong', null, '本章依据'),
        sources(view, row, nodes),
      ),
    ),
  )
}

function start(view: OutlineView) {
  const { outline } = view
  return h(
    'div',
    { className: 'start-tender' },
    empty(
      outline.status === 'stale' ? '依据已变化，请重新生成大纲' : '尚未生成大纲',
      '将按第六章法定目录规划子章。缺少目录或评分项时请返回阶段 1 核对。',
    ),
    h(
      'button',
      {
        className: 'primary',
        onClick: () => view.submit(() => view.api.plan(outline), '已提交大纲任务。'),
      },
      '生成大纲',
    ),
  )
}
