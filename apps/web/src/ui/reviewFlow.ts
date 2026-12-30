// 每次重读以当前项目和扫描回执替换整份报告，失效或请求失败后不保留放行入口。
// 仅在明确点击后下载已验收成品，不将文件、理由或身份写入页面地址或持久缓存。
import { useEffect, useRef } from 'react'

import type { Format, Report, Review, ReviewSnapshot } from '../application/review.ts'
import { useNotice } from './catalog.ts'
import { useAction, useRead } from './controls.ts'
import type { DecomposeProps } from './flow.ts'

export type ReviewProps = Omit<DecomposeProps, 'api'> & { api: Review }
export type ReviewView = ReviewSnapshot & ReturnType<typeof useReview>['tools']

function save(file: Blob, format: Format) {
  const link = document.createElement('a')
  link.download = '投标文件定稿.' + format
  link.href = URL.createObjectURL(file)
  try {
    link.click()
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }
}
/** 输入本项目、任务及会话用例，返回阶段六读取状态与人工动作。错版后只能刷新，拒绝自动重提。 */
export function useReview(props: ReviewProps) {
  const { project, api, session } = props
  const [note, notify] = useNotice()
  const action = useAction()
  const ended = useRef<number | null>(null)
  const prior = useRef<Report | undefined>(undefined)
  const visible = useRef<Report | undefined>(undefined)
  const read = useRead(project.id + ':' + props.signal, () => api.load(project.id, prior.current))
  useEffect(() => {
    if (!read.value) return
    prior.current = visible.current = read.value.report
    props.publish(read.value)
    return () => {
      visible.current = undefined
    }
  }, [read.value])
  function refresh() {
    action.dismiss()
    props.refreshJobs()
    read.refresh()
  }
  function completed(id: number) {
    if (ended.current === id) return notify('结果仍在同步，请稍后刷新终审。')
    ended.current = id
    refresh()
  }
  function submit(change: () => Promise<unknown>, copy: string) {
    void action.run(async () => {
      await change()
      notify(copy)
      refresh()
    })
  }
  function download(report: Report, format: Format) {
    void action.run(async () => {
      const file = await api.download(report, format)
      if (visible.current !== report) return
      save(file, format)
      notify('成品校验通过，已请求下载定稿。')
    })
  }
  const tools = { api, session, refresh, completed, submit, download, ...action }
  return { read, tools, note }
}
