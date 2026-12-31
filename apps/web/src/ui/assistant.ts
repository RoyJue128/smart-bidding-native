// 单一助手随项目与阶段展示受控对话和真实队列，共用后台任务视图。
// 对话独立于任务操作，不执行来自文件的指令，不模拟模型答复。
import { createElement as h, useEffect, useState } from 'react'

import { type Action, controls, type Job } from '../application/jobs.ts'
import { type Project, stageLabel, stageState } from '../application/projects.ts'
import { type Session } from '../application/session.ts'
import { empty, failure, icon, tabs, useAction, useRead } from './controls.ts'
import { type Chat, Conversation } from './conversation.ts'
import { taskStep } from './fallback.ts'

const STATUS = {
  queued: '排队中',
  running: '进行中',
  failed: '失败',
  cancelled: '已取消',
  succeeded: '已完成',
}
const INTERVAL = 2500
const VIEWS = { chat: '对话', jobs: '任务' }
const JOBS = '正在读取后台任务…'
type Queue = ReturnType<typeof useJobs>

function active(job: Job) {
  return job.current && (job.status === 'queued' || (job.status === 'running' && !job.expired))
}

/** 输入会话与可选项目号，返回自动续读的任务快照和操作。网络失败保留重读入口。 */
export function useJobs(session: Session, project?: number, changed?: () => void) {
  const read = useRead('queue-' + project, () => session.jobs.list(project))
  const { busy, error, run } = useAction()
  const [notice, report] = useState('')
  useEffect(() => {
    if (busy || !read.value?.some(active)) return
    const timer = setTimeout(read.poll, INTERVAL)
    return () => clearTimeout(timer)
  }, [read.value, busy])
  function change(job: Job, action: Action) {
    report('')
    void run(async () => {
      try {
        await session.jobs.change(job, action)
        changed?.()
        report(action === 'retries' ? '已提交断点重试。' : '任务已取消。')
      } finally {
        read.refresh()
      }
    })
  }
  return { ...read, busy, error, notice, change }
}

function jobState(job: Job) {
  if (!job.current) return '输入版本已过期'
  if (job.status === 'running' && job.expired) return '任务已中断，可断点重试'
  return STATUS[job.status]
}

const TASK_NAMES: Record<string, string> = {
  review_scan: '五类合规终检',
  final_export: '生成正式定稿包',
  layout_render: '整本拼装与格式复验',
  outline_plan: '规划大纲与评分项映射',
  chapter_draft: '生成章节候选草稿',
  project_init: '项目初始化',
  match_recalculate: '材料匹配与报价核算',
  tender_scan: '招标文件识别',
  tender_package: '标包拆解',
  tender_addendum: '补遗增量核对',
}
function jobCard(job: Job, queue: Queue) {
  const allowed = controls(job)
  const title = TASK_NAMES[job.kind] ?? '后台任务'
  return h(
    'article',
    { key: job.id, className: 'job card', 'aria-label': '任务 ' + job.id },
    h(
      'div',
      { className: 'between' },
      h('strong', null, title + ' #' + job.id),
      h('span', { className: 'chip' }, jobState(job)),
    ),
    h('p', null, job.project ? '项目 #' + job.project + ' · ' : null, '版本 ' + job.revision),
    h('div', { className: 'between' }, taskStep(job), h('strong', null, job.progress + '%')),
    h('progress', { value: job.progress, max: 100, 'aria-label': '任务 ' + job.id + ' 进度' }),
    job.status === 'failed' &&
      h('p', null, job.current ? '任务未完成，请从检查点重试。' : '请按最新项目版本重新发起。'),
    h(
      'div',
      { className: 'line' },
      allowed.cancel &&
        h(
          'button',
          { disabled: queue.busy, onClick: () => queue.change(job, 'cancellations') },
          '取消任务',
        ),
      allowed.retry &&
        h('button', { disabled: queue.busy, onClick: () => queue.change(job, 'retries') }, '重试任务'),
    ),
  )
}

/** 输入队列视图，返回可刷新任务列表。过期版本无操作，写入失败提示重读。 */
export function Tasks({ queue }: { queue: Queue }) {
  return h(
    'section',
    { 'aria-label': '任务列表' },
    h(
      'div',
      { className: 'between toolbar' },
      h('strong', null, '后台任务'),
      h('button', { onClick: queue.refresh, disabled: queue.busy }, icon('refresh'), '刷新'),
    ),
    queue.error && failure(queue.error, queue.refresh),
    (queue.busy || queue.notice) &&
      h('p', { role: 'status' }, queue.busy ? '正在提交任务操作…' : queue.notice),
    queue.render(JOBS, (rows) =>
      rows.length
        ? rows.map((job) => jobCard(job, queue))
        : empty('暂无后台任务', '新建项目后可在这里查看进度。', 'clock'),
    ),
  )
}

