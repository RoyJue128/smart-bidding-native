// 项目内共用一条导航栏，文件组只列已授权的产物摘要。
// 仅在服务器允许后进入阶段，不开放本机读写或以本地状态推进流程。
import { type ChangeEvent, createElement as h, type ReactNode, useState } from 'react'

import type { Snapshot } from '../application/interpret.ts'
import type { Rendered } from '../application/layout.ts'
import type { MatchSet } from '../application/matching.ts'
import { type Project, stageLabel, STAGES, stageState } from '../application/projects.ts'
import type { Report, Review } from '../application/review.ts'
import { type Session } from '../application/session.ts'
import { Assistant, type Pane, reviewFlags, summary, useJobs } from './assistant.ts'
import { Authoring } from './authoring.ts'
import { icon, useAction } from './controls.ts'
import type { Chat } from './conversation.ts'
import { Decompose } from './decompose.ts'
import type { DecomposeProps, StageSnapshot } from './flow.ts'
import { LayoutWorkspace } from './layout.ts'
import { MatchWorkspace } from './matching.ts'
import { Deadline } from './projects.ts'
import { marker, ReturnReview } from './remedy.ts'
import { ReviewWorkspace } from './review.ts'

const FILES = ['招标资料', '解析产物', '匹配产物', '大纲产物', '标书章节', '排版产物', '审查与导出']
type Props = { session: Session; project: Project; stage: number }

function switcher(project: Project, recent: Project[]) {
  const items = recent.some((row) => row.id === project.id) ? recent : [project, ...recent]
  return h(
    'div',
    { className: 'switcher' },
    h('div', { className: 'between' }, '当前项目', h('a', { href: '/projects' }, '全部项目')),
    h(
      'select',
      {
        'aria-label': '切换当前投标项目',
        value: project.id,
        onChange: (event: ChangeEvent<HTMLSelectElement>) => {
          const target = items.find((row) => String(row.id) === event.target.value)
          if (target) location.assign('/projects/' + target.id)
        },
      },
      items.map((row) => h('option', { key: row.id, value: row.id }, row.title)),
    ),
  )
}

function stageError(copy: string, dismiss: () => void) {
  return h(
    'div',
    { className: 'notice line', role: 'alert' },
    h('span', null, copy),
    h('button', { className: 'plain', 'aria-label': '关闭阶段提示', onClick: dismiss }, icon('close')),
  )
}

type ProjectFiles =
  | (StageSnapshot & {
      set?: MatchSet
      outline?: { nodes: unknown[] }
      book?: { sections: unknown[] }
      layout?: Rendered
      report?: Report
    })
  | undefined
function layoutSummary(layout?: Rendered): Record<string, string> {
  if (!layout?.pages.length || !layout.proof) return {}
  return { 排版产物: 'A4 预览 · ' + layout.pages.length + ' 页 · 版本 ' + layout.revision }
}
function reviewSummary(report?: Report) {
  if (!report?.review) return {}
  return {
    审查与导出:
      '扫描 #' + report.review + (report.snapshot ? ' · 正式成品 #' + report.snapshot : ' · 尚未发布'),
  }
}
function descriptions(stageOne: ProjectFiles) {
  if (!stageOne) return {}
  const { doc, set } = stageOne
  const copy = layoutSummary(stageOne.layout)
  Object.assign(copy, reviewSummary(stageOne.report))
  if (set && ['ready', 'confirmed'].includes(set.status)) {
    copy['匹配产物'] =
      '匹配核验 ' +
      set.findings.length +
      ' 项 · 已保存报价 ' +
      set.offer.rows.length +
      ' 行 · 版本 ' +
      set.revision
  }
  if (stageOne.outline) copy['大纲产物'] = '大纲 · ' + stageOne.outline.nodes.length + ' 章'
  if (stageOne.book) copy['标书章节'] = '正文与套表 · ' + stageOne.book.sections.length + ' 章'
  if (doc && doc.status !== 'empty') {
    copy['招标资料'] = doc.changes.length
      ? '招标文件与补遗 · 版本 ' + doc.revision
      : '招标文件 · 版本 ' + doc.revision
    if (['ready', 'review_delta'].includes(doc.status))
      copy['解析产物'] = '6 张拆解底表 · 官方范本 ' + doc.tables.templates.length + ' 份'
  }
  return copy
}
function fileGroups(stageOne: ProjectFiles) {
  const copy = descriptions(stageOne)
  return h(
    'section',
    { 'aria-label': '工作文件产物', className: 'tree' },
    h('div', { className: 'between caption' }, '工作文件产物', h('small', null, '7 组')),
    FILES.map((name) =>
      h(
        'details',
        { key: name },
        h('summary', null, icon('folder'), name),
        h('p', null, copy[name] ?? '暂无文件。请先完成对应步骤。'),
      ),
    ),
  )
}

