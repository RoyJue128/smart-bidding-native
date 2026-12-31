// 从锁定的空白 Cordis 配置组装浏览器资源和独立服务端入口。
// 不启动 HTTP 服务，不加载完整默认预设，不将服务端驱动打包给浏览器。
import type { Context } from '@deepseek-ai/cordis'
import type { WebBootEntry, WebBootGraph } from '@deepseek-ai/dsh-client-modules/client'
import type { BuildOptions } from 'esbuild'
const CUSTOM = '@smart-bidding/preview'
const PREFIX = '@deepseek-ai/dsh-client-'
const VERSION = '0.4.0-rc.2'
const COMMIT = '29eacede0b60be1d4943f53ab40854d55a207ffd'
const WEB = [
  'modules',
  'ui-react',
  'ui-slots',
  'ui-primitives',
  'ui-dockkit',
  'ui-renderer',
  'locale',
  'resources',
  'ui-file-drag',
  'ui-sidebar-documentpreview',
]
const HOST = [
  'session-data-persisted',
  'session-projection',
  'system-prompt',
  'tools',
  'tool-registry-native',
]
const ASSETS = 'dist/assets'
const HTML = `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>原文核对 · 智能标书工作台</title>
<script defer src="/assets/bootstrap.js"></script><script defer src="/assets/modules.js"></script>
<script defer src="/assets/host.js"></script></head>
<body><div id="bid-preview">正在加载原文预览…</div></body></html>`
export const inject = ['documentPreviews', 'sidebarRightTabs', 'slots', 'uiRenderer']

/** 输入真实 DSH 浏览器上下文，注册水印渲染器。加载或槽位装配失败时拒绝激活。 */
export async function apply(ctx: Context): Promise<void> {
  const { mount } = await import('./ui/preview.ts')
  const { createPreview } = await import('./application/openPreview.ts')
  const { readPreview } = await import('./adapters/client.ts')
  const workbench = location.pathname === '/' ? undefined : await businessRoot()
  mount(ctx, (publish) => createPreview(readPreview, publish), workbench)
}
async function businessRoot() {
  const { createAssistant } = await import('./application/assistant.ts')
  const { createAssistantPort } = await import('./adapters/assistant.ts')
  const { createSession } = await import('./application/session.ts')
  const { createApi } = await import('./adapters/http.ts')
  const { createShell } = await import('./ui/shell.ts')
  const { createCatalog } = await import('./application/library.ts')
  const { createStorage } = await import('./adapters/uploads.ts')
  const { createTenderPort } = await import('./adapters/preview.ts')
  const { createInterpret } = await import('./application/interpret.ts')
  const { createMatchPort } = await import('./adapters/matching.ts')
  const { createMatching } = await import('./application/matching.ts')
  const { createWritingPort } = await import('./adapters/writing.ts')
  const { createWriting } = await import('./application/outline.ts')
  const { createLayout } = await import('./application/layout.ts')
  const { createReviewPort } = await import('./adapters/review.ts')
  const { createReview } = await import('./application/review.ts')
  const { createRender } = await import('./adapters/render.ts')
  const expired = () => location.replace('/login')
  const api = createApi(expired)
  const catalog = createCatalog(createStorage(expired))
  const tender = createInterpret(createTenderPort(expired), api.project)
  const matching = createMatching(createMatchPort(expired), tender, catalog)
  const writing = createWriting(createWritingPort(expired), matching)
  const layout = createLayout(createRender(expired), writing)
  const review = createReview(createReviewPort(expired), layout, api.project)
  const assistant = createAssistant(createAssistantPort(expired), api)
  return createShell(createSession(api, location.pathname), review, assistant)
}
async function checkedRows() {
  const { readFileSync } = await import('node:fs')
  const { parse } = await import('yaml')
  const { z } = await import('zod')
  const expected = [
    ...HOST.map((id) => ({ id, name: '@deepseek-ai/dsh-' + id })),
    ...WEB.map((id) => ({ id, name: PREFIX + id })),
    { id: 'bid-preview', name: CUSTOM },
  ]
  const row = z.strictObject({
    id: z.string(),
    name: z.string(),
    config: z.strictObject({ allow: z.tuple([z.literal('preview')]) }).optional(),
  })
  const [{ insert }] = z
    .tuple([z.strictObject({ insert: z.array(row).length(expected.length) })])
    .parse(parse(readFileSync('cordis.patch.yml', 'utf8')))
  for (const [index, item] of insert.entries()) {
    const spec = expected[index]
    if (
      item.id !== spec?.id ||
      item.name !== spec.name ||
      !!item.config !== (item.id === 'tool-registry-native')
    )
      throw new Error('插件清单与允许范围不符。')
  }
  return insert.slice(HOST.length)
}

