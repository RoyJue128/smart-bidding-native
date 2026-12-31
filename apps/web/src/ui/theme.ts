// 仅记住显示偏好和一次性的欢迎标志。登录页与已认证页面共用。
// 存储被浏览器禁用时仍允许切换外观，不记录会话和业务内容。
const KEY = 'workbench.theme'
const WELCOME = 'workbench.welcome'
export const THEMES = { system: '系统', light: '浅色', dark: '深色' }
export type Theme = keyof typeof THEMES

/** 无入参，返回已保存的三态偏好；无法读取时跟随系统。 */
export function readTheme(): Theme {
  try {
    const value = localStorage.getItem(KEY)
    return value === 'light' || value === 'dark' ? value : 'system'
  } catch {
    return 'system'
  }
}

/** 应用所选主题并返回生效偏好；存储不可写时只在本页生效。 */
export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    return theme
  }
  return theme
}

/** 输入是否标记登录成功，返回是否应当展示一次提示；无存储时不展示。 */
export function welcome(mark = false) {
  try {
    if (mark) {
      sessionStorage.setItem(WELCOME, '1')
      return false
    }
    const show = sessionStorage.getItem(WELCOME) === '1'
    sessionStorage.removeItem(WELCOME)
    return show
  } catch {
    return false
  }
}
