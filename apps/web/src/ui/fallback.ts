// 分别呈现当前成果的兜底范围与任务自身的持久提示。
// 不从队列顺序、离线设置、置信度或进度推定成果来源。
import { createElement as h } from 'react'

import type { Job } from '../application/jobs.ts'

const NOTICE = '部分批次已由本机规则兜底，请重点核对'
const SUFFIX = ' ' + NOTICE
const warning = () => h('span', { 'aria-hidden': true }, '! ')

/** 输入当前成果的核对范围，返回可读提示，不改变审批状态，不抛异常。 */
export function fallbackNotice(scope: string) {
  return h(
    'div',
    { role: 'status', 'aria-label': '本机兜底提示', className: 'fallback-note' },
    h('strong', { className: 'risk-1' }, warning(), h('span', null, NOTICE)),
    h('p', null, scope),
  )
}

function hasNotice(step: string) {
  if (step === NOTICE) return true
  if (!step.endsWith(SUFFIX)) return false
  // 完成回执在非空原步骤后用一个半角空格分隔，不能把正文中的引用当作提示。
  const original = step.slice(0, -SUFFIX.length)
  return original.length > 0 && original === original.trimEnd()
}

/** 输入任务回执，仅突出明确的成功兜底提示，其他步骤原样展示，无异常。 */
export function taskStep(job: Job) {
  if (job.status !== 'succeeded' || !hasNotice(job.step)) return h('span', null, job.step)
  return h(
    'span',
    { role: 'status', 'aria-label': '任务兜底提示', className: 'risk-1' },
    warning(),
    h('span', null, job.step),
  )
}
