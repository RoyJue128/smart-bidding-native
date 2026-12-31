// 只跟进当前资料库正在解析或建立索引的任务。刷新从持久化条目恢复。
// 手动操作携带任务版本，不把资料版本当成任务版本，不自己宣布执行成功。
import { createElement as h, useEffect, useRef } from 'react'

import { type Action, controls, type Job } from '../application/jobs.ts'
import type { Original } from '../application/library.ts'
import type { Shelf } from './catalog.ts'
import { failure, useAction, useRead } from './controls.ts'

const INTERVAL = 2000
type Props = { shelf: Shelf; refresh: () => void }
const STATUS = {
  queued: '排队中',
  running: '处理中',
  failed: '失败',
  cancelled: '已取消',
  succeeded: '已完成',
}
const JOB_NAMES: Record<string, string> = {
  asset_parse: '企业资料解析与本机 OCR',
  asset_index: '资料索引',
  history_parse: '历史投标书拆解与清洗',
  history_index: '历史投标书索引',
}

function JobControls({ job, shelf, reload }: { job: Job; shelf: Shelf; reload: () => void }) {
  const action = useAction()
  const allowed = controls(job)
  const change = (type: Action) =>
    void action.run(async () => {
      try {
        await shelf.session.jobs.change(job, type)
      } finally {
        reload()
      }
    })
  return h(
    'div',
    { className: 'line' },
    action.error && failure(action.error),
    allowed.cancel &&
      h('button', { disabled: action.busy, onClick: () => change('cancellations') }, '取消任务'),
    allowed.retry && h('button', { disabled: action.busy, onClick: () => change('retries') }, '重试任务'),
  )
}

function LibraryJob({ id, refresh, shelf }: Props & { id: number }) {
  const read = useRead(String(id), () => shelf.catalog.job(id))
  const job = read.value
  const finished = useRef(false)
  useEffect(() => {
    if (!job) return
    if (job.status === 'succeeded' || !job.current) {
      if (!finished.current) {
        finished.current = true
        refresh()
      }
      return
    }
    if (!controls(job).cancel || job.expired) return
    const timer = setTimeout(read.poll, INTERVAL)
    return () => clearTimeout(timer)
  }, [job])
  return read.render('正在续接任务…', (row) =>
    h(
      'article',
      { 'aria-label': '任务 ' + id, className: 'card catalog-job' },
      h(
        'div',
        { className: 'between' },
        h('strong', null, JOB_NAMES[row.kind] ?? '后台任务', ' #' + id),
        h(
          'span',
          null,
          row.current ? STATUS[row.status] : '输入版本已过期',
          ' · ',
          row.step,
          ' · ',
          row.progress,
          '%',
        ),
      ),
      h('progress', { max: 100, value: row.progress, 'aria-label': '任务进度' }),
      controls(row).retry && h('p', null, '任务未完成，请从检查点重试。'),
      h(JobControls, { job: row, shelf, reload: read.poll }),
    ),
  )
}

/** 输入可见库和已提交任务，返回进度、重试及取消入口。读取异常可重试。 */
export function Jobs({ shelf, rows, refresh }: Props & { rows: Original[] }) {
  const ids = new Set<number>()
  for (const row of rows) {
    if (row.job && (row.status === 'processing' || row.status === 'indexing' || row.status === 'blocked'))
      ids.add(row.job)
  }
  return h(
    'div',
    { className: 'catalog-jobs' },
    Array.from(ids, (id) => h(LibraryJob, { key: id, id, shelf, refresh })),
  )
}
