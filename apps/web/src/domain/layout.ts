// 将排版证据、输出页序与当前标包绑定。正文、附件和逐段摘要均由服务端复验。
// 这里只做显示和提交前的保守核对，不生成文件或据页数推断通过。
import { type Job, PublicError, type Receipt, type Stage } from './viewState.ts'

type Source = Receipt & { package: string }
type Comparison = {
  added: number
  deleted: number
  entriesUnchanged: boolean
  attachments: boolean
  verified: boolean
  segments: { before: string; after: string }[]
}
const DIGEST = /^[a-f0-9]{64}$/
/** 输入逐段对照及服务端验证结论，返回能否显示零差异。空证明和矛盾值返回否，不抛异常。 */
export function identical(proof: Comparison) {
  return (
    proof.verified &&
    proof.entriesUnchanged &&
    proof.attachments &&
    proof.added === 0 &&
    proof.deleted === 0 &&
    proof.segments.length > 0 &&
    proof.segments.every((row) => DIGEST.test(row.before) && row.before === row.after)
  )
}
/** 输入当前项目与排版来源，成功无返回值。跨包、跨项目或错版抛公开提示。 */
export function checkBinding(source: Source, value: Source) {
  if (
    !source.package ||
    source.id !== value.id ||
    source.revision !== value.revision ||
    source.package !== value.package
  )
    throw new PublicError('排版依据已更新，请刷新后核对标包和正文版本。')
}
/** 输入同分区的有序实页码及零起序号，返回实际页和翻页状态。空分区、越界、乱序抛公开提示。 */
export function selectSheet(pages: number[], index: number) {
  const page = pages[index]
  if (
    !page ||
    pages.some((item, position) => !Number.isSafeInteger(item) || item <= (pages[position - 1] ?? 0))
  )
    throw new PublicError('预览页序无效，请重新读取排版。')
  return { page, previous: index > 0, next: index + 1 < pages.length }
}

export const FONTS = ['宋体', '仿宋', '黑体'] as const
export const SPACING = ['1.25', '1.5', '1.75'] as const
export type Config = {
  marginTop: string
  fontLabel: (typeof FONTS)[number]
  lineHeight: (typeof SPACING)[number]
  showSealBox: boolean
}
export type Origin = 'manual' | 'suggestion'
export type FontEvidence = {
  selected: string
  actual: string
  substituted: boolean | null
  required: string[]
  message: string
}
/** 输入厘米字符串，补齐两位小数，范围或精度不合规时抛公开提示，不做舍入。 */
export function topMargin(raw: string) {
  if (!/^(?:[1-4](?:\.\d{1,2})?|5(?:\.0{1,2})?)$/.test(raw))
    throw new PublicError('上边距请填写 1.00 到 5.00 厘米，最多两位小数。')
  const [whole, fraction = ''] = raw.split('.')
  return whole + '.' + fraction.padEnd(2, '0')
}
/** 逐字段比较输入和渲染所用参数，仅精确一致可沿用原版，不抛异常。 */
export function sameConfig(a: Config, b: Config) {
  return (
    a.marginTop === b.marginTop &&
    a.fontLabel === b.fontLabel &&
    a.lineHeight === b.lineHeight &&
    a.showSealBox === b.showSealBox
  )
}
/** 输入当前参数、表单、来源和本版建议，返回排版请求白名单。越界或建议不匹配抛公开提示。 */
export function renderOptions(
  current: Config,
  input: Config,
  source: Origin,
  suggestion: Config | null,
): Config {
  const { marginTop, fontLabel, lineHeight, showSealBox } = input
  if (
    source === 'suggestion' &&
    (!suggestion || current.fontLabel !== fontLabel || !sameConfig(input, suggestion))
  )
    throw new PublicError('样式建议已变化，请刷新后重新核对。')
  return { marginTop: topMargin(marginTop), fontLabel, lineHeight, showSealBox }
}

/** 输入排版参数与服务端字体实测，返回证据是否齐全且无硬性要求冲突。不根据子集名称推断字形。 */
export function fontMeasured(config: Config, font: FontEvidence | null) {
  if (!font || font.substituted === null || !font.actual.trim() || font.selected !== config.fontLabel)
    return false
  if (font.substituted && !font.message.trim()) return false
  return font.required.every((label) => !font.substituted && font.selected === label)
}

