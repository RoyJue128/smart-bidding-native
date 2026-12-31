// 阶段二工作区按五组核对已发布的当前包。匹配任务与侧栏、助手共用刷新信号。
// 确认只请求后端推进，过期结果不参与判断，不在本地更改阶段。
import { createElement as h, useState } from 'react'

import { citation } from '../application/interpret.ts'
import { type Group, GROUPS, guidance, sourceOf } from '../application/matching.ts'
import { stageLabel, stageState } from '../application/projects.ts'
import { empty, failure, icon, useAction } from './controls.ts'
import { Running } from './decompose.ts'
import { fallbackNotice } from './fallback.ts'
import { badges, MatchDetail } from './matchDetail.ts'
import { type MatchProps, type MatchView, useResults } from './matchFlow.ts'
import { MaterialDialog } from './materials.ts'
import { PriceTrials } from './priceTrials.ts'
import { EDITORS, PriceDialog } from './pricing.ts'
import { packageName } from './tables.ts'

const KEYS = Object.keys(GROUPS) as Group[]
type Tab = { group: Group; id?: string }
type Open = keyof typeof EDITORS | 'materials'
function metrics(view: MatchView) {
  const { totals, performanceScore, deduction } = view.set
  const price = !!view.set.offer.rows.length
  const values = [
    ['有效业绩得分', performanceScore + ' 分'],
    ['扣分', deduction + ' 分'],
    ['总报价', price ? totals.totalWan + ' 万元' : '未填'],
    ['最高投标限价', totals.limitWan ? totals.limitWan + ' 万元' : '待核对'],
    ['零整比', totals.ratio ?? '待核对'],
  ]
  return h(
    'dl',
    { className: 'match-totals' },
    values.map(([name, value]) => h('div', { key: name }, h('dt', null, name), h('dd', null, value))),
  )
}

function groupNav(view: MatchView, tab: Tab, choose: (tab: Tab) => void) {
  return h(
    'nav',
    { 'aria-label': '匹配分组', className: 'match-nav' },
    KEYS.map((group) => {
      const items = view.set.findings.filter((row) => row.group === group)
      const local = items.some((row) => row.fallback)
      return h(
        'button',
        {
          key: group,
          'aria-label': GROUPS[group],
          'aria-description': local ? '含本机兜底建议' : undefined,
          'aria-pressed': tab.group === group,
          onClick: () => choose({ group }),
        },
        GROUPS[group],
        h('small', null, items.length),
        local && h('small', { className: 'risk-1' }, '! 本机兜底'),
      )
    }),
  )
}
function Groups({ view, tab, choose }: { view: MatchView; tab: Tab; choose: (tab: Tab) => void }) {
  const { findings, decisions } = view.set
  const items = findings.filter((item) => item.group === tab.group)
  const active = items.find((row) => row.id === tab.id) ?? items[0]
  return h(
    'div',
    null,
    groupNav(view, tab, choose),
    active
      ? h(
          'div',
          { className: 'match-grid' },
          h(
            'section',
            { 'aria-label': '匹配项', className: 'match-list' },
            items.map((item) => {
              const row = sourceOf(view, item)
              const record = decisions.findLast((entry) => entry.finding === item.id)
              return h(
                'button',
                {
                  key: item.id,
                  'aria-pressed': active === item,
                  onClick: () => choose({ group: item.group, id: item.id }),
                },
                badges(item, record),
                item.fallback && h('small', { className: 'risk-1' }, '! 本机兜底'),
                h('strong', null, item.reason),
                h('small', null, row ? citation(row) : '暂无原文位置'),
              )
            }),
          ),
          h(MatchDetail, { view, item: active, key: active.id }),
        )
      : empty(
          '本组暂无匹配项',
          view.remedy?.group === tab.group
            ? GROUPS[tab.group] +
                '缺少匹配依据，不能据此认定无偏离。本组没有表级确认入口。请核对阶段 1 已确认条款和本阶段所选材料，有新依据时再重新匹配。'
            : '请切换分组，或核对已确认条款和所选材料。',
        ),
    tab.group === 'pricing' && h(PriceTrials, { view }),
  )
}

