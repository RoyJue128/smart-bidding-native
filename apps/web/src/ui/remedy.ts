// 页内标记仅用于恢复核对上下文。打开阶段仍须由当前会话取得地址。
// 返回后按新读报告重查问题，绝不根据旧片段复用条目或放行决定。
import { createElement as h } from 'react'

import { type Project, stageLabel } from '../application/projects.ts'
import type { Issue } from '../application/review.ts'
import type { Session } from '../application/session.ts'
import { useAction } from './controls.ts'

/** 读取本页终审片段，非整改入口返回空串。片段本身不能选定目标。 */
export function marker() {
  return new URLSearchParams(location.hash.slice(1)).has('review') ? location.hash : ''
}
/** 输入核实的问题坐标，返回可读位置。段落不显示列，范围提示不补写位置。 */
export function position({ section, row, column }: Issue) {
  const chapter = section ? '章节 ' + section + ' · ' : ''
  if (!row) return chapter + '范围核对'
  return chapter + '第 ' + row + ' 行' + (column ? ' 第 ' + column + ' 列' : '')
}
/** 输入当前项目与会话，返回整改后的复核入口。未重新完成前置时显示服务端拒绝。 */
export function ReturnReview({
  project,
  session,
  hash,
  stage,
}: {
  project: Project
  session: Session
  hash: string
  stage: number
}) {
  const action = useAction()
  function open(destination: number, fragment: string) {
    void action.run(async () =>
      location.assign((await session.projects.enter(project.id, destination)) + fragment),
    )
  }
  return h(
    'div',
    { className: 'notice review-return' },
    h(
      'div',
      { className: 'between' },
      h('strong', null, '终审整改'),
      h('button', { onClick: () => open(stage, ''), disabled: action.busy }, '退出定位，查看当前阶段'),
      h('button', { onClick: () => open(6, hash), disabled: action.busy }, '返回阶段 6 复核'),
    ),
    h('p', null, '修改后请依次完成前置确认和排版，再回到' + stageLabel(6) + '重新终检。'),
    action.error && h('p', { role: 'alert' }, action.error),
  )
}
