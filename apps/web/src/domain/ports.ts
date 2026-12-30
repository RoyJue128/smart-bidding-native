// 定义只读预览端口和页面交互状态。
// 不传递会话、原始错误或服务端授权策略。
import type { Anchor, WatermarkedPage } from './anchor.ts'

export type PreviewResult = { kind: 'error'; message: string } | { kind: 'success'; page: WatermarkedPage }

export type PreviewState = { kind: 'empty' } | { kind: 'loading' } | PreviewResult

/** 输入锚点及取消信号，返回已校验的页面或公开提示。传输失败由适配器转换，不抛业务异常。 */
export type ReadPreview = (anchor: Anchor, signal: AbortSignal) => Promise<PreviewResult>
