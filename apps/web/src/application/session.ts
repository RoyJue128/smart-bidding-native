// 负责会话入口、工作台首屏和设置写入的请求次序。
// 身份只来源于当前会话，不读取浏览器凭据，不保存登录表单。
import {
  type Ledger,
  type Login,
  type Member,
  type Mode,
  parseRoute,
  PublicError,
  READ_FAILED,
  type WorkbenchPort,
} from '../domain/viewState.ts'
import { createJobs } from './jobs.ts'
import { createProjects, submission } from './projects.ts'

export type { Entry, Ledger, Member, Mode, Route } from '../domain/viewState.ts'
export { isOffline } from '../domain/viewState.ts'

/** 输入未知错误，只返回本地定义的提示。网络和解析异常统一脱敏，不外抛。 */
export function message(error: unknown) {
  return error instanceof PublicError ? error.message : READ_FAILED
}

/** 输入同源登录端口，返回登录操作。只接受账号、密码，认证失败返回公开异常。 */
export function signIn(login: (form: Login) => Promise<Member>) {
  return async (account: string, password: string) => {
    await login({ account: account.trim(), password })
    return '/projects'
  }
}

/** 输入受保护端口和当前路径，返回本页面所需用例。成员、项目或设置不可读时拒绝首屏。 */
export function createSession(api: WorkbenchPort, path: string) {
  const projects = createProjects(api)
  const save = submission(({ offline, revision }: { offline: boolean; revision: number }, requestId) =>
    api.save({ offline, revision, requestId }),
  )
  return {
    projects,
    jobs: createJobs(api),
    async load() {
      const route = parseRoute(path)
      const member = await api.current()
      const [mode, recent, project] = await Promise.all([
        api.mode(),
        projects.list(),
        route.page === 'workspace' ? api.project(route.id, route.stage) : undefined,
      ])
      return { member, mode, route, recent, project }
    },
    logout: (member: Member) => api.logout(member.id),
    async toggle(mode: Mode) {
      await save({ offline: !mode.offline, revision: mode.revision })
      return api.mode()
    },
    records: (kind: Ledger, days: number) => api.records(kind, days),
  }
}
export type Session = ReturnType<typeof createSession>
export type Snapshot = Awaited<ReturnType<Session['load']>>
