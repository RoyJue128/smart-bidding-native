// 登录页和工作台共享可见视口边界，保留用户缩放比例。
// 只发布浏览器给出的数值，不从页面内容生成样式，也不干预键盘或滚动。
/** 绑定当前窗口，返回监听清理函数。无可见视口接口时保留 CSS 动态视口布局。 */
export function trackViewport() {
  const viewport = window.visualViewport
  if (!viewport) return
  const { style } = document.documentElement
  function measure() {
    if (!viewport || !viewport.height || !viewport.width) return
    // 页面放大时 dvh 仍是布局视口，底部操作必须落在实际可见区域内。
    style.setProperty('--view-h', Math.floor(viewport.height) + 'px')
    style.setProperty('--view-w', Math.floor(viewport.width) + 'px')
    style.setProperty('--view-x', Math.floor(viewport.offsetLeft) + 'px')
    style.setProperty('--view-y', Math.floor(viewport.offsetTop) + 'px')
  }
  measure()
  viewport.addEventListener('resize', measure)
  viewport.addEventListener('scroll', measure)
  return () => {
    viewport.removeEventListener('resize', measure)
    viewport.removeEventListener('scroll', measure)
    for (const axis of ['x', 'y', 'w', 'h']) style.removeProperty('--view-' + axis)
  }
}
