// 装配条款列表与 DSH 文档渲染槽，展示空、加载、失败和已定位状态。
// 仅呈现服务器返回的带水印整页，不打开本机文件，不推断页码与坐标。
import type { Context } from '@deepseek-ai/cordis'
import type {} from '@deepseek-ai/dsh-client-ui-sidebar-documentpreview/client'
import { tabInfoFactory } from '@deepseek-ai/dsh-client-ui-sidebar-right/src/client/tab-info.ts'
import type { PropsRenderSlots } from '@deepseek-ai/dsh-client-ui-slots/client'
import { fileAddressFor } from '@deepseek-ai/dsh-util-workspace-path'
import {
  createContext,
  createElement as h,
  type MouseEvent,
  type ReactNode,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react'

import {
  type Anchor,
  highlightStyle,
  type PreviewController,
  type PreviewState,
} from '../application/openPreview.ts'

const PLUGIN = '@smart-bidding/preview'
const SLOT = 'sidebar.right.tab.document'
const EXTENSION = 'bidpage'
const DEMO = { projectId: 'project-01', revision: 1 }
const REFERENCES = [
  { anchorId: 'anchor-01', title: '条款一', line: '第 3 行' },
  { anchorId: 'anchor-02', title: '条款二', line: '第 11 行' },
] as const

const STYLES = `
*{box-sizing:border-box}
body{margin:0;background:#f4f6fa;color:#192943;font:15px/1.6 system-ui,"PingFang SC",sans-serif}
#bid-preview{max-width:1320px;margin:auto;padding:24px 32px}
header,.subhead,.clause{display:flex;align-items:center;justify-content:space-between;gap:16px}
header{height:48px;margin-bottom:20px}
h1,h2,p,figure{margin:0}
h1{font-size:21px;font-weight:650}
h2{font-size:16px}
.meta{font-size:13px;color:#536883}
.offline{background:#e7edf7;border-radius:6px;padding:5px 12px;font-size:13px;color:#344e72}
.split{display:grid;grid-template-columns:minmax(240px,28%) 1fr;gap:20px;align-items:start}
.panel{background:white;border:1px solid #d9e0ea;border-radius:12px;overflow:hidden}
.subhead{padding:15px 20px;border-bottom:1px solid #e2e7ef}
nav{padding:12px}
button{border:0;cursor:pointer;color:inherit;font:inherit;background:transparent}
button:focus-visible{outline:3px solid #235cd1;outline-offset:2px}
.clause{width:100%;text-align:left;padding:14px 12px;border-radius:7px;margin-bottom:4px}
.clause:hover,.clause[aria-pressed=true]{background:#eaf1ff;color:#174fa9}
.canvas{overflow:auto;min-height:320px;max-height:calc(100vh - 202px);background:#edf1f7}
.hint{min-height:320px;display:grid;align-content:center;justify-items:center;gap:12px;color:#435777}
.retry{background:#2059bb;border-radius:7px;padding:7px 18px;color:white}
figure{position:relative;width:calc(100% - 40px);margin:20px auto;box-shadow:0 2px 10px #12284620}
img{display:block;width:100%;height:auto}
.highlight{position:absolute;outline:2px solid #1c62d3;background:#458aff30;pointer-events:none}
@media(max-width:720px){#bid-preview{padding:12px}.split{grid-template-columns:1fr}header{height:auto;flex-wrap:wrap}}
`

type Connect = (publish: (value: PreviewState) => void) => PreviewController
type Page = Extract<PreviewState, { kind: 'success' }>['page']
type View = { state: PreviewState; retry: (event: MouseEvent) => void }

function previewPanel(content: ReactNode, pageNumber?: number) {
  return h(
    'aside',
    { className: 'panel', 'aria-label': '原文预览' },
    h(
      'div',
      { className: 'subhead' },
      h('h2', null, '原文预览'),
      h(
        'span',
        { className: 'meta', role: 'status' },
        pageNumber === undefined ? '仅供核对' : `第 ${pageNumber} 页 · 蓝框为条款位置`,
      ),
    ),
    h('div', { className: 'canvas' }, content),
  )
}

function PageImage({ page, retry }: { page: Page; retry: View['retry'] }) {
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  if (status === 'failed') return previewPanel(failure('页面图像无法显示，请重新加载。', retry))
  // 接口成功时图片仍可能解码失败，页码和高亮必须随图片一起显示。
  const ready = status === 'ready'
  const content = h(
    'div',
    null,
    !ready && loading(),
    h(
      'figure',
      { hidden: !ready },
      h('img', {
        'data-testid': 'preview-page',
        'data-page': page.page,
        alt: `招标文件第 ${page.page} 页，蓝框标出所选条款`,
        src: 'data:image/png;base64,' + page.imageBase64,
        draggable: false,
        onError: () => setStatus('failed'),
        onLoad: () => setStatus('ready'),
      }),
      ready &&
        h('span', {
          'data-testid': 'preview-highlight',
          className: 'highlight',
          style: highlightStyle(page.bbox),
          ref: (node: HTMLSpanElement | null) => {
            node?.scrollIntoView({ block: 'nearest' })
          },
        }),
    ),
  )
  return previewPanel(content, ready ? page.page : undefined)
}

function loading() {
  return h(
    'div',
    { className: 'hint', role: 'status' },
    h('progress', { 'aria-label': '加载预览' }),
    '正在加载带水印的原文页…',
  )
}

function failure(message: string, retry: View['retry']) {
  return h(
    'div',
    { className: 'hint', role: 'alert' },
    message,
    h('button', { className: 'retry', onClick: retry }, '重新加载'),
  )
}

const PREVIEW_VIEW = createContext<View | null>(null)
function DocumentBody() {
  const view = useContext(PREVIEW_VIEW)
  if (!view) return null
  const { state, retry } = view
  switch (state.kind) {
    case 'empty':
      return previewPanel(h('p', { className: 'hint' }, '选择左侧条款，核对招标文件原文。'))
    case 'loading':
      return previewPanel(loading())
    case 'error':
      return previewPanel(failure(state.message, retry))
    case 'success':
      return h(PageImage, { page: state.page, retry, key: state.page.anchorId + ':' + state.page.revision })
  }
}

function resolveBody(ctx: Context, anchor: Anchor) {
  // 仅交给上游注册表匹配内存资源。此地址永不进入网络或文件读取器。
  const address = fileAddressFor(anchor.projectId, undefined, anchor.anchorId + '.' + EXTENSION)
  const claim = ctx.sidebarRightTabs.claim(address)
  const selected = ctx.documentPreviews.candidates(claim.title)[0]
  const entry = ctx.slots.entries(SLOT).find((row) => row.options.key === selected?.id)
  if (claim.kind !== 'text' || selected?.loading !== 'renderer' || entry?.component !== DocumentBody)
    throw new Error('条款预览未就绪，请刷新后重试。')
  return entry.component as typeof DocumentBody
}

function Workspace({ ctx, connect }: { ctx: Context; connect: Connect }) {
  const [state, publish] = useState<PreviewState>({ kind: 'empty' })
  const [selected, setSelected] = useState<Anchor>()
  const controller = useMemo(() => connect(publish), [connect])
  useEffect(() => () => controller.close(), [controller])
  const choose = (event: MouseEvent, anchor?: Anchor) => {
    if (!event.isTrusted || !anchor) return
    resolveBody(ctx, anchor)
    setSelected(anchor)
    void controller.open(anchor)
  }
  const Body = selected ? resolveBody(ctx, selected) : DocumentBody
  return h(
    'main',
    null,
    h('style', null, STYLES),
    h(PreviewHeader),
    h(
      'div',
      { className: 'split' },
      clauseList(selected, choose),
      h(
        PREVIEW_VIEW.Provider,
        { value: { state, retry: (event: MouseEvent) => choose(event, selected) } },
        h(Body),
      ),
    ),
  )
}

/** 输入已激活的 DSH 上下文、预览工厂和可选工作台。注册、挂载视图，缺少真实槽位时拒绝加载。 */
export function mount(ctx: Context, connect: Connect, workbench?: () => ReactNode): void {
  const container = document.getElementById('bid-preview')
  if (!container) throw new Error('预览容器不可用。')
  const frame = (props: PropsRenderSlots<'sidebar.right.pane.tab' | 'sidebar.right.pane.tab.title'>) => {
    if (!props.renderSlot) throw new Error('文档视图不可用。')
    return workbench ? h(workbench) : h(Workspace, { ctx, connect })
  }
  const tab = { kind: 'keyed', scope: 'session', inject: { hooks: { tabInfo: tabInfoFactory } } } as const
  ctx.slots.register(
    {
      name: 'root',
      children: {
        'sidebar.right.pane.tab': tab,
        'sidebar.right.pane.tab.title': tab,
      },
    },
    frame,
  )
  ctx.effect(() =>
    ctx.documentPreviews.register({
      id: PLUGIN,
      extensions: [EXTENSION],
      binaryExtensions: [EXTENSION],
      title: () => '带水印的原文页',
      loading: 'renderer',
    }),
  )
  ctx.slots.inject(SLOT, () => ctx.slots.register({ name: SLOT, key: PLUGIN }, DocumentBody))
  ctx.effect(() => ctx.uiRenderer.mount(container))
}

function clauseList(selected: Anchor | undefined, choose: (event: MouseEvent, anchor: Anchor) => void) {
  return h(
    'section',
    { className: 'panel' },
    h(
      'div',
      { className: 'subhead' },
      h('h2', null, '招标文件'),
      h('span', { className: 'meta' }, '样本 01'),
    ),
    h(
      'nav',
      { 'aria-label': '条款出处' },
      REFERENCES.map(({ anchorId, title, line }) =>
        h(
          'button',
          {
            key: anchorId,
            className: 'clause',
            'data-testid': 'clause-' + anchorId,
            'aria-pressed': selected?.anchorId === anchorId,
            onClick: (event: MouseEvent) => choose(event, { ...DEMO, anchorId }),
          },
          h('strong', null, title),
          h('span', { className: 'meta' }, line + '　查看原文 ›'),
        ),
      ),
    ),
  )
}

function PreviewHeader() {
  return h(
    'header',
    null,
    h('h1', null, '智能标书工作台 · 原文核对'),
    h('p', { className: 'offline' }, '离线演示 · 仅使用本机脱敏样本，未调用模型'),
  )
}
