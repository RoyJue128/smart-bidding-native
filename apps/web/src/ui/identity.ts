// 只传递会话已切换这一事件，不广播账号、对话、凭据或项目标识。
// 同源标签页收到通知后重新核实会话，避免复用已退出组织的页面状态。
const CHANNEL = 'workbench-session'
/** 登录或退出成功后通知其他页面。无跨页消息支持时沿用请求前后的会话校验。 */
export function announce() {
  if (!window.BroadcastChannel) return
  const channel = new BroadcastChannel(CHANNEL)
  channel.postMessage('changed')
  channel.close()
}
/** 订阅会话更换，返回关闭订阅函数。只响应固定事件，不执行消息内指令。 */
export function observeIdentity() {
  if (!window.BroadcastChannel) return
  const channel = new BroadcastChannel(CHANNEL)
  channel.onmessage = (event: MessageEvent<unknown>) => {
    if (event.data === 'changed') location.reload()
  }
  return () => channel.close()
}
