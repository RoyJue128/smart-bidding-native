// 项目空间与项目卡片。搜索、筛选和项目数据均来自本组织接口。
// 仅展示已授权状态，不自行推断未评估风险或阶段准入。
import { type ChangeEvent, createElement as h, useEffect, useState } from 'react'

import { countdown, type Filter, type Project, stageLabel, stageState } from '../application/projects.ts'
import type { Review } from '../application/review.ts'
import { type Session } from '../application/session.ts'
import { Archive } from './archive.ts'
import { empty, icon, useRead } from './controls.ts'

const FILTERS = { all: '全部进行中', drafting: '编制中', review: '待终审' }
const BADGES = { drafting: '编制中', review: '待终审', archived: '已归档', abandoned: '已中止' }
const SEARCH_DELAY = 250
const REFRESH_MS = 30_000
const MAX_TITLE = 120
const RISKS = ['✕ 废标风险', '! 待人工确认', '✓ 已满足']

/** 输入项目快照，返回带文字的六段状态及风险统计，无异常。 */
export function progress(project: Project) {
  return h(
    'div',
    { className: 'overview' },
    h(
      'div',
      { className: 'segments', 'aria-label': '六阶段进度', role: 'list' },
      project.states.map((state, index) => {
        const title = stageLabel(index + 1) + ' · ' + stageState(state)
        return h('span', { key: index, role: 'listitem', 'aria-label': title, title, className: state })
      }),
    ),
    h(
      'div',
      { className: 'risks' },
      RISKS.map((label, index) =>
        h(
          'span',
          { key: label, className: project.risks ? 'risk-' + index : '' },
          label,
          ' ',
          project.risks?.[index] ?? '—',
        ),
      ),
      !project.risks && h('small', null, '未评估'),
    ),
  )
}

/** 输入项目快照，按当前时间定时刷新开标提示，返回时间视图，无异常。 */
export function Deadline({ project }: { project: Project }) {
  const [now, tick] = useState(Date.now)
  useEffect(() => {
    if (!project.deadline) return
    const timer = setInterval(() => tick(Date.now()), REFRESH_MS)
    return () => clearInterval(timer)
  }, [project.deadline])
  return h(
    'span',
    {
      className: 'line muted',
      title: project.deadline ? new Date(project.deadline).toLocaleString('zh-CN') : undefined,
    },
    icon('clock'),
    countdown(project.deadline, now),
  )
}

function card(project: Project, api: Review) {
  const state = project.states[project.stage - 1]
  return h(
    'article',
    { key: project.id, className: 'card project-card', 'aria-label': project.title },
    h(
      'a',
      {
        className: 'project',
        href: '/projects/' + project.id,
        'aria-label': project.title,
      },
      h(
        'div',
        { className: 'between' },
        h('small', null, '项目 #' + project.id),
        h(
          'span',
          { className: 'chip' },
          project.status === 'review' && project.states[5] === 'confirmed'
            ? '已定稿 · 未归档'
            : BADGES[project.status],
        ),
      ),
      h('h2', null, project.title),
      h(
        'div',
        { className: 'between' },
        stageLabel(project.stage),
        state && h('span', { className: state }, stageState(state)),
      ),
      progress(project),
      h(
        'div',
        { className: 'between project-foot' },
        h(Deadline, { project }),
        h('strong', { className: 'line' }, '进入项目', icon('right')),
      ),
    ),
    h(Archive, { project, api }),
  )
}

type Props = { review: Review; session: Session; recent: Project[]; open: () => void }
/** 输入项目用例、最近列表和新建操作。返回当前匹配的项目卡，失败允许重读。 */
export function Projects({ review, session, recent, open }: Props) {
  const [keyword, setKeyword] = useState('')
  const [query, search] = useState('')
  const [status, filter] = useState<Filter>('all')
  useEffect(() => {
    const timer = setTimeout(() => search(keyword.trim()), SEARCH_DELAY)
    return () => clearTimeout(timer)
  }, [keyword])
  const all = !query && status === 'all'
  const list = useRead(
    JSON.stringify([query, status]),
    () => session.projects.list(query, status),
    all ? recent : undefined,
  )
  return h(
    'main',
    null,
    h(
      'div',
      { className: 'between title' },
      h('div', null, h('h1', null, '项目空间'), h('p', null, '查看投标进度、开标时间与待核对的风险。')),
      h('button', { className: 'primary', onClick: open }, icon('add'), '新建投标项目'),
    ),
    h(
      'div',
      { className: 'between toolbar' },
      searchBox(keyword, setKeyword),
      h(
        'div',
        { className: 'segment' },
        (Object.keys(FILTERS) as Filter[]).map((key) =>
          h('button', { key, 'aria-pressed': key === status, onClick: () => filter(key) }, FILTERS[key]),
        ),
      ),
      h('button', { onClick: list.refresh }, icon('refresh'), '刷新'),
    ),
    list.render('正在加载项目进度与风险概览…', (rows) =>
      rows.length
        ? h(
            'div',
            { className: 'grid' },
            rows.map((project) => card(project, review)),
          )
        : all
          ? empty('还没有进行中的投标项目', '点击「新建投标项目」上传招标文件，开始拆解与选包。')
          : empty('没有匹配的项目', '请更换关键词或选择「全部进行中」。', 'search'),
    ),
  )
}

function searchBox(keyword: string, setKeyword: (value: string) => void) {
  return h(
    'label',
    { className: 'search' },
    icon('search'),
    h('input', {
      type: 'search',
      'aria-label': '搜索项目名称或编号',
      placeholder: '搜索项目名称 / 编号…',
      maxLength: MAX_TITLE,
      value: keyword,
      onChange: (event: ChangeEvent<HTMLInputElement>) => setKeyword(event.target.value),
    }),
  )
}
