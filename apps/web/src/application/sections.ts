// 组织正文编辑、分段采纳、逐章确认和版本回退。只把用户明确选择的操作送入同源端口。
// 旧草稿不可替代正文，套表和官方范本一律只读，不在网页重建金额或臆测承诺。
import { paragraphs, type Pending, sameBase } from '../domain/editorState.ts'
import { PublicError } from '../domain/viewState.ts'
import type { Book, Section, Version, WritingPort } from '../domain/writing.ts'
import { submission } from './projects.ts'

export {
  fill,
  type Mark,
  paragraphs,
  type Pending,
  pendingText,
  placeholders,
  sameBase,
} from '../domain/editorState.ts'
export { type Book, MODES, type Section, type Version } from '../domain/writing.ts'

function reference(book: Book, row: Section) {
  if (!book.sections.includes(row) || !['ready', 'confirmed'].includes(book.status))
    throw new PublicError('章节版本已变化，请刷新并保留人工编辑。')
  return { id: book.id, revision: book.revision, section: row.id, version: row.version }
}
function textRef(book: Book, row: Section) {
  if (row.mode !== 'text') throw new PublicError('该章由系统按来源生成，请回到上游修改依据。')
  return reference(book, row)
}
/** 输入同版正文集，返回是否可请求阶段确认。待补充项保留给终审，绝不替用户确认。 */
export function canFinish(book: Book) {
  return (
    book.status === 'ready' && book.sections.length > 0 && book.sections.every((item) => item.confirmed)
  )
}
function edits(port: WritingPort) {
  const save = submission(port.save)
  return {
    async save(book: Book, row: Section, edit: Pending, confirmed: boolean) {
      const ref = textRef(book, row)
      if (!sameBase(edit, book, row)) throw new PublicError('本地编辑基于旧版，请先比较后再保存。')
      if (!edit.text.trim()) throw new PublicError('正文为空，请填写或标明待补充内容。')
      if (row.human && !confirmed) throw new PublicError('已有人工正文，请确认本次修改。')
      return save({
        ...ref,
        action: 'save',
        text: edit.text,
        ...(confirmed ? { confirmed: true as const } : {}),
      })
    },
    async adopt(book: Book, row: Section, paragraph: number, replace: boolean, confirmed: boolean) {
      const ref = textRef(book, row)
      if (!paragraphs(row.draft)[paragraph - 1]?.trim()) throw new PublicError('候选段落无效，请重新选择。')
      if (!replace) return save({ ...ref, action: 'append', paragraph })
      if (!confirmed) throw new PublicError('请先确认以选定段落替换正文。')
      return save({ ...ref, action: 'replace', paragraph, confirmed: true })
    },
  }
}
/** 输入受保护端口，返回正文操作。错版、未确认覆盖、无效历史或服务拒绝均抛公开错误。 */
export function sectionActions(port: WritingPort) {
  const restore = submission(port.restore)
  const confirm = submission(port.confirm)
  const draft = submission(port.draft)
  return {
    ...edits(port),
    async draft(book: Book, row: Section) {
      return draft(textRef(book, row))
    },
    async confirm(book: Book, row: Section) {
      if (row.confirmed || !row.human.trim()) throw new PublicError('请先核对本章已保存的正文。')
      return confirm(reference(book, row))
    },
    async versions(book: Book, row: Section) {
      const { versions } = await port.versions(textRef(book, row))
      if (row.version && versions.at(-1)?.version !== row.version)
        throw new PublicError('章节已有新版，请刷新后比较。')
      return versions
    },
    async restore(book: Book, row: Section, source: Version, confirmed: boolean) {
      if (!confirmed || source.version < 1 || source.version >= row.version)
        throw new PublicError('请先选择并确认需要回退的历史版本。')
      return restore({ ...textRef(book, row), sourceVersion: source.version, confirmed: true })
    },
  }
}
