// 组织模型与旁路共享版本和串行提交。选择保留在本页，保存成功只以服务回读为准。
// 刷新时保留尚未写入的人工选择，不暴露凭据、服务地址或自由填写型号的入口。
import { createElement as h, useEffect, useState } from 'react'

import { type Engine, type Model, MODELS, type Snapshot } from '../application/engine.ts'
import { isOffline, type Mode } from '../application/session.ts'
import { icon, loading, useAction } from './controls.ts'

export type EngineProps = { engine: Engine; member: string; update: (mode: Mode) => void }
const USAGE = {
  'deepseek-flash': '日常问答、条款提取与快速核对',
  'deepseek-v4-pro': '复杂材料比对、长章节草拟与终审分析',
}
function usePreferences({ engine, member, update }: EngineProps) {
  const [view, setView] = useState<Snapshot>()
  const [pending, choose] = useState<Model>()
  const [notice, report] = useState('')
  const action = useAction()
  function apply(next: Snapshot) {
    setView(next)
    update(next.mode)
  }
  function refresh() {
    report('')
    void action.run(async () => apply(await engine.load(member)))
  }
  useEffect(refresh, [member])
  function save(model?: Model) {
    if (!view || action.error) return
    report('')
    if (model) choose(model)
    const { revision, offline } = view.mode
    void action.run(async () => {
      const next = await engine.save(member, revision, model ? { model } : { offline: !offline })
      apply(next)
      if (model) choose(undefined)
      report(model ? '组织模型已保存。' : '离线偏好已保存。')
    })
  }
  function select(value: Model) {
    choose(value)
    report('')
  }
  return {
    view,
    choice: pending ?? view?.selection.model,
    notice,
    select,
    save,
    refresh,
    busy: action.busy,
    error: action.error,
  }
}
type Preferences = ReturnType<typeof usePreferences>
function modes(mode: Mode, form: Preferences) {
  return h(
    'section',
    { className: 'card sheet' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, 'DeepSeek API'),
      h('span', { className: 'chip' }, isOffline(mode) ? '未启用在线配置' : '已启用在线配置'),
    ),
    h(
      'div',
      { className: 'between' },
      h(
        'div',
        null,
        h('strong', null, '离线演示旁路'),
        h(
          'p',
          null,
          isOffline(mode)
            ? '当前不发起外部模型请求。关闭旁路后，未配置时仍保持离线。'
            : '仅显示配置状态。开启旁路后，本组织将暂停模型请求。',
        ),
      ),
      h(
        'button',
        {
          role: 'switch',
          'aria-label': '离线演示旁路',
          'aria-checked': mode.offline,
          disabled: form.busy || !!form.error,
          onClick: () => form.save(),
        },
        mode.offline ? '已开启' : '已关闭',
      ),
    ),
    h('small', { className: 'line' }, icon('shield'), '仅发送经脱敏的必要片段。模型配置由服务端管理。'),
  )
}
function options(form: Preferences) {
  return h(
    'div',
    { role: 'radiogroup', 'aria-label': '选择组织模型', className: 'model-list' },
    MODELS.map((value) =>
      h(
        'label',
        { key: value, className: 'model-option' },
        h('input', {
          type: 'radio',
          name: 'model',
          'aria-label': value,
          value,
          checked: form.choice === value,
          disabled: form.busy,
          onChange: () => form.select(value),
        }),
        h('span', null, h('strong', null, value), h('small', null, USAGE[value])),
      ),
    ),
  )
}
function modelCard({ selection, mode }: Snapshot, form: Preferences) {
  return h(
    'section',
    { className: 'card sheet', 'aria-label': '组织模型' },
    h(
      'div',
      { className: 'between' },
      h('h2', null, '组织模型'),
      h('span', { className: 'chip' }, selection.source === 'server' ? '服务器默认' : '组织已保存'),
    ),
    h('div', null, '当前生效型号 · ', h('strong', null, selection.model)),
    options(form),
    h(
      'p',
      null,
      isOffline(mode)
        ? '离线时可预选，启用在线配置后生效。'
        : '新请求使用已保存的型号。进行中的请求保持原型号。',
      '切换适用于本组织的七项技能和助手问答，不改变旁路设置。',
    ),
    h(
      'div',
      { className: 'line' },
      h(
        'button',
        {
          className: 'primary',
          disabled: form.busy || !!form.error,
          onClick: () => form.save(form.choice),
        },
        '保存模型',
      ),
      form.choice !== selection.model && h('small', null, '待保存 · ' + form.choice),
    ),
  )
}
function reveal(element: HTMLElement | null) {
  element?.scrollIntoView({ block: 'nearest' })
}
/** 输入当前会话的设置用例与回读回调，返回组织设置卡。读取及写入失败保留刷新入口。 */
export function PreferencesPanel(props: EngineProps) {
  const form = usePreferences(props)
  const { view, error, busy, notice } = form
  return h(
    'div',
    null,
    view && modes(view.mode, form),
    view && modelCard(view, form),
    busy && loading('正在核对组织设置…'),
    error &&
      h(
        'div',
        { role: 'alert', className: 'notice', ref: reveal },
        error,
        h('button', { onClick: form.refresh, disabled: busy }, '刷新设置'),
      ),
    notice && h('p', { role: 'status', ref: reveal }, notice),
  )
}
