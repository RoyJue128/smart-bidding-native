// 展示第 0 步进度、空项目补传和单包选择。刷新从项目当前任务恢复。
// 只有成功发布的快照进入逐条复核，重试或取消一律使用任务自身的版本。
import { createElement as h, useEffect, useState } from 'react'

import { type Action, controls, type Job } from '../application/jobs.ts'
import { stageLabel } from '../application/projects.ts'
import type { Session } from '../application/session.ts'
import { empty, failure, icon, useAction, useRead } from './controls.ts'
import { taskStep } from './fallback.ts'
import { type DecomposeProps, useChange, useFlow, type View } from './flow.ts'
import { Interpret } from './interpret.ts'
import { CreateProject } from './tenderForm.ts'

const INTERVAL = 2000
const STATUS = {
  queued: '排队中',
  running: '正在处理',
  succeeded: '已完成',
  failed: '未完成',
  cancelled: '已取消',
}
const KIND: Record<string, string> = {
  review_scan: '核对五类风险并生成终审简报',
  final_export: '复验并发布定稿包',
  layout_render: '整本拼装与格式复验',
  outline_plan: '按法定目录生成大纲',
  chapter_draft: '生成独立章节建议',
  match_recalculate: '按当前资料和规则重新匹配',
  tender_scan: '扫描与识别招标文件',
  tender_package: '按选定标包拆解',
  tender_addendum: '核对补遗差异',
}

function EmptyProject(view: View) {
  const [open, show] = useState(false)
  return h(
    'section',
    { className: 'start-tender', 'aria-label': '第 0 步' },
    empty('尚未上传招标文件', '上传招标文件后，核对标包并拆解为六张底表。', 'document'),
    h('button', { className: 'primary', onClick: () => show(true) }, icon('add'), '补传招标文件'),
    open &&
      h(CreateProject, {
        ...view,
        close: () => show(false),
        done: () => view.done('招标文件已提交，正在解析。'),
      }),
  )
}

function PackageForm(view: View) {
  const { doc, api } = view
  const [choice, choose] = useState('')
  const action = useChange(view)
  function submit() {
    action.change(async () => {
      await api.select(doc, choice)
      return '已确认标包，正在拆解公共条款和本包内容。'
    })
  }
  return h(
    'section',
    { className: 'card sheet package-form' },
    h('h2', null, '选择标包'),
    h('p', null, '一个项目只投一个标包。确认后保留公共条款，其他包段不会进入拆解结果。'),
    h(
      'fieldset',
      { role: 'radiogroup', 'aria-label': '选择标包', disabled: action.busy },
      doc.packages.map((option) =>
        h(
          'label',
          { key: option.ref, className: 'line' },
          h('input', {
            type: 'radio',
            name: 'package',
            value: option.ref,
            checked: choice === option.ref,
            onChange: () => choose(option.ref),
          }),
          option.name,
        ),
      ),
    ),
    action.error && failure(action.error, view.refresh),
    h(
      'button',
      { className: 'primary', onClick: submit, disabled: !choice || action.busy },
      action.busy ? '正在提交…' : '确认选包',
    ),
  )
}

function taskCard(job: Job, change: (type: Action) => void, busy: boolean, kind: Progress['kind']) {
  const allowed = controls(job)
  const retry = ['match_recalculate', 'layout_render', 'review_scan', 'final_export'].includes(job.kind)
  return h(
    'article',
    { className: 'card sheet', 'aria-label': kind + '任务 ' + job.id },
    h(
      'div',
      { className: 'between' },
      h('h2', null, KIND[job.kind]),
      h('strong', null, STATUS[job.status] + ' · ' + job.progress + '%'),
    ),
    h('progress', { value: job.progress, max: 100, 'aria-label': kind + '进度' }),
    h('p', null, taskStep(job)),
    allowed.retry &&
      h(
        'p',
        null,
        retry
          ? kind + '未完成。请重试，旧结果不能用于本次确认。'
          : '解析或 AI 建议未完成。已保存的内容仍保留，请从检查点重试。',
      ),
    !job.current && h('p', null, '输入已变化，请刷新后查看当前任务。'),
    h(
      'div',
      { className: 'line' },
      allowed.cancel && h('button', { onClick: () => change('cancellations'), disabled: busy }, '取消任务'),
      allowed.retry && h('button', { onClick: () => change('retries'), disabled: busy }, '重试任务'),
    ),
  )
}

type Progress = {
  id: number
  kind: '拆解' | '匹配' | '大纲' | '草稿' | '排版' | '终检' | '定稿'
  session: Session
  load: () => Promise<Job>
  refresh: () => void
  completed: (id: number) => void
}

/** 输入由项目与任务绑定的读取器和动作，返回进度与续接入口。失败保留当前任务并显示重试。 */
export function Running(view: Progress) {
  const { id, session, kind } = view
  const read = useRead(String(id), view.load)
  const action = useAction()
  const job = read.value
  useEffect(() => {
    if (!job || action.busy) return
    // 成品发布推进项目版，原输入任务可已非当前。成功信号仅触发重读，是否发布由本版授权回执决定。
    const publishedJob = kind === '定稿' && job.kind === 'final_export' && job.id === id
    if (job.status === 'succeeded' && (job.current || publishedJob)) {
      view.completed(id)
      return
    }
    if (!controls(job).cancel || job.expired) return
    const timer = setTimeout(read.poll, INTERVAL)
    return () => clearTimeout(timer)
  }, [job, action.busy])
  function change(type: Action) {
    if (!job) return
    void action.run(async () => {
      await session.jobs.change(job, type)
      view.refresh()
    })
  }
  return h(
    'section',
    { 'aria-label': kind + '进度' },
    action.error && failure(action.error, view.refresh),
    read.render('正在续接' + kind + '任务…', (value) => taskCard(value, change, action.busy, kind)),
  )
}

function screen(view: View) {
  const { doc } = view
  switch (doc.status) {
    case 'empty':
      return h(EmptyProject, view)
    case 'choose_package':
      return h(PackageForm, view)
    case 'ready':
    case 'review_delta':
      return h(Interpret, view)
    default: {
      const id = doc.job
      return id
        ? h(Running, { ...view, id, key: id, kind: '拆解', load: () => view.api.job(id, doc.id) })
        : failure('未取得当前拆解任务，请重新加载。', view.refresh)
    }
  }
}

/** 输入项目与同步回调，返回拆解及阶段一工作区。读失败提供重新加载，绝不重建项目。 */
export function Decompose(props: DecomposeProps) {
  const { read, note, options } = useFlow(props)
  return h(
    'section',
    { className: 'tender', 'aria-label': '招标文件与解读' },
    note && h('p', { role: 'status', className: 'tender-note' }, note),
    read.render('正在加载标包和拆解底表…', (snapshot) => {
      const available = ['ready', 'review_delta'].includes(snapshot.doc.status)
      return h(
        'div',
        null,
        !available &&
          h(
            'div',
            { className: 'between title' },
            h('h2', null, '第 0 步 · 招标文件拆解'),
            h('button', { onClick: options.refresh }, icon('refresh'), '刷新'),
          ),
        available && snapshot.doc.states[0] === 'locked'
          ? failure(stageLabel(1) + '尚未开放，请刷新并核对前置任务。', options.refresh)
          : screen({ ...snapshot, ...options }),
      )
    }),
  )
}
