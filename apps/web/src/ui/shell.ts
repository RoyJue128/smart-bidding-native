// 统一侧栏、会话提示和工作台页面容器。由真实 DSH 根槽渲染。
// 不处理账号凭据，不用地址参数构造身份，刷新时重新核对权限与版本。
import { createElement as h, useEffect, useLayoutEffect, useState } from 'react'

import type { AssistantApi } from '../application/assistant.ts'
import type { Review } from '../application/review.ts'
import { isOffline, type Session, type Snapshot } from '../application/session.ts'
import { type ShelfProps, useShelf } from './catalog.ts'
import { failure, type Icon, icon, useAction, useRead } from './controls.ts'
import type { StageSnapshot as StageOne } from './flow.ts'
import { History } from './history.ts'
import { announce, observeIdentity } from './identity.ts'
import { Library } from './library.ts'
import { Projects } from './projects.ts'
import { Settings } from './settings.ts'
import { CreateProject } from './tenderForm.ts'
import { applyTheme, readTheme, type Theme, THEMES, welcome } from './theme.ts'
import { trackViewport } from './viewport.ts'
import { StageNav, Workspace } from './workspace.ts'

const NARROW = '(max-width: 1280px)'
const RECENT_LIMIT = 6
const TOAST_MS = 3500
type Props = { session: Session; data: Snapshot }
type Rail = Props &
  ShelfProps & { stageOne: StageOne | undefined; collapsed: boolean; toggle: () => void; open: () => void }

function link(name: string, image: Icon, path?: string, selected = false, count?: number) {
  const props = { className: 'nav', title: path ? name : name + ' · 暂未开放', 'aria-label': name }
  const content = [
    icon(image),
    h('span', { className: 'text' }, name),
    count !== undefined && h('small', { className: count > 0 ? 'attention' : '' }, count),
  ]
  return path
    ? h('a', { ...props, 'aria-current': selected ? 'page' : undefined, href: path }, ...content)
    : h('button', { ...props, disabled: true }, ...content)
}

function ThemePicker({ collapsed }: { collapsed: boolean }) {
  const [mode, setMode] = useState(readTheme)
  const choose = (next: Theme) => setMode(applyTheme(next))
  const keys = Object.keys(THEMES) as Theme[]
  const next = keys[(keys.indexOf(mode) + 1) % keys.length] ?? 'system'
  if (collapsed)
    return h(
      'button',
      {
        className: 'nav',
        title: '切换为' + THEMES[next] + '主题',
        'aria-label': '切换为' + THEMES[next] + '主题',
        onClick: () => choose(next),
      },
      icon('theme'),
    )
  return h(
    'div',
    { className: 'segment', role: 'group', 'aria-label': '主题' },
    keys.map((key) =>
      h('button', { key, 'aria-pressed': key === mode, onClick: () => choose(key) }, THEMES[key]),
    ),
  )
}

function Footer({ session, data, collapsed }: Rail) {
  const action = useAction()
  const leave = () =>
    void action.run(async () => {
      await session.logout(data.member)
      announce()
      location.replace('/login')
    })
  return h(
    'footer',
    null,
    h(ThemePicker, { collapsed }),
    link('系统设置', 'settings', '/settings', data.route.page === 'settings'),
    h(
      'div',
      { className: 'between member', title: data.member.alias },
      h(
        'div',
        { className: 'text' },
        h('strong', null, '● ', data.member.alias),
        h('small', null, location.protocol === 'https:' ? 'HTTPS · 内部共用' : '本机 · 内部共用'),
      ),
      h(
        'button',
        {
          className: 'plain',
          title: '退出登录',
          'aria-label': '退出登录',
          disabled: action.busy,
          onClick: leave,
        },
        icon('exit'),
      ),
    ),
    action.error && failure(action.error),
  )
}

function Recent({ data, open, collapsed }: Rail) {
  return h(
    'div',
    null,
    !collapsed && h('div', { className: 'caption' }, '最近项目'),
    data.recent.slice(0, RECENT_LIMIT).map((project, index) =>
      h(
        'a',
        {
          key: project.id,
          href: '/projects/' + project.id,
          className: 'nav recent',
          title: project.title,
          'aria-label': project.title,
        },
        collapsed ? 'P' + (index + 1) : icon('document'),
        h('span', { className: 'text' }, project.title),
      ),
    ),
    h(
      'button',
      { className: 'nav', onClick: open, title: '快捷新建', 'aria-label': '快捷新建' },
      icon('add'),
      h('span', { className: 'text' }, '新建投标项目'),
    ),
  )
}

function current(data: Snapshot) {
  return data.route.page === 'workspace' ? (data.route.stage ?? data.project?.stage ?? 1) : 1
}