/** 输入项目、当前阶段和可见列表，返回切换器与阶段入口。拒绝或超时原位提示。 */
export function StageNav({
  project,
  session,
  stage,
  recent,
  stageOne,
}: { recent: Project[]; stageOne: StageSnapshot | undefined } & Props) {
  const action = useAction()
  function go(number: number) {
    void action.run(async () => location.assign(await session.projects.enter(project.id, number)))
  }
  return h(
    'div',
    null,
    switcher(project, recent),
    h(
      'div',
      { className: 'between caption' },
      '阶段推进',
      h('small', null, project.states.filter((state) => state === 'confirmed').length + ' / 6'),
    ),
    h(
      'nav',
      { 'aria-label': '阶段推进' },
      project.states.map((state, index) => {
        const number = index + 1
        const label = stageLabel(number)
        return h(
          'button',
          {
            key: label,
            className: 'nav stage ' + state,
            'aria-label': label,
            title: label + ' · ' + stageState(state),
            'aria-current': stage === number ? 'step' : undefined,
            disabled: action.busy,
            onClick: () => go(number),
          },
          h('span', { className: 'number' }, number),
          h('span', { className: 'text' }, STAGES[index]),
          h('small', null, stageState(state)),
        )
      }),
    ),
    action.busy && h('p', { role: 'status' }, '正在核对阶段…'),
    action.error && stageError(action.error, action.dismiss),
    fileGroups(stageOne),
  )
}

type WorkspaceProps = Props &
  Pick<DecomposeProps, 'publish'> & { banner: ReactNode; review: Review; chat: Chat }
/** 输入项目与阶段快照，返回项目首页和单助手。队列断线可刷新，不伪造解锁或成果。 */
export function Workspace(props: WorkspaceProps) {
  const { chat, session, project, stage, banner, review, publish } = props
  const [signal, change] = useState(0)
  const queue = useJobs(session, project.id, () => change((value) => value + 1))
  const [open, toggle] = useState(true)
  const [pane, select] = useState<Pane>('chat')
  const { layout } = review
  const { writing } = layout
  const panel = { chat, open, project, queue, stage, pane, select }
  const close = () => {
    toggle(false)
    document.querySelector<HTMLButtonElement>('.context button[aria-expanded]')?.focus()
  }
  const hash = marker()
  const via = <T extends Snapshot>(snapshot: T) => review.locate(snapshot, stage, hash)
  const common = { project, session, publish, signal, via, refreshJobs: queue.refresh }
  const show = () => {
    toggle(true)
    select('jobs')
  }
  return h(
    'div',
    { className: 'workspace' },
    workspaceHeader(project, stage, open, toggle),
    banner,
    h(
      'div',
      { className: 'split' },
      h(
        'main',
        null,
        h('div', { className: 'between title' }, h('h1', null, project.title), h(Deadline, { project })),
        reviewFlags(project),
        stage !== 6 && hash && h(ReturnReview, { session, project, stage, hash }),
        stage === 1
          ? h(Decompose, { api: writing.matching.tender, ...common })
          : stage === 2
            ? h(MatchWorkspace, { api: writing.matching, ...common })
            : stage === 3 || stage === 4
              ? h(Authoring, { api: writing, stage, ...common })
              : stage === 5
                ? h(LayoutWorkspace, { api: layout, ...common })
                : h(ReviewWorkspace, { api: review, ...common }),
        stage > 5 && summary(queue, show),
      ),
      h(Assistant, { ...panel, close }),
    ),
  )
}

function workspaceHeader(project: Project, stage: number, open: boolean, toggle: (value: boolean) => void) {
  return h(
    'header',
    { className: 'context between' },
    h(
      'div',
      { className: 'crumbs' },
      h('a', { href: '/projects' }, '项目空间'),
      icon('right'),
      h('strong', null, project.title),
      h('span', { className: 'chip' }, stageLabel(stage)),
    ),
    h('button', { 'aria-expanded': open, onClick: () => toggle(!open) }, icon('bot'), 'DeepSeek 助手'),
  )
}
