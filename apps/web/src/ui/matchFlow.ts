// 统一匹配页面读取、任务续接和栏间刷新。用户操作完成后才重新载入当前项目。
// 不将写入回执当作新匹配结论，不把旧侧栏快照用于确认。
import { useEffect, useRef } from 'react'

import type { Matching, Results } from '../application/matching.ts'
import type { Remedy } from '../application/remedy.ts'
import { useNotice } from './catalog.ts'
import { useRead } from './controls.ts'
import type { DecomposeProps } from './flow.ts'

export type MatchProps = Omit<DecomposeProps, 'api'> & { api: Matching }
export type MatchView = Results &
  Pick<MatchProps, 'api' | 'session'> & {
    remedy?: Remedy
    refresh: () => void
    done: (text: string) => void
  }
export type Panel = { view: MatchView; close: () => void }

/** 输入项目和栏间同步动作，返回当前结果和重读入口。失败可重载，不重复创建任务。 */
export function useResults(props: MatchProps) {
  const { project, api, session } = props
  const read = useRead(project.id + ':' + props.signal, async () => props.via(await api.load(project.id)))
  const [note, notify] = useNotice()
  const finished = useRef<number | undefined>(undefined)
  useEffect(() => {
    if (read.value) props.publish(read.value)
  }, [read.value])
  function refresh() {
    props.refreshJobs()
    read.refresh()
  }
  function done(text: string) {
    notify(text)
    refresh()
  }
  function completed(id: number) {
    if (finished.current === id) return notify('任务已结束，结果仍在同步，请稍后刷新。')
    finished.current = id
    done('重算已结束，正在读取最新匹配结果。')
  }
  return { read, note, completed, actions: { refresh, done, api, session } }
}