/** 输入项目队列与打开操作，返回工作区进度摘要。失败可重读，无业务异常。 */
export function summary(queue: Queue, show: () => void) {
  return queue.render(JOBS, (rows) => {
    const job = rows.find(active) ?? rows[0]
    if (!job) return empty('暂无项目任务', '请在助手的「任务」页签刷新。', 'clock')
    return h(
      'section',
      { className: 'card summary' },
      h(
        'div',
        { className: 'between' },
        h('h2', null, '项目任务'),
        h('button', { onClick: show }, '查看任务', icon('right')),
      ),
      h(
        'div',
        { className: 'between' },
        taskStep(job),
        h('strong', null, jobState(job) + ' · ' + job.progress + '%'),
      ),
      h('progress', { 'aria-label': '项目任务进度', value: job.progress, max: 100 }),
    )
  })
}

export type Pane = keyof typeof VIEWS
type Props = {
  chat: Chat
  open: boolean
  project: Project
  stage: number
  queue: Queue
  pane: Pane
  select: (pane: Pane) => void
  close: () => void
}
const TIPS: Record<number, string> = {
  6: '请逐项核对废标风险和前序遗留项。豁免、定稿和归档须由你在主区确认。',
  5: '请核对签章位、实际用字和扫描附件。参数改变后须重新排版，正文零字变更且检查通过才能确认。',
  1: '拆解建议随条款展示，请对照原文人工确认。',
  3: '请核对法定目录与每项评分依据。候选映射须人工确认，缺项可在大纲中定位。',
  4: '草稿仅供参考。试运行期限等依据有冲突时，请人工核对再选择，不能自动承诺更严条件。',
  2: '核对原文和材料后再处理缺口。AI 建议不改变规则判断和报价。',
}
/** 输入服务器阶段状态，返回待复核提示。此处没有导航权限或操作入口。 */
export function reviewFlags(project: Project) {
  const pending = project.states.flatMap((state, index) => (state === 'needs_review' ? [index + 1] : []))
  if (!pending.length) return null
  return h(
    'div',
    { className: 'review-flags', role: 'group', 'aria-label': '阶段待复核' },
    pending.map((stage) => h('span', { key: stage }, '! ' + stageLabel(stage) + ' · 待复核')),
    h('small', null, '请按顺序完成前置确认。'),
  )
}
function ReviewHelp() {
  const [answer, display] = useState('')
  function open() {
    const brief = document.getElementById('review-brief')
    if (brief) brief.focus()
    display(brief ? '已定位本轮扫描简报，请以当前统计和原文为准。' : '请先完成终检，再查看本轮简报。')
  }
  return h(
    'div',
    { className: 'review-help' },
    h('button', { onClick: open }, '查看本轮简报'),
    h(
      'button',
      {
        onClick: () =>
          display('请在终审问题中选择未处理项，打开位置整改。修改后依次确认并重扫，旧豁免不能沿用。'),
      },
      '如何处理受阻项？',
    ),
    h(
      'button',
      {
        onClick: () =>
          display('请在正式成品区下载已发布格式。线下投标后再手动选择已投归档，草稿不可交标。'),
      },
      '定稿后如何归档？',
    ),
    answer && h('p', { role: 'status', className: 'bubble' }, answer),
  )
}
function intro({ stage, project, select }: Props) {
  const state = project.states[stage - 1]
  return h(
    'div',
    { className: 'chat-intro' },
    h('div', { className: 'line' }, icon('bot'), h('strong', null, stageLabel(stage))),
    h(
      'div',
      { className: 'bubble' },
      state && stageState(state),
      ' · ' + (TIPS[stage] ?? '请在主区核对当前阶段。'),
    ),
    reviewFlags(project),
    stage === 6 && h(ReviewHelp),
    h('button', { onClick: () => select('jobs') }, '查看项目任务', icon('right')),
  )
}

/** 输入所在项目、阶段、当前页签和队列，返回唯一助手面板，面板切换无业务异常。 */
export function Assistant(props: Props) {
  return h(
    'aside',
    { hidden: !props.open, className: 'assistant', 'aria-label': 'DeepSeek 助手' },
    h(
      'div',
      { className: 'between assistant-head' },
      h('h2', { className: 'line' }, icon('bot'), 'DeepSeek 助手'),
      h('button', { className: 'plain', 'aria-label': '收起助手', onClick: props.close }, icon('close')),
    ),
    tabs('助手视图', VIEWS, props.pane, props.select),
    h(
      'div',
      { role: 'tabpanel', 'aria-label': '对话', hidden: props.pane !== 'chat' },
      h(Conversation, {
        key: [
          props.chat.member,
          props.project.id,
          props.project.revision,
          props.stage,
          props.chat.offline,
          props.project.states.join('.'),
        ].join('/'),
        ...props.chat,
        visible: props.open && props.pane === 'chat',
        target: { id: props.project.id, revision: props.project.revision, stage: props.stage },
        intro: intro(props),
      }),
    ),
    props.pane === 'jobs' &&
      h('div', { role: 'tabpanel', 'aria-label': '任务' }, h(Tasks, { queue: props.queue })),
  )
}
