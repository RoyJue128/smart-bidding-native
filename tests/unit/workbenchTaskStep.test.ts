// 用合成持久任务核对步骤的可访问提示、原文和重试条件。
// 浏览器由 DSH 提供 React。这里仅替代元素工厂，真实布局另在沙箱浏览器验证。
import { equal, rejects } from 'node:assert/strict'
import { createRequire, registerHooks } from 'node:module'
import { test } from 'node:test'

import { controls, createJobs, type Job } from '../../apps/web/src/application/jobs.ts'

const NOTICE = '部分批次已由本机规则兜底，请重点核对'
const STEP = '招标解读待复核 ' + NOTICE
const JOB: Job = {
  id: 31,
  project: 1,
  revision: 4,
  kind: 'tender_package',
  status: 'succeeded',
  progress: 100,
  step: STEP,
  current: true,
  expired: false,
}

function loadStep() {
  const file = '../../apps/web/src/ui/fallback.ts'
  const url = new URL(file, import.meta.url).href
  const element = `export function createElement(tag, props, ...children) {
    return { ...props, text: children.map(child => child.text ?? child).join('') }
  }`
  const hooks = registerHooks({
    resolve(name, context, next) {
      if (name !== 'react' || context.parentURL !== url) return next(name, context)
      return { url: 'data:text/javascript,' + encodeURIComponent(element), shortCircuit: true }
    },
  })
  try {
    const view = createRequire(import.meta.url)(file) as {
      taskStep: (job: Job) => { text: string; role?: string; 'aria-label'?: string; className?: string }
    }
    return view.taskStep
  } finally {
    hooks.deregister()
  }
}

const render = loadStep()
for (const step of [NOTICE, STEP, '补遗范围待核对，含仅本机处理的条款，请逐条人工复核。 ' + NOTICE]) {
  test('成功任务突出显示一次并保留完整步骤 · ' + step, () => {
    const view = render({ ...JOB, step })
    equal(view.role, 'status')
    equal(view['aria-label'], '任务兜底提示')
    equal(view.className, 'risk-1')
    equal(view.text, '! ' + step)
  })
}

test('正常完成、非末尾、缺分隔或缺原步骤均不误标', () => {
  for (const step of [
    '招标解读待复核',
    STEP + '。',
    STEP + ' 已处理',
    STEP + '\n',
    '引用' + NOTICE,
    '完成\t' + NOTICE,
    '完成  ' + NOTICE,
    ' ' + NOTICE,
  ]) {
    const view = render({ ...JOB, step })
    equal(view.role, undefined)
    equal(view.text, step)
  }
})

test('非成功状态即使含完整后缀也只展示原步骤', () => {
  for (const status of ['failed', 'cancelled', 'queued', 'running'] as const) {
    const view = render({ ...JOB, status, progress: 10 })
    equal(view.role, undefined)
    equal(view.text, STEP)
  }
})

test('刷新读回持久提示不发起重试，手动重试只使用当前失败任务的版本', async () => {
  const failed: Job = { ...JOB, status: 'failed', progress: 10, step: '本次处理未完成，请重试。' }
  let current = failed
  let writes = 0
  const jobs = createJobs({
    jobs: async () => [{ ...current }],
    control: async (id, action, write) => {
      writes++
      equal(id, failed.id)
      equal(action, 'retries')
      equal(write.revision, failed.revision)
      current = { ...JOB, revision: write.revision + 1 }
      return { id, revision: current.revision }
    },
  })
  await jobs.list(1)
  equal(writes, 0)
  await jobs.change(failed, 'retries')
  for (let read = 0; read < 2; read++) {
    const [job] = await jobs.list(1)
    if (!job) throw Error('未读到当前任务')
    equal(render(job)['aria-label'], '任务兜底提示')
    equal(controls(job).retry, false)
    await rejects(jobs.change(job, 'retries'), /请刷新/)
  }
  equal(writes, 1)
})