async function checkVersions() {
  const { readFileSync } = await import('node:fs')
  const { createHash } = await import('node:crypto')
  const { z } = await import('zod')
  const lock = z
    .object({
      node: z.literal('24.22.3'),
      pnpm: z.literal('11.28.5'),
      version: z.literal(VERSION),
      commit: z.literal(COMMIT),
      packages: z.array(z.string()),
      openapi: z.object({ sha256: z.string() }),
    })
    .parse(JSON.parse(readFileSync('harness.lock', 'utf8')))
  if (
    process.versions.node !== lock.node ||
    !process.env.npm_config_user_agent?.startsWith('pnpm/' + lock.pnpm + ' ')
  )
    throw new Error('请使用锁定的 Node 和 pnpm 构建。')
  const digest = createHash('sha256').update(readFileSync('../contracts/openapi.json')).digest('hex')
  if (digest !== lock.openapi.sha256) throw new Error('预览契约摘要已变化。')
  for (const name of lock.packages) {
    if (!/^@deepseek-ai\/dsh-[a-z-]+$/.test(name)) throw new Error('插件包名异常。')
    z.object({ name: z.literal(name), version: z.literal(VERSION) }).parse(
      JSON.parse(readFileSync('node_modules/' + name + '/package.json', 'utf8')),
    )
  }
}
async function vendor() {
  const { readFileSync, writeFileSync, readdirSync } = await import('node:fs')
  const { z } = await import('zod')
  const entries: WebBootEntry[] = []
  const scripts: string[] = []
  for (const { id, name } of await checkedRows()) {
    if (name === CUSTOM) continue
    const base = 'node_modules/' + name
    const manifest = z
      .object({
        version: z.literal(VERSION),
        exports: z.object({
          './client': z.object({
            default: z.literal('./lib/client.js'),
          }),
        }),
        dsh: z.object({ client: z.object({ immediately: z.boolean().optional() }) }),
      })
      .parse(JSON.parse(readFileSync(base + '/package.json', 'utf8')))
    const file = id === 'modules' ? 'modules.js' : 'dsh-ui.js'
    entries.push({
      id: name,
      url: '/assets/' + file,
      rev: COMMIT,
      immediately: !!manifest.dsh.client.immediately,
    })
    const source = readFileSync(base + '/lib/client.js', 'utf8')
    if (id === 'modules') writeFileSync(ASSETS + '/modules.js', source)
    else {
      if (id === 'ui-react')
        scripts.push(
          ...readdirSync(base + '/lib')
            .sort()
            .filter((file) => /^client\..+\.js$/.test(file))
            .map((chunk) => readFileSync(base + '/lib/' + chunk, 'utf8')),
        )
      scripts.push(source)
    }
  }
  writeFileSync(ASSETS + '/dsh-ui.js', scripts.join('\n;\n'))
  return entries
}

