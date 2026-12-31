// 统一项目、六表与阶段导航的刷新时机。读取新版本后再同步侧栏和任务。
// 本地只保留板块选择与短时提示，不能以旧回执覆盖当前版本。
import { useEffect, useRef, useState } from 'react'

import { type Clause, clauses, type Interpretation, type Snapshot } from '../application/interpret.ts'
import type { Project } from '../application/projects.ts'
import type { Remedy } from '../application/remedy.ts'
import type { ReviewSnapshot } from '../application/review.ts'
import type { Session } from '../application/session.ts'
import { useNotice } from './catalog.ts'
import { useAction, useRead } from './controls.ts'

export type StageSnapshot = Snapshot | ReviewSnapshot
export type DecomposeProps = {
  via: <T extends Snapshot>(snapshot: T) => Promise<T & { remedy?: Remedy }>
  api: Interpretation
  project: Project
  session: Session
  publish: (value: StageSnapshot) => void
  signal: number
  refreshJobs: () => void
}
export type Focus = { section: string; id?: string }
export type View = Snapshot & {
  api: Interpretation
  session: Session
  refresh: () => void
  done: (text: string) => void
  completed: (id: number) => void
  remedy?: Remedy
  focus: Focus
  select: (value: Focus) => void
}
export type SourceView = Pick<View, 'api' | 'doc'> & { clause: Clause }

/** 输入当前项目及读取端口，返回只在该项目有效的视图。失败后可重读，不安装其他项目的数据。 */
export function useFlow(props: DecomposeProps) {
  const { project, api, session } = props
  const [note, notify] = useNotice()
  const [focus, select] = useState<Focus>()
  const read = useRead(project.id + ':' + props.signal, async () => props.via(await api.load(project.id)))
  useEffect(() => {
    if (read.value) props.publish(read.value)
  }, [read.value])
  const refresh = () => {
    props.refreshJobs()
    read.refresh()
  }
  const done = (text: string) => {
    notify(text)
    refresh()
  }
  const published = useRef<number | undefined>(undefined)
  function completed(id: number) {
    if (published.current === id) {
      notify('任务已结束，项目仍在同步，请稍后刷新。')
      return
    }
    published.current = id
    done('任务已完成，正在刷新项目与底表。')
  }
  const doc = read.value?.doc
  const anchor = read.value?.remedy?.anchor
  const row = doc && anchor ? clauses(doc).find((item) => item.anchorId === anchor) : undefined
  const initial = row ? { section: row.section, id: row.id } : { section: 'sec-01' }
  const options = { api, session, refresh, done, focus: focus ?? initial, select, completed }
  return { read, note, options }
}

/** 输入工作区状态，返回本轮写入方法与忙碌、错误信息。写入拒绝时原位提示并保留输入。 */
export function useChange(view: View) {
  const action = useAction()
  function change(write: () => Promise<string>) {
    void action.run(async () => view.done(await write()))
  }
  return { ...action, change }
}
