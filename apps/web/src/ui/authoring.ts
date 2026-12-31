// 在阶段三和四间共用任务续接与状态展示。只有同版发布后才切换结果。
// 任务进行时保留手改，用户可继续录入，旧候选和确认入口停用。
import { createElement as h } from 'react'

import { stageLabel, stageState } from '../application/projects.ts'
import { failure, icon } from './controls.ts'
import { Running } from './decompose.ts'
import { fallbackNotice } from './fallback.ts'
import { OutlinePanel } from './outline.ts'
import { Sections } from './sections.ts'
import { packageName } from './tables.ts'
import { useWriting, type View, type WritingProps } from './writingFlow.ts'

function activeTask(view: View) {
  const outline = 'outline' in view
  const data = outline ? view.outline : view.book
  if (data.status !== 'processing' || !data.job) return null
  const id = data.job
  return h(Running, {
    ...view,
    key: id,
    id,
    kind: outline ? '大纲' : '草稿',
    load: () => view.api.job(id, data.id, outline ? 'outline_plan' : 'chapter_draft'),
  })
}
function writingNotice(view: View) {
  if ('outline' in view) {
    const { status, fallback } = view.outline
    return (
      fallback &&
      (status === 'ready' || status === 'confirmed') &&
      fallbackNotice('本轮大纲规划含本机兜底建议，请核对目录及评分项映射。')
    )
  }
  const { status, sections } = view.book
  if (status === 'empty' || status === 'stale') return null
  return (
    sections.some((item) => item.fallback) &&
    fallbackNotice('请在章节树中选择标有“本机兜底”的章节，核对草稿和扫描提示。')
  )
}

function screen(view: View) {
  const stage = 'outline' in view ? 3 : 4
  const state = view.project.states[stage - 1]
  return h(
    'div',
    null,
    h(
      'div',
      { className: 'line interpret-title' },
      h('h2', null, stageLabel(stage)),
      state && h('span', { className: 'chip ' + state }, stageState(state)),
      h('span', { className: 'chip' }, packageName(view.doc)),
      h('small', null, '项目版本 ' + view.project.revision + ' · 规则版本 ' + view.set.ruleVersion),
      h(
        'button',
        { className: 'plain', disabled: view.busy, onClick: view.refresh },
        icon('refresh'),
        '刷新成果',
      ),
    ),
    activeTask(view),
    writingNotice(view),
    h(
      'fieldset',
      { disabled: view.busy },
      'outline' in view ? h(OutlinePanel, { view }) : h(Sections, { view }),
    ),
  )
}
/** 输入当前阶段和服务，返回授权结果、已有任务及原位重试。重载不清除未提交内容。 */
export function Authoring(props: WritingProps) {
  const { flow, read, note } = useWriting(props)
  return h(
    'section',
    { className: 'authoring', 'aria-label': props.stage === 3 ? '大纲生成' : '内容填充' },
    (note || flow.busy) &&
      h('p', { className: 'tender-note', role: 'status' }, flow.busy ? '正在提交，请稍候…' : note),
    flow.error && failure(flow.error, flow.refresh),
    (flow.edit || flow.tree) &&
      h(
        'p',
        { className: 'risk-1', role: 'status' },
        '! 本页有未保存的人工修改。刷新成果会保留修改，离开页面前请保存。',
      ),
    read.render('正在核对标包、目录和章节版本…', (data) => screen({ ...data, ...flow })),
  )
}
