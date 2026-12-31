// 独立公开登录页只构建内部账号表单与主题选择器。
// 不加载工作台插件、注册或管理能力，也不在存储、地址和日志中保存表单。
import { message, type signIn } from '../application/session.ts'
import { announce } from './identity.ts'
import { applyTheme, readTheme, type Theme, THEMES, welcome } from './theme.ts'
import { trackViewport } from './viewport.ts'

function element<Tag extends keyof HTMLElementTagNameMap>(name: Tag, text = '', style = '') {
  const node = document.createElement(name)
  node.className = style
  node.textContent = text
  return node
}
function preferences() {
  const group = element('div', '', 'segment')
  group.setAttribute('role', 'group')
  group.setAttribute('aria-label', '主题')
  const buttons = new Map<Theme, HTMLButtonElement>()
  const paint = (choice: Theme) => {
    applyTheme(choice)
    for (const [key, button] of buttons) button.setAttribute('aria-pressed', String(key === choice))
  }
  for (const key of Object.keys(THEMES) as Theme[]) {
    const button = element('button', THEMES[key])
    button.type = 'button'
    button.onclick = () => paint(key)
    buttons.set(key, button)
    group.append(button)
  }
  paint(readTheme())
  return group
}

function field(label: string, type: 'text' | 'password', placeholder: string) {
  const control = element('input')
  control.type = type
  control.required = true
  control.maxLength = type === 'text' ? 254 : 256
  control.placeholder = placeholder
  control.autocomplete = type === 'text' ? 'username' : 'current-password'
  control.id = type === 'text' ? 'login-email' : 'login-pwd'
  const title = element('label', label)
  title.htmlFor = control.id
  return { title, control }
}

/** 输入登录用例，挂载表单，认证成功后跳转。缺少宿主抛装配错误，认证失败原位提示。 */
export function mountLogin(login: ReturnType<typeof signIn>) {
  const root = document.getElementById('login')
  if (!root) throw new Error('登录页未就绪，请刷新。')
  trackViewport()
  const account = field('内部工作账号', 'text', '请输入管理员分配的内部邮箱账号')
  const password = field('登录密码', 'password', '请输入登录密码')
  const submit = element('button', '登录工作台', 'primary')
  const error = element('p', '', 'notice')
  error.setAttribute('role', 'alert')
  error.hidden = true
  const form = loginForm()
  form.append(
    account.title,
    account.control,
    password.title,
    password.control,
    error,
    submit,
    element('small', '仅限内部成员使用　·　账号问题请联系管理员'),
  )
  form.onsubmit = async (event) => {
    event.preventDefault()
    if (submit.disabled) return
    account.control.readOnly = true
    password.control.readOnly = true
    submit.disabled = true
    submit.textContent = '正在验证登录信息…'
    error.hidden = true
    try {
      const destination = await login(account.control.value, password.control.value)
      welcome(true)
      announce()
      location.replace(destination)
    } catch (reason) {
      error.textContent = message(reason)
      error.hidden = false
      submit.disabled = false
      submit.textContent = '登录工作台'
      account.control.readOnly = false
      password.control.readOnly = false
      if (!account.control.value.trim()) account.control.focus()
      else password.control.focus()
    } finally {
      password.control.value = ''
    }
  }
  root.replaceChildren(preferences(), form)
}

function loginForm() {
  const head = element('header', '', 'brand')
  head.append(element('span', '', 'logo'), element('h1', '智能标书工作台'))
  const form = element('form', '', 'login-card')
  form.method = 'post'
  form.noValidate = true
  form.append(head, element('p', '请使用管理员分配的内部账号登录智能标书工作台。'))
  return form
}