export const CHECKS = {
  a4: 'A4 纸张',
  styles: '样式与字体映射',
  seal: '签章预留位',
  toc: '自动目录',
  templates: '官方范本',
  pagination: '页码与分页',
  attachments: '扫描件与章节绑定',
  watermark: '水印',
  glyphs: '字形核验',
  amounts: '报价金额',
  pdfText: 'PDF 文字',
  config: '版式参数',
  font: '字体证据与硬性要求',
  content: '正文一致性',
}
export type Page = {
  number: number
  area: 'cover' | 'body' | 'attachment'
  section: string
  asset: number | null
  revision: number | null
  sourcePage: number | null
}
type Entry = {
  section: string
  kind: 'heading' | 'paragraph' | 'cell'
  row: number
  column: number
  before: string
  after: string
  added: number
  deleted: number
}
export interface Proof {
  proofId: string
  added: number
  deleted: number
  passed: boolean
  failures: string[]
  comparisons: Entry[]
}
export interface Rendered extends Source {
  states: Stage[]
  status: 'empty' | 'processing' | 'blocked' | 'ready' | 'confirmed' | 'stale'
  job: number | null
  config: Config
  suggestion: { source: 'local_rule'; reason: string; config: Config } | null
  font: FontEvidence
  pages: Page[]
  checks: { key: string; passed: boolean }[]
  proof: Proof | null
}
export interface LayoutPort {
  current: (ref: Receipt) => Promise<Rendered>
  render: (
    ref: Receipt & { config: Config; source: Origin },
    key: string,
  ) => Promise<Receipt & { job: number }>
  ignore: (ref: Receipt, key: string) => Promise<Receipt & { ignored: true }>
  job: (id: number, project: number) => Promise<Job>
  preview: (ref: Receipt, page: number) => Promise<string>
  draft: (ref: Receipt & { proofId: string; confirmed: true }, key: string) => Promise<Blob>
  advance: (ref: Receipt & { confirmed: true }, key: string) => Promise<Receipt & { stage: 6 }>
}
/** 输入服务端段落定位，返回实际章节、行列或段号，标题不虚构段号。 */
export function where(entry: Entry) {
  const prefix = entry.section + ' · '
  if (entry.kind === 'heading') return prefix + '标题'
  if (entry.kind === 'cell') return prefix + '第 ' + entry.row + ' 行第 ' + entry.column + ' 列'
  return prefix + '第 ' + entry.row + ' 段'
}
/** 输入原始输出页，按预览分区提取实页号，不用附件源页号替代。 */
export function groupPages(pages: Page[]) {
  const numbers = (area: Page['area']) => pages.filter((p) => p.area === area).map((p) => p.number)
  return { cover: numbers('cover'), body: numbers('body'), attachments: numbers('attachment') }
}
/** 输入项目状态，返回阶段五是否允许读取。待复核文字不代替前置确认。 */
export function unlocked(states: Stage[]) {
  return (
    states.length === 6 &&
    states.slice(0, 4).every((state) => state === 'confirmed') &&
    states[4] !== 'locked'
  )
}
function proofComplete({ checks, proof }: Rendered) {
  if (!proof || proof.failures.length || !proof.passed) return false
  const passed = new Set(checks.filter((check) => check.passed).map((check) => check.key))
  if (checks.length !== Object.keys(CHECKS).length || !Object.keys(CHECKS).every((key) => passed.has(key)))
    return false
  return identical({
    added: proof.added,
    deleted: proof.deleted,
    verified: proof.passed,
    segments: proof.comparisons,
    entriesUnchanged: proof.comparisons.every((entry) => !entry.added && !entry.deleted),
    attachments: passed.has('attachments'),
  })
}
/** 输入经严格解析并核对来源的本版响应，返回能否使用证明。失败、缺项或旧版均拒绝。 */
export function eligible(data: Rendered) {
  if (!unlocked(data.states) || !['ready', 'confirmed'].includes(data.status)) return false
  if ((data.status === 'confirmed') !== (data.states[4] === 'confirmed')) return false
  const pages = groupPages(data.pages)
  return (
    !!pages.cover.length &&
    !!pages.body.length &&
    fontMeasured(data.config, data.font) &&
    proofComplete(data)
  )
}

const SOURCE_PAGE_LIMIT = 2000
const LOCATION = /^attachments:([a-z0-9-]{1,64}):([1-9][0-9]{0,15}):([1-9][0-9]{0,15}):([1-9][0-9]{0,3})$/
/** 仅解析排版证明的漏附件位置。输入失败码，返回精确定位或空。实际原件总页数由服务核对。 */
export function missingPage(code: string) {
  const match = LOCATION.exec(code)
  if (!match) return null
  const [, section, asset, revision, page] = match
  if (
    !Number.isSafeInteger(Number(asset)) ||
    !Number.isSafeInteger(Number(revision)) ||
    Number(page) > SOURCE_PAGE_LIMIT
  )
    return null
  return { section, asset, revision, page }
}
/** 输入失败码序列，要求固定码在前、位置去重并隶属于附件失败。无位置的固定失败仍有效。 */
export function validFailures(codes: string[]) {
  if (new Set(codes).size !== codes.length) return false
  let located = false
  for (const code of codes) {
    if (Object.hasOwn(CHECKS, code)) {
      if (located) return false
    } else {
      if (!missingPage(code)) return false
      located = true
    }
  }
  return !located || codes.includes('attachments')
}

/** 输入当前版检查与实页，返回可预览分区。缺分页或水印证据时整本禁览，来源不明时停用全部附件。 */
export function previewScope(data: Rendered) {
  const { checks, proof, pages } = data
  if (!proof || !['ready', 'confirmed', 'blocked'].includes(data.status)) return 'none'
  function passed(key: string) {
    const entries = checks.filter((row) => row.key === key)
    return entries.length === 1 && entries[0]?.passed && !proof?.failures.includes(key)
  }
  if (!passed('pagination') || !passed('watermark')) return 'none'
  const unknown = pages.some((page) => page.area === 'attachment' && page.asset === null)
  return passed('attachments') && !unknown ? 'all' : 'text'
}
