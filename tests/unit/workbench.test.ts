// 直接验证展示边界及带版本写入的幂等性，样例仅含本地代号。
// 不构造浏览器会话，也不替代服务端阶段授权及跨组织回归。
import { deepStrictEqual, equal, rejects, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { createJobs } from '../../apps/web/src/application/jobs.ts'
import { createProjects } from '../../apps/web/src/application/projects.ts'
import {
  controls,
  countdown,
  isOffline,
  type Job,
  parseRoute,
  type Stage,
  stageLabel,
  STAGES,
  stageState,
} from '../../apps/web/src/domain/viewState.ts'

const NOW = Date.parse('2030-01-01T00:00:00Z')
const JOB: Job = {
  id: 1,
  revision: 2,
  project: 3,
  kind: 'project_init',
  step: '等待处理',
  current: true,
  status: 'running',
  progress: 50,
  expired: false,
}

test('只接受已约定的路由和安全整数项目号，阶段一至六可直达', () => {
  equal(parseRoute('/settings').page, 'settings')
  equal(parseRoute('/projects').page, 'projects')
  deepStrictEqual(parseRoute('/projects/1'), { page: 'workspace', id: 1 })
  for (const number of [1, 6])
    deepStrictEqual(parseRoute('/projects/9007199254740991/stages/' + number), {
      page: 'workspace',
      id: Number.MAX_SAFE_INTEGER,
      stage: number,
    })
  for (const path of [
    '/',
    '/projects/0',
    '/projects/9007199254740992',
    '/projects/1/stages/0',
    '/projects/1/stages/7',
    '/projects/1/other',
    '//example.com',
  ])
    throws(() => parseRoute(path))
})

test('阶段状态仅显示五态快照，不从序号推算权限', () => {
  equal(STAGES.length, 6)
  equal(stageLabel(1), '阶段 1 · 招标解读')
  equal(stageLabel(6), '阶段 6 · 合规审查')
  const states: Stage[] = ['locked', 'not_started', 'in_progress', 'confirmed', 'needs_review']
  deepStrictEqual(states.map(stageState), ['锁定', '未开始', '进行中', '已确认', '待复核'])
})

test('开标时刻按带时区的绝对值比较，空值不显示为已开标', () => {
  equal(countdown(null, NOW), '开标时间待定')
  equal(countdown('2030-01-01T08:00:00+08:00', NOW), '已到开标时间')
  equal(countdown('2029-12-31T23:59:59Z', NOW), '已到开标时间')
  equal(countdown('2030-01-01T00:00:01Z', NOW), '距开标不足 1 分钟')
  equal(countdown('2030-01-01T00:01:00Z', NOW), '距开标 1 分钟')
  equal(countdown('2030-01-02T01:00:00Z', NOW), '距开标 1 天 1 小时')
})

test('连接不可用或手动离线时均明确提示', () => {
  for (const offline of [true, false])
    for (const connected of [true, false]) {
      equal(isOffline({ revision: 0, offline, connected }), !(connected && !offline))
    }
})

test('仅展示当前版本可用的任务操作，过期租约允许断点重试', () => {
  for (const status of ['queued', 'running', 'succeeded', 'cancelled', 'failed'] as const) {
    deepStrictEqual(controls({ ...JOB, status, current: false }), {
      cancel: false,
      retry: false,
    })
    deepStrictEqual(controls({ ...JOB, status }), {
      cancel: ['queued', 'running'].includes(status),
      retry: ['cancelled', 'failed'].includes(status),
    })
  }
  deepStrictEqual(controls({ ...JOB, expired: true }), {
    cancel: true,
    retry: true,
  })
  deepStrictEqual(controls({ ...JOB, status: 'succeeded', expired: true }), {
    cancel: false,
    retry: false,
  })
})

test('同次重试复用原请求号，修改内容换新号，重复提交只发一次', async () => {
  const ids: string[] = []
  const projects = createProjects({
    list: async () => [],
    project: async () => {
      throw new Error('未调用')
    },
    create: async (form) => {
      ids.push(form.requestId)
      if (ids.length === 1) throw new Error('未收到回执')
      return { id: 7, revision: 1, job: 9 }
    },
  })
  await rejects(projects.create(' 示例 ', null))
  const pair = await Promise.all([projects.create('示例', null), projects.create('示例', null)])
  deepStrictEqual(pair, [7, 7])
  equal(ids.length, 2)
  equal(ids[0], ids[1])
  await projects.create('另一项目', null)
  equal(ids.length, 3)
  equal(ids[2] !== ids[0], true)
})

test('刷新按当前项目过滤，取消与重试携带版本，过期任务不提交', async () => {
  const actions: string[] = []
  const jobs = createJobs({
    jobs: async () => [JOB, { ...JOB, id: 4, project: 5 }],
    control: async (id, action, write) => {
      actions.push([id, action, write.revision].join('/'))
      return { id, revision: write.revision + 1 }
    },
  })
  deepStrictEqual(await jobs.list(3), [JOB])
  equal((await jobs.list()).length, 2)
  await jobs.change(JOB, 'cancellations')
  await jobs.change({ ...JOB, status: 'cancelled', revision: 3 }, 'retries')
  await rejects(jobs.change({ ...JOB, current: false }, 'cancellations'))
  await rejects(jobs.change({ ...JOB, status: 'succeeded' }, 'retries'))
  deepStrictEqual(actions, ['1/cancellations/2', '1/retries/3'])
})
