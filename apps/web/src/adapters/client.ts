// 负责同源预览传输和浏览器端 DSH 装配。仅使用内存中的虚拟文件地址。
// 不提供宿主文件、目录、模型或外部 URL 通道，不向脚本暴露会话。
import * as Cordis from '@deepseek-ai/cordis'
import type * as Locale from '@deepseek-ai/dsh-client-locale/client'
import type { ClientModuleSystem, DshWindow } from '@deepseek-ai/dsh-client-modules/client'
import * as Store from '@deepseek-ai/dsh-client-store'
import type {} from '@deepseek-ai/dsh-client-ui-renderer/client'
import type {} from '@deepseek-ai/dsh-client-ui-sidebar-documentpreview/client'
import { SidebarRightTabRegistry } from '@deepseek-ai/dsh-client-ui-sidebar-right/src/client/tab-registry.ts'
import * as Zod from 'zod'

import type { ReadPreview } from '../domain/ports.ts'
import type { paths } from './apiTypes.ts'
import { INVALID_PAGE, parsePreview, PREVIEW_QUERY } from './schemas.ts'

const READ_TIMEOUT = 5000
const PREVIEW_ROUTE = '/api/projects/{id}/previews' satisfies keyof paths
const PLUGIN = '@smart-bidding/preview'
const MODULE_PREFIX = '@deepseek-ai/dsh-client-'
const DOCUMENT = MODULE_PREFIX + 'ui-sidebar-documentpreview'
const NO_ACCESS = '未开放宿主文件访问。'
const LOAD_FAILED = '预览插件加载失败，请刷新页面或联系项目负责人。'

/** 输入项目锚点与取消信号，返回已校验的水印页或公开错误。超时、断网和解析异常均不外抛。 */
export const readPreview: ReadPreview = async (anchor, signal) => {
  const query = PREVIEW_QUERY.safeParse(anchor)
  if (!query.success) return INVALID_PAGE
  const { projectId, anchorId, revision } = query.data
  const path = PREVIEW_ROUTE.replace('{id}', encodeURIComponent(projectId))
  const search = new URLSearchParams({ anchorId, revision: String(revision) })
  try {
    const response = await fetch(`${path}?${search.toString()}`, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(READ_TIMEOUT)]),
      credentials: 'same-origin',
      mode: 'same-origin',
      redirect: 'error',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
    })
    if (response.headers.get('content-type')?.split(';')[0] !== 'application/json') return INVALID_PAGE
    if (response.ok && !response.headers.get('cache-control')?.includes('no-store')) return INVALID_PAGE
    const body: unknown = await response.json()
    return parsePreview(response.status, body, query.data)
  } catch {
    return { kind: 'error', message: '无法连接预览服务，请检查本机连接后重试。' }
  }
}

function createModules() {
  const { __ModuleLoader__: loader, __DSH_BOOT__: boot } = window as DshWindow
  if (!loader) throw new Error(LOAD_FAILED)
  const store: unknown = Reflect.get(Store, '__$dsh_client_module_manifest')
  if (!store || typeof store !== 'object' || !('factory' in store) || typeof store.factory !== 'function')
    throw new Error(LOAD_FAILED)
  return loader.create({
    boot,
    // 当前页面不发布上游字体或其他插件附件，不生成可请求的地址。
    resolveAsset: () => '',
    staticModules: [
      { id: '@deepseek-ai/cordis', factory: () => Cordis },
      { id: 'zod', factory: () => Zod },
      store,
    ],
  })
}

type BrowserPlugin = {
  inject?: string[]
  apply: (ctx: Cordis.Context, config?: unknown) => void | Promise<void>
}

async function plugin(modules: ClientModuleSystem, id: string): Promise<BrowserPlugin> {
  const loaded = await modules.import(id + '/client')
  if (!loaded || typeof loaded !== 'object' || !('apply' in loaded) || typeof loaded.apply !== 'function')
    throw new Error(LOAD_FAILED)
  return loaded as BrowserPlugin
}

