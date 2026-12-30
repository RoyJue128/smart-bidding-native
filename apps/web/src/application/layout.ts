// 将服务端实测和已确认的本包正文绑定，写入时只提交参数或本版确认。
// 预览实页、草稿证明和阶段回执均不可从上一版本继承。
import {
  checkBinding,
  type Config,
  eligible,
  type LayoutPort,
  type Origin,
  previewScope,
  type Rendered,
  renderOptions,
  sameConfig,
  unlocked,
} from '../domain/layout.ts'
import { PublicError, type Receipt, STAGE_CONFLICT } from '../domain/viewState.ts'
import type { DraftView, Writing } from './outline.ts'
import { submission } from './projects.ts'

export type { Config, FontEvidence, Origin, Page, Proof, Rendered } from '../domain/layout.ts'
export {
  CHECKS,
  eligible,
  FONTS,
  groupPages,
  missingPage,
  previewScope,
  sameConfig,
  selectSheet,
  SPACING,
  where,
} from '../domain/layout.ts'
export type Layout = ReturnType<typeof createLayout>
export type Edition = Extract<DraftView, { book: unknown }> & { layout: Rendered }
const CHANGED = '排版依据已更新，请刷新后核对标包和正文版本。'
const INCOMPLETE = '本版复验尚未通过，请核对排版参数与格式检查清单。'

function ref({ id, revision }: Receipt) {
  return { id, revision }
}
function checkSource(snapshot: DraftView): asserts snapshot is Omit<Edition, 'layout'> {
  if (!('book' in snapshot) || snapshot.book.status !== 'confirmed' || !unlocked(snapshot.book.states))
    throw new PublicError(STAGE_CONFLICT)
  const { sections } = snapshot.book
  if (!sections.length || sections.some((row) => !row.confirmed)) throw new PublicError(CHANGED)
}
function validate(snapshot: Omit<Edition, 'layout'>, data: Rendered) {
  checkBinding(snapshot.book, data)
  if (
    data.states.some(
      (state, index) => state !== snapshot.project.states[index] || state !== snapshot.book.states[index],
    )
  )
    throw new PublicError(CHANGED)
}
function verify(data: Rendered, config: Config) {
  if (!sameConfig(config, data.config) || !data.proof || !eligible(data)) throw new PublicError(INCOMPLETE)
  return data.proof.proofId
}
function actions(port: LayoutPort) {
  const draft = submission(port.draft)
  const advance = submission(port.advance)
  return {
    async preview(data: Rendered, page: number) {
      const target = data.pages.find((item) => item.number === page)
      const scope = previewScope(data)
      if (!target || scope === 'none' || (target.area === 'attachment' && scope !== 'all'))
        throw new PublicError(INCOMPLETE)
      return port.preview(ref(data), page)
    },
    async draft(data: Rendered, config: Config, confirmed: boolean) {
      if (!confirmed) throw new PublicError('导出草稿前须二次确认。')
      const proofId = verify(data, config)
      return draft({ ...ref(data), proofId, confirmed })
    },
    async advance(data: Rendered, config: Config) {
      verify(data, config)
      if (data.status !== 'ready') throw new PublicError(INCOMPLETE)
      return advance({ ...ref(data), confirmed: true })
    },
  }
}
/** 输入本机排版端口和写作用例，返回阶段五操作。禁止错版结果覆盖当前参数，失败转公开错误。 */
export function createLayout(port: LayoutPort, writing: Writing) {
  const render = submission(port.render)
  const ignore = submission(port.ignore)
  return {
    writing,
    job: port.job,
    ...actions(port),
    async load(id: number, expected?: Receipt): Promise<Edition> {
      const snapshot = await writing.load(id, 4)
      checkSource(snapshot)
      const project = ref(snapshot.project)
      if (expected && (expected.id !== project.id || expected.revision !== project.revision))
        throw new PublicError(CHANGED)
      const layout = await port.current(project)
      validate(snapshot, layout)
      return { ...snapshot, layout }
    },
    async render(data: Rendered, input: Config, source: Origin) {
      if (!unlocked(data.states) || data.job !== null) throw new PublicError(STAGE_CONFLICT)
      const config = renderOptions(data.config, input, source, data.suggestion?.config ?? null)
      return render({ ...ref(data), config, source })
    },
    async ignore(data: Rendered) {
      if (!data.suggestion || data.job !== null) throw new PublicError(CHANGED)
      return ignore(ref(data))
    },
  }
}