async function bootstrap(entries: WebBootEntry[]) {
  const { writeFileSync } = await import('node:fs')
  const { createRequire } = await import('node:module')
  const load = createRequire(process.cwd() + '/package.json')
  const { bootInjections } = load('./node_modules/@deepseek-ai/dsh-client-modules/src/boot-graph.ts') as {
    bootInjections: (graph: WebBootGraph) => unknown[]
  }
  const { z } = await import('zod')
  entries.push({
    id: CUSTOM,
    rev: COMMIT,
    url: '/assets/client.js',
    inject: [PREFIX + 'ui-sidebar-documentpreview'],
  })
  const graph: WebBootGraph = {
    rev: COMMIT,
    release: { commit: COMMIT, version: VERSION },
    entries,
    batches: [...new Set(entries.map((row) => row.url))].map((url) => ({
      phase: url.endsWith('/modules.js') ? 'bootstrap' : 'application',
      rev: COMMIT,
      url,
      entries: entries.filter((entry) => entry.url === url).map((row) => row.id),
    })),
  }
  const queue = z.object({ kind: z.literal('script'), text: z.string() }).parse(bootInjections(graph)[0])
  writeFileSync(
    ASSETS + '/bootstrap.js',
    queue.text + ';\nwindow.__DSH_BOOT__=' + JSON.stringify(graph) + ';',
  )
}

/** 无参数，从冻结契约、锁文件和上游真实客户端构建同源资源。版本不符或构建失败即中止。 */
export async function assemble(): Promise<void> {
  const { build } = await import('esbuild')
  const { mkdirSync, copyFileSync, writeFileSync } = await import('node:fs')
  await checkVersions()
  mkdirSync(ASSETS, { recursive: true })
  const entries = await vendor()
  await bootstrap(entries)
  await bundleBrowser()
  await bundleShell()
  copyFileSync('dist/client.js', ASSETS + '/client.js')
  await build({
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    entryPoints: ['src/adapters/guard.ts'],
    outfile: 'build/guard.js',
  })
  writeFileSync('dist/index.html', HTML)
  console.log(
    JSON.stringify({
      version: VERSION,
      commit: COMMIT,
      clients: entries.map((row) => row.id),
      tools: ['preview'],
    }),
  )
}

async function bundleBrowser() {
  const { build } = await import('esbuild')
  const browser: BuildOptions = {
    bundle: true,
    platform: 'browser',
    target: 'es2023',
    tsconfigRaw: {},
    nodePaths: ['./node_modules'],
    minify: true,
  }
  await build({
    ...browser,
    stdin: {
      resolveDir: process.cwd(),
      contents: 'import {startClient} from "./src/adapters/client.ts";void startClient()',
    },
    outfile: ASSETS + '/host.js',
  })
  await build({
    ...browser,
    format: 'cjs',
    stdin: { resolveDir: process.cwd(), contents: 'export {inject,apply} from "./src/index.ts"' },
    external: [
      'node:*',
      'esbuild',
      'yaml',
      'react',
      'react-dom',
      '@deepseek-ai/dsh-client-ui-dockkit/client',
      '@deepseek-ai/cordis',
      '@deepseek-ai/dsh-client-store',
      'zod',
    ],
    banner: {
      js: `window.__ModuleLoader__.load({id:"${CUSTOM}",factory(require){const module={exports:{}};`,
    },
    footer: { js: 'return module.exports;}});' },
    outfile: 'dist/client.js',
  })
}

async function bundleShell() {
  const { build } = await import('esbuild')
  const options: BuildOptions = {
    bundle: true,
    platform: 'browser',
    minify: true,
    target: 'es2023',
    tsconfigRaw: {},
  }
  await build({ ...options, entryPoints: ['src/ui/theme.css'], outfile: ASSETS + '/theme.css' })
  await build({
    ...options,
    stdin: {
      resolveDir: process.cwd(),
      contents: `import {createLogin} from "./src/adapters/http.ts"
        import {signIn} from "./src/application/session.ts"
        import {mountLogin} from "./src/ui/login.ts"
        mountLogin(signIn(createLogin()))`,
    },
    outfile: ASSETS + '/login.js',
  })
}
