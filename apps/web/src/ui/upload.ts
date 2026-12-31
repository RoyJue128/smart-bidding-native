// 两库共用上传对话框。文件只在当前弹窗内持有，关闭后销毁。
// 新版沿用原分类并要求再次核对目标，历史上传不接收归档来源。
import { type ChangeEvent, createElement as h, useState } from 'react'

import {
  type Asset,
  type Catalog,
  CATEGORIES,
  type Category,
  fileHint,
  type Outcome,
  OUTCOMES,
  type Scope,
  type Upload,
} from '../application/library.ts'
import { choice, Modal } from './catalog.ts'
import { failure, useAction } from './controls.ts'

type Props = {
  catalog: Catalog
  kind: Scope
  category?: Category
  target?: Asset
  done: (id: number, category: Category) => void
  close: () => void
}
function useDraft({ kind, target, category }: Props) {
  const [file, pick] = useState<File>()
  const [title, rename] = useState(target?.title ?? '')
  const [group, choose] = useState(target?.category ?? category ?? '企业信息与证照')
  const [outcome, select] = useState<Outcome>('submitted')
  const [bidCode, code] = useState('')
  const [submittedAt, date] = useState('')
  function change(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0]
    pick(next)
    if (next && !target && (!title || title === file?.name.replace(/\.[^.]+$/, '')))
      rename(next.name.replace(/\.[^.]+$/, '').slice(0, 120))
  }
  function form(value: File): Upload {
    const info = { file: value, title: title.trim() }
    if (kind === 'history') return { ...info, kind, outcome, bidCode: bidCode.trim(), submittedAt }
    const replace = target && { id: target.id, revision: target.revision }
    return { ...info, kind, category: group, ...(replace ? { replace } : {}) }
  }
  return {
    kind,
    target,
    file,
    title,
    rename,
    group,
    choose,
    outcome,
    select,
    bidCode,
    code,
    submittedAt,
    date,
    change,
    form,
  }
}

function input(name: string, value: string, update: (next: string) => void, type = 'text') {
  return h(
    'label',
    null,
    name,
    h('input', {
      type,
      value,
      maxLength: 120,
      autoComplete: 'off',
      'aria-label': name,
      onChange: (event: ChangeEvent<HTMLInputElement>) => update(event.target.value),
    }),
  )
}

function fields(d: ReturnType<typeof useDraft>, disabled: boolean) {
  const history = d.kind === 'history'
  return h(
    'fieldset',
    { className: 'fields', disabled },
    h(
      'label',
      null,
      '选择文件',
      h('input', {
        type: 'file',
        accept: history ? '.pdf,.docx' : '.pdf,.docx,.png,.jpg,.jpeg',
        onChange: d.change,
      }),
    ),
    h(
      'small',
      null,
      history
        ? 'PDF、DOCX 不超过 50 MB。上传后自动拆解并清洗历史信息。'
        : 'PDF、DOCX 不超过 50 MB，PNG、JPG 不超过 20 MB。文件仅在本机解析。',
    ),
    input(history ? '历史投标文件名称' : '资料名称', d.title, d.rename),
    history
      ? input('历史项目编号', d.bidCode, d.code)
      : h('label', null, '分类', choice('分类', CATEGORIES, d.group, d.choose, !!d.target)),
    history && input('投标日期', d.submittedAt, d.date, 'date'),
    history && h('label', null, '投标结果', choice('投标结果', OUTCOMES, d.outcome, d.select)),
  )
}

function replaceCopy(target: Asset, name: string) {
  return h(
    'div',
    { className: 'notice' },
    h('strong', null, '确认替换「' + target.title + '」的版本 ' + target.revision + '？'),
    h('p', null, '将使用「' + name + '」重新解析，旧版将停止参与检索。请复核新版后再引用。'),
  )
}

function labels(props: Props, confirm: boolean) {
  const name = props.target ? '上传新版本' : props.kind === 'history' ? '上传历史投标书' : '上传企业资料'
  const label = props.target ? (confirm ? '确认替换' : '下一步') : '确认上传'
  return { name, label }
}

function useUpload(props: Props) {
  const { target, kind, catalog, done } = props
  const d = useDraft(props)
  const action = useAction()
  const [confirm, check] = useState(false)
  const hint = d.file ? fileHint(d.file, kind) : ''
  const blocked = action.busy || !d.file || !!hint || !d.title.trim()
  function submit() {
    const file = d.file
    if (!file || blocked) return
    if (target && !confirm) return check(true)
    void action.run(async () => {
      const receipt = await catalog.upload(d.form(file), confirm)
      done(receipt.id, d.group)
    })
  }
  const warning = confirm && target && d.file ? replaceCopy(target, d.file.name) : null
  return { action, d, confirm, check, hint, blocked, submit, warning }
}

/** 输入目标库、可选替换对象及回调，返回上传表单。失败保留选择并允许原样重试。 */
export function UploadDialog(props: Props) {
  const { close } = props
  const { action, d, confirm, check, hint, blocked, submit, warning } = useUpload(props)
  const { name, label } = labels(props, confirm)
  return h(
    Modal,
    { name, close, busy: action.busy },
    fields(d, action.busy || confirm),
    hint && failure(hint),
    warning,
    action.error && failure(action.error),
    h(
      'footer',
      null,
      h(
        'button',
        { onClick: confirm ? () => check(false) : close, disabled: action.busy },
        confirm ? '上一步' : '取消',
      ),
      h(
        'button',
        { className: 'primary', disabled: blocked, onClick: submit },
        action.busy ? '正在上传…' : label,
      ),
    ),
  )
}
