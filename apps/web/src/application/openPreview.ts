// 管理选择条款、取消上次加载、关闭预览的顺序。
// 页面内容和权限均由注入的只读端口提供，不自行访问网络。
import type { Anchor } from '../domain/anchor.ts'
import type { PreviewState, ReadPreview } from '../domain/ports.ts'

/** 输入预览端口和状态订阅者，返回单个面板的控制器。读取失败只返回公开状态。 */
export function createPreview(read: ReadPreview, publish: (state: PreviewState) => void) {
  let pending: AbortController | undefined

  /** 输入当前锚点，完成后更新最新页面。过期请求不发布结果，无业务异常。 */
  async function open(anchor: Anchor): Promise<void> {
    pending?.abort()
    const request = new AbortController()
    pending = request
    publish({ kind: 'loading' })
    try {
      const result = await read(anchor, request.signal)
      if (!request.signal.aborted) publish(result)
    } catch {
      if (!request.signal.aborted) publish({ kind: 'error', message: '预览加载失败，请重新打开条款。' })
    }
  }

  /** 无入参，停止当前读取并清空页面，无返回值或业务异常。 */
  function close(): void {
    pending?.abort()
    pending = undefined
    publish({ kind: 'empty' })
  }
  return { open, close }
}
export type PreviewController = ReturnType<typeof createPreview>
export type { Anchor, PreviewState }
export { highlightStyle } from '../domain/anchor.ts'
