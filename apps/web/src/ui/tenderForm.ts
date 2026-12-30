// 新建和空项目补传使用同一主文件入口。选中文件后自动预填标题，保留人工填写值。
// 无文件保留空项目路径，元数据不会在补传前被静默丢弃。
import { type ChangeEvent, createElement as h, useState } from 'react'

import { checkTender, type Interpretation, type Tender } from '../application/interpret.ts'
import type { Session } from '../application/session.ts'
import { Modal } from './catalog.ts'
import { failure, useAction } from './controls.ts'

const MAX_TITLE = 120
type Props = { api: Interpretation; session: Session; close: () => void }
type Attach = Props & { doc: Tender; done: () => void }
type FilePick = { name: string; pick: (value: File | undefined) => void }

/** 输入控件名和选择回调，返回单文件选择器。文件格式错误由调用方展示。 */
export function FileInput({ name, pick }: FilePick) {
  return h(
    'div',
    null,
    h(
      'label',
      null,
      name,
      h('input', {
        type: 'file',
        accept: '.pdf,.docx',
        'aria-label': name,
        onChange: (event: ChangeEvent<HTMLInputElement>) => pick(event.target.files?.[0]),
      }),
    ),
    h('small', null, '仅支持 PDF、DOCX，单个文件不超过 50 MB。'),
  )
}

function input(name: string, value: string, edit: (value: string) => void, type = 'text') {
  return h(
    'label',
    null,
    name,
    h('input', {
      'aria-label': name,
      type,
      value,
      autoComplete: 'off',
      maxLength: MAX_TITLE,
      onChange: (event: ChangeEvent<HTMLInputElement>) => edit(event.target.value),
    }),
  )
}

function useForm(props: Props | Attach) {
  const [title, rename] = useState('')
  const [tenderCode, code] = useState('')
  const [limit, amount] = useState('')
  const [deadline, date] = useState('')
  const [file, select] = useState<File>()
  const action = useAction()
  const attach = 'doc' in props
  const hint = file ? checkTender(file) : ''
  function pick(next: File | undefined) {
    action.dismiss()
    if (!title || title === file?.name.replace(/\.[^.]+$/, ''))
      rename(next?.name.replace(/\.[^.]+$/, '').slice(0, MAX_TITLE) ?? '')
    select(next)
  }
  function submit() {
    void action.run(async () => {
      if ('doc' in props) {
        if (!file) return
        await props.api.attach(props.doc, file, { tenderCode, limit })
        props.done()
        return
      }
      const iso = deadline ? new Date(deadline).toISOString() : ''
      const id = file
        ? (await props.api.create(file, { title, deadline: iso, tenderCode, limit })).id
        : await props.session.projects.create(title, iso || null)
      location.assign('/projects/' + id)
    })
  }
  return {
    action,
    submit,
    attach,
    hint,
    pick,
    file,
    title,
    rename,
    tenderCode,
    code,
    limit,
    amount,
    deadline,
    date,
  }
}

function fields(form: ReturnType<typeof useForm>) {
  return h(
    'fieldset',
    { className: 'fields', disabled: form.action.busy },
    h(FileInput, { name: '招标文件', pick: form.pick }),
    form.hint && failure(form.hint),
    !form.attach && input('项目名称', form.title, form.rename),
    form.file && input('项目编号', form.tenderCode, form.code),
    form.file && input('最高投标限价（万元）', form.limit, form.amount),
    !form.attach && input('开标时间', form.deadline, form.date, 'datetime-local'),
    h(
      'small',
      null,
      form.file || form.attach
        ? '项目编号和限价选填。限价单位为万元，最多两位小数。'
        : '也可只填项目名称，稍后补传招标文件。',
    ),
  )
}

/** 输入已授权会话、拆解用例及可选空项目，返回上传置顶表单。写入异常保留原选择重试。 */
export function CreateProject(props: Props | Attach) {
  const form = useForm(props)
  const { action, attach, file, hint, title } = form
  const disabled = action.busy || !!hint || (!file && (attach || !title.trim()))
  const label = attach ? '上传并开始拆解' : '创建项目'
  return h(
    Modal,
    { name: attach ? '补传招标文件' : '新建投标项目', close: props.close, busy: action.busy },
    fields(form),
    action.error && failure(action.error),
    h(
      'footer',
      null,
      h('button', { onClick: props.close, disabled: action.busy }, '取消'),
      h(
        'button',
        { className: 'primary', disabled, onClick: form.submit },
        action.busy ? '正在提交…' : label,
      ),
    ),
  )
}