function navigation(props: Rail) {
  const { data } = props
  return h(
    'nav',
    { 'aria-label': '工作台' },
    h('div', { className: 'caption' }, '工作台'),
    link(
      '项目空间',
      'folder',
      '/projects',
      ['projects', 'workspace'].includes(data.route.page),
      data.recent.length,
    ),
    link(
      '企业知识库',
      'library',
      '/kb',
      data.route.page === 'library',
      props.shelf.assets.value?.stats.warnings,
    ),
    link(
      '历史投标书库',
      'archive',
      '/history-bids',
      data.route.page === 'history',
      props.shelf.history.value?.stats.total,
    ),
  )
}

function Sidebar(props: Rail) {
  const { data, session, collapsed, toggle } = props
  const label = collapsed ? '展开侧栏' : '收起侧栏'
  return h(
    'aside',
    { className: 'rail', 'aria-label': '工作台侧栏' },
    h(
      'div',
      { className: 'brand' },
      !collapsed && h('span', { className: 'logo' }),
      !collapsed && h('strong', null, '智能标书工作台'),
      h('button', { className: 'plain', 'aria-label': label, title: label, onClick: toggle }, icon('rail')),
    ),
    navigation(props),
    h(
      'div',
      { className: 'middle' },
      data.project
        ? h(StageNav, {
            stageOne: props.stageOne,
            session,
            stage: current(data),
            project: data.project,
            recent: data.recent,
          })
        : h(Recent, props),
    ),
    h(Footer, props),
  )
}

function Welcome() {
  const [greet, setGreet] = useState(() => welcome())
  useEffect(() => {
    const timer = setTimeout(() => setGreet(false), TOAST_MS)
    return () => clearTimeout(timer)
  }, [])
  return greet ? h('div', { className: 'toast', role: 'status' }, '欢迎回来') : null
}
type Services = { review: Review; assistant: AssistantApi }
function Board({ session, data: initial, review, assistant }: Props & Services) {
  const { catalog, tender: api } = review.layout.writing.matching
  useLayoutEffect(trackViewport, [])
  useLayoutEffect(observeIdentity, [])
  const [stageOne, publish] = useState<StageOne>()
  const data = stageOne ? { ...initial, project: stageOne.project } : initial
  const shelf = useShelf(catalog, session, data.route.page)
  const [collapsed, fold] = useState(() => matchMedia(NARROW).matches)
  const [creating, show] = useState(false)
  const [mode, update] = useState(data.mode)
  const open = () => show(true)
  const props = { stageOne, shelf, session, data, collapsed, toggle: () => fold(!collapsed), open }
  const engine = assistant.engine
  const member = data.member.id
  const sections = {
    library: h(Library, { shelf }),
    history: h(History, { shelf }),
    settings: h(Settings, { shelf, session, mode, update, engine, member }),
    projects: h(Projects, { review, session, recent: data.recent, open }),
  }
  const banner =
    isOffline(mode) &&
    h('div', { className: 'banner line' }, icon('shield'), '离线演示旁路 · 当前不发起外部模型请求。')
  const chat = { api: assistant, member, offline: isOffline(mode) }
  return h(
    'div',
    { className: collapsed ? 'board collapsed' : 'board' },
    h(Sidebar, props),
    h(
      'div',
      { className: 'content' },
      !data.project && pageTitle(data.route.page),
      !data.project && banner,
      h(Welcome),
      data.project
        ? h(Workspace, {
            review,
            publish,
            session,
            project: data.project,
            stage: current(data),
            banner,
            chat,
          })
        : sections[data.route.page === 'workspace' ? 'projects' : data.route.page],
    ),
    creating && h(CreateProject, { api, session, close: () => show(false) }),
  )
}

/** 输入当前路由会话，返回根槽组件，失效或加载异常时不渲染业务快照。 */
export function createShell(session: Session, review: Review, assistant: AssistantApi) {
  applyTheme(readTheme())
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) location.reload()
  })
  return function Shell() {
    const view = useRead(location.pathname, session.load)
    const expires = view.value?.member.expiresAt
    useEffect(() => {
      if (!expires) return
      const timer = setTimeout(
        () => location.replace('/login'),
        Math.max(0, Date.parse(expires) - Date.now()),
      )
      return () => clearTimeout(timer)
    }, [expires])
    const hints: Record<string, string> = {
      '/settings': '正在加载规则参数、AI 受控状态与后台任务…',
      '/kb': '正在读取企业资料与预警…',
      '/history-bids': '正在读取历史投标书与清洗状态…',
    }
    const pending = hints[location.pathname] ?? '正在加载项目进度与风险概览…'
    return view.render(pending, (data) => h(Board, { session, data, review, assistant }))
  }
}

function pageTitle(page: Snapshot['route']['page']) {
  const labels: Record<typeof page, [Icon, string]> = {
    settings: ['settings', '系统设置'],
    library: ['library', '企业知识库'],
    history: ['archive', '历史投标书库'],
    projects: ['folder', '项目空间'],
    workspace: ['folder', '项目空间'],
  }
  const [name, label] = labels[page]
  return h(
    'header',
    { className: 'context line' },
    icon(name),
    label,
    h('small', null, '进入项目阶段后，可向 DeepSeek 助手提问。'),
  )
}
