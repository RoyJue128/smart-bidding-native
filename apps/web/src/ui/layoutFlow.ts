// 串联排版写入、回执版次、任务刷新与阶段推进。编辑仅保留在当前页内存。
// 新版或提交失败时隐藏旧证明，用户需刷新核实，不能自动重放到新标包。
import { useEffect, useRef, useState } from 'react'

import { type Config, type Layout, type Origin, type Rendered } from '../application/layout.ts'
import { useNotice } from './catalog.ts'
import { useAction, useRead } from './controls.ts'
import type { DecomposeProps } from './flow.ts'

export type LayoutProps = Omit<DecomposeProps, 'api'> & { api: Layout }
type Pending = { config: Config; revision: number; package: string }
type Receipt = { id: number; revision: number }
export type Tools = ReturnType<typeof useLayout>['tools']

function download(file: Blob) {
  const link = document.createElement('a')
  link.download = '草稿-仅供内部核对.docx'
  link.href = URL.createObjectURL(file)
  try {
    link.click()
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }
}
function useEdition(props: LayoutProps) {
  const { api, project, signal, publish } = props
  const expected = useRef<Receipt | undefined>(undefined)
  const [leaving, depart] = useState(false)
  const ended = useRef<number | null>(null)
  const [note, notify] = useNotice()
  const read = useRead(project.id + ':' + signal, () => {
    const receipt = expected.current
    expected.current = undefined
    return api.load(project.id, receipt).then((value) => props.via(value))
  })
  useEffect(() => {
    if (read.value) publish(read.value)
  }, [read.value])
  function reload(receipt?: Receipt) {
    expected.current = receipt
    props.refreshJobs()
    read.refresh()
  }
  function completed(id: number) {
    if (ended.current === id) return notify('排版结果仍在同步，请稍后刷新。')
    ended.current = id
    notify('排版任务已完成，正在读取本版复验结果。')
    reload()
  }
  async function enter(receipt: Receipt & { stage: 6 }) {
    const target = await props.session.projects.enter(receipt.id, receipt.stage)
    location.assign(target)
    depart(true)
  }
  return { note, notify, read, reload, completed, enter, leaving }
}

/** 输入项目与会话，返回最新排版读取状态、提交和恢复动作。错版保留参数，失败不自动下载或跳转。 */
export function useLayout(props: LayoutProps) {
  const { api, session } = props
  const { note, notify, read, reload, completed, enter, leaving } = useEdition(props)
  const [edit, setEdit] = useState<Pending>()
  const [ignored, hide] = useState<number>()
  const action = useAction()
  function refresh() {
    action.dismiss()
    reload()
  }
  function render(data: Rendered, config: Config, source: Origin) {
    void action.run(async () => {
      const receipt = await api.render(data, config, source)
      setEdit(undefined)
      notify('已提交排版任务，正在核对当前版次。')
      reload(receipt)
    })
  }
  function ignore(data: Rendered) {
    void action.run(async () => {
      hide((await api.ignore(data)).revision)
      notify('已忽略本次建议，排版参数未变。')
    })
  }
  function draft(data: Rendered, config: Config) {
    void action.run(async () => {
      download(await api.draft(data, config, true))
      notify('已请求下载带水印草稿，仅供内部核对。')
    })
  }
  function advance(data: Rendered, config: Config) {
    void action.run(async () => {
      const receipt = await api.advance(data, config)
      await enter(receipt)
    })
  }
  const state = { api, session, edit, setEdit, ignored }
  const tools = {
    ...state,
    render,
    ignore,
    draft,
    advance,
    refresh,
    completed,
    ...action,
  }
  return { tools, read, note, leaving }
}