// 已认证页面只允许外部 theme.css。给渲染器提供去除内联样式描述的记录视图，
// 保留真实插件、导出和依赖边。模块系统及 M0 预览不作修改。
function renderingModules(modules: ClientModuleSystem) {
  if (location.pathname === '/') return modules
  function* activeRecords() {
    for (const record of modules.activeRecords()) {
      const meta = record.meta
      yield meta ? { ...record, meta: () => ({ ...meta(), stylesheets: {} }) } : record
    }
  }
  return new Proxy(modules, {
    get(target, key) {
      if (key === 'activeRecords') return activeRecords
      const value: unknown = Reflect.get(target, key)
      return typeof value === 'function' ? value.bind(target) : value
    },
  })
}

async function provideServices(ctx: Cordis.Context, modules: ClientModuleSystem) {
  ctx.provide('modules', renderingModules(modules))
  await ctx.plugin(await plugin(modules, MODULE_PREFIX + 'ui-renderer')).await()
  const locale = (await modules.import(MODULE_PREFIX + 'locale/client')) as typeof Locale
  const localCopy = new locale.LocaleRuntime(ctx)
  ctx.provide('locale', localCopy)
  ctx.slots.installLocale(localCopy)
  // 助手外框不持有模型会话。DSH 的可选会话作用域保持为空，授权由服务端判定。
  const absent = Store.createSnapshotStore({ key: undefined, hooks: {}, keyedHooks: {}, props: {} })
  ctx.slots.installScope('session', {
    current: absent,
    bindingSource: () => absent,
    renderArea: (_binding, props) => props.empty?.() ?? null,
  })
  ctx.provide('sidebarRightTabs', new SidebarRightTabRegistry(ctx))
  await ctx.plugin(await plugin(modules, MODULE_PREFIX + 'resources')).await()
  await ctx.plugin(await plugin(modules, MODULE_PREFIX + 'ui-file-drag')).await()

  // 上游只为内置文件查看器声明这些依赖。禁止任何文件读取，业务渲染器只拿同源预览结果。
  const deny = () => {
    throw new Error(NO_ACCESS)
  }
  const workspaceFiles = Object.freeze({ read: deny, readBytes: deny })
  ctx.provide('remote', Object.freeze({ workspaceFiles }))
  ctx.provide('remote:workspaceFiles', workspaceFiles)
  ctx.provide('configForms', Object.freeze({ developerTools: { enabled: { get: () => false } } }))
}

async function activate(ctx: Cordis.Context, modules: ClientModuleSystem) {
  for (const row of modules.manifest.plugins.filter((row) => row.immediately)) await modules.import(row.id)
  await provideServices(ctx, modules)
  const documentPlugin = await plugin(modules, DOCUMENT)
  const limits = { get: () => undefined }
  await ctx
    .plugin({
      inject: documentPlugin.inject ?? [],
      apply: (scope) => documentPlugin.apply(scope, { office: limits, excel: limits }),
    })
    .await()
  if (ctx.sidebarRightTabs.get('text')?.id !== DOCUMENT) throw new Error(LOAD_FAILED)
  await ctx.plugin(await plugin(modules, PLUGIN)).await()
  const root = document.getElementById('bid-preview')
  if (!root || !ctx.slots.entries('sidebar.right.tab.document').some((row) => row.options.key === PLUGIN))
    throw new Error(LOAD_FAILED)
  root.dataset.dshReady = 'true'
}

/** 无参数，加载被允许的真实前端模块。销毁页面时释放上下文，失败时仅显示公开提示。 */
export async function startClient(): Promise<void> {
  const ctx = new Cordis.Context()
  let modules: ClientModuleSystem | undefined
  const close = async () => {
    await ctx.fiber.dispose()
    await modules?.dispose()
  }
  try {
    modules = createModules()
    await activate(ctx, modules)
    window.addEventListener('pagehide', () => void close(), { once: true })
  } catch {
    document.body.textContent = LOAD_FAILED
    await close()
  }
}
