// 编排历史投标书读取和投标结果更新。按条目版本绑定更新，来源只读。
// 仅使用已验证摘要生成提交标识，避免将方案内容带入写入重试。
import type { StoragePort } from '../domain/catalog.ts'
import type { Outcome } from '../domain/history.ts'
import type { Receipt } from '../domain/viewState.ts'
import { submission } from './projects.ts'

export type { Bid, Outcome, Source } from '../domain/history.ts'
export { historyMatches, historyTotals, OUTCOMES, SOURCES } from '../domain/history.ts'

/** 输入历史库端口，返回列表、单项和结果修改用例。版本失效或写入冲突抛公开错误。 */
export function createHistory(api: StoragePort) {
  const submit = submission(({ ref, value }: { ref: Receipt; value: Outcome }, key) =>
    api.outcome(ref, value, key),
  )
  return {
    history: api.history,
    bid: api.bid,
    outcome: ({ id, revision }: Receipt, value: Outcome) => submit({ ref: { id, revision }, value }),
  }
}
