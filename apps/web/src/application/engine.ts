// 模型选择与离线旁路共用组织版本。操作仅更新选中项，写后核实两份回执。
// 不将设置保存在浏览器，配置生效不代表上游服务已经通过探测。
import type { AssistantPort, Model, Selection } from '../domain/assistant.ts'
import { type Mode, PublicError, RequestError, type WorkbenchPort } from '../domain/viewState.ts'
export { type Model, MODELS } from '../domain/assistant.ts'

export type Snapshot = { selection: Selection; mode: Mode }
type Change = { model: Model } | { offline: boolean }
const CONFLICT = '设置已变更或请求重复，请刷新设置后核对选择。'
const UNKNOWN = '未能核实保存结果，请刷新设置后核对选择。'

function matches(change: Change, next: Snapshot) {
  if ('model' in change)
    return next.selection.model === change.model && next.selection.source === 'organization'
  return next.mode.offline === change.offline
}
/** 输入问答设置与会话端口，返回读取和单项保存用例。会话变更、冲突或回读不一致时拒绝确认。 */
export function createEngine(port: AssistantPort, api: WorkbenchPort) {
  async function verify(member: string) {
    if ((await api.current()).id !== member) throw new PublicError('会话已变化，请重新打开设置。')
  }
  async function load(member: string) {
    const [selection, mode] = await Promise.all([port.selection(), api.mode()])
    await verify(member)
    if (selection.revision !== mode.revision) throw new PublicError(CONFLICT)
    return { selection, mode }
  }
  async function save(member: string, revision: number, change: Change) {
    await verify(member)
    const write = { requestId: crypto.randomUUID(), revision }
    try {
      const receipt =
        'model' in change
          ? await port.saveModel({ ...write, model: change.model })
          : await api.save({ ...write, offline: change.offline })
      const next = await load(member)
      if (next.mode.revision !== receipt.revision || !matches(change, next)) throw new PublicError(UNKNOWN)
      return next
    } catch (error) {
      if (error instanceof RequestError && ['STALE_VERSION', 'REQUEST_CONFLICT'].includes(error.code))
        throw new PublicError(CONFLICT)
      throw error
    }
  }
  return { load, save }
}
export type Engine = ReturnType<typeof createEngine>
