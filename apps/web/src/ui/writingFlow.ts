// 共用项目快照、单次写入和冲突恢复。手改只在本页内存中保留，任务与手改分离。
// 不把任何正文写入浏览器持久存储，不把请求成功当成阶段已开放。
import { useEffect, useRef, useState } from 'react'

import type { Chapter, DraftView, Writing, WritingStage } from '../application/outline.ts'
import type { Remedy } from '../application/remedy.ts'
import type { Pending } from '../application/sections.ts'
import { useNotice } from './catalog.ts'
import { useAction, useRead } from './controls.ts'
import type { DecomposeProps } from './flow.ts'

export type WritingProps = Omit<DecomposeProps, 'api'> & { api: Writing; stage: WritingStage }
export type Flow = ReturnType<typeof useWriting>['flow']
export type View = Flow & DraftView & { remedy?: Remedy }
export type OutlineView = Extract<View, { outline: unknown }>
export type BookView = Extract<View, { book: unknown }>
type TreeEdit = { revision: number; package: string; nodes: Chapter[]; deleted: boolean }

function useMemory() {
  const [selected, select] = useState('')
  const [tree, setTree] = useState<TreeEdit>()
  const [edit, setEdit] = useState<Pending>()
  useEffect(() => {
    if (!tree && !edit) return
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault()
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [!!tree, !!edit])
  return { tree, setTree, edit, setEdit, selected, select }
}
/** 输入阶段和受保护端口，返回本页临时编辑与任务动作。错版保留编辑，读取失败只能重读。 */
export function useWriting(props: WritingProps) {
  const { project, api, stage, session } = props
  const read = useRead([project.id, stage, props.signal].join(':'), async () =>
    props.via(await api.load(project.id, stage)),
  )
  const memory = useMemory()
  const action = useAction()
  const [note, notify] = useNotice()
  const ended = useRef<number | null>(null)
  useEffect(() => {
    if (read.value) props.publish(read.value)
  }, [read.value])
  function refresh() {
    action.dismiss()
    props.refreshJobs()
    read.refresh()
  }
  function submit(write: () => Promise<unknown>, message: string, clear?: () => void) {
    void action.run(async () => {
      await write()
      clear?.()
      notify(message)
      refresh()
    })
  }
  function completed(id: number) {
    if (ended.current === id) return notify('结果仍在同步，请稍后刷新。')
    ended.current = id
    notify('任务已完成，正在读取当前项目。')
    refresh()
  }
  function advance() {
    const data = read.value
    if (!data || memory.edit || memory.tree) return
    void action.run(async () => {
      const receipt = await api.advance('outline' in data ? data.outline : data.book)
      location.assign(await session.projects.enter(receipt.id, receipt.stage))
    })
  }
  const flow = { ...memory, ...action, api, session, submit, refresh, completed, advance }
  return { flow, read, note }
}