function Actions({ view }: { view: MatchView }) {
  const [panel, open] = useState<Open>()
  const action = useAction()
  const { api, set, session } = view
  const hint = guidance(set)
  function start() {
    void action.run(async () => {
      await api.recalculate(set)
      view.done('已提交匹配任务，请核对处理进度。')
    })
  }
  function advance() {
    void action.run(async () => {
      const ack = await api.advance(set)
      location.assign(await session.projects.enter(ack.id, ack.stage))
    })
  }
  const close = () => open(undefined)
  return h(
    'div',
    null,
    h(
      'fieldset',
      { disabled: action.busy, className: 'line toolbar' },
      h('button', { onClick: () => open('materials') }, '选择匹配材料'),
      h('button', { onClick: start }, set.status === 'empty' ? '开始匹配' : '重新匹配'),
      h('button', { onClick: () => open('manual') }, EDITORS.manual),
      h('button', { onClick: () => open('sheet') }, EDITORS.sheet),
      h('button', { onClick: view.refresh }, icon('refresh'), '刷新'),
      h(
        'button',
        { className: 'primary', disabled: !!hint, onClick: advance },
        '确认材料匹配，进入大纲生成',
      ),
    ),
    hint && h('p', null, hint),
    action.busy && h('p', { role: 'status' }, '正在复核项目版本…'),
    action.error && failure(action.error, view.refresh),
    panel === 'materials'
      ? h(MaterialDialog, { view, close })
      : panel && h(PriceDialog, { view, mode: panel, close }),
  )
}

function initialTab({ set, remedy }: MatchView): Tab {
  if (remedy?.group) return { group: remedy.group }
  const finding = remedy?.issue.finding
  return set.findings.find((item) => item.id === finding) ?? { group: set.findings[0]?.group ?? 'redlines' }
}
function Board({
  view,
  current,
  choose,
}: {
  view: MatchView
  current: Tab | undefined
  choose: (tab: Tab) => void
}) {
  const { set, doc } = view
  const state = set.states[1]
  const initial = initialTab(view)
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'line interpret-title' },
      h('h2', null, stageLabel(2)),
      state && h('span', { className: 'chip ' + state }, stageState(state)),
      h('span', { className: 'chip' }, packageName(doc)),
      h(
        'small',
        null,
        '项目版本 ' +
          set.revision +
          ' · 规则版本 ' +
          set.ruleVersion +
          ' · 已选 ' +
          set.materials.length +
          ' 份材料',
      ),
    ),
    (set.status === 'ready' || set.status === 'confirmed') &&
      set.findings.some((item) => item.fallback) &&
      fallbackNotice('请逐项核对标有“本机兜底”的匹配建议，风险与评分仍以规则判断为准。'),
    h(Actions, { view }),
    set.status === 'empty'
      ? empty('尚未匹配材料', '先选择已复核材料，或点击「开始匹配」按现有依据核对缺口。', 'document')
      : set.status === 'stale'
        ? h(
            'p',
            { role: 'alert', className: 'notice' },
            '匹配依据已变化，旧结论已停用。请核对材料和报价后重新匹配。',
          )
        : h('div', null, metrics(view), h(Groups, { view, tab: current ?? initial, choose })),
  )
}

/** 输入项目与用例，返回任务续接、匹配详情和报价。过期或加载失败只允许重读，不展示旧证据。 */
export function MatchWorkspace(props: MatchProps) {
  const { read, note, actions, completed } = useResults(props)
  const [current, choose] = useState<Tab>()
  return h(
    'section',
    { className: 'matching', 'aria-label': '材料匹配' },
    note && h('p', { role: 'status', className: 'tender-note' }, note),
    read.render('正在核对材料、报价与规则版本…', (snapshot) => {
      const { job, status } = snapshot.set
      if (status === 'processing' && job)
        return h(Running, {
          ...actions,
          key: job,
          id: job,
          kind: '匹配',
          completed,
          load: () => props.api.job(job, props.project.id),
        })
      return h(Board, { view: { ...snapshot, ...actions }, current, choose, key: snapshot.set.revision })
    }),
  )
}
