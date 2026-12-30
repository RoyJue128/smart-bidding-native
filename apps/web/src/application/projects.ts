// 组装工作区导航、过滤和建项。对同一次写入重放相同请求号。
// 阶段跳转始终经过服务端校验，客户端不执行阶段变更。
import { type Filter, type ProjectsPort, PublicError } from '../domain/viewState.ts'

export type { Filter, Project, Stage } from '../domain/viewState.ts'
export { countdown, stageLabel, STAGES, stageState } from '../domain/viewState.ts'

/** 输入写入函数，返回局部单飞提交器。未确认的同内容重试沿用请求号，异参并发抛公开错误。 */
export function submission<Input, Output>(write: (value: Input, requestId: string) => Promise<Output>) {
  let previous: string | undefined
  let requestId = ''
  let pending: Promise<Output> | undefined
  return (value: Input): Promise<Output> => {
    const key = JSON.stringify(value)
    if (pending)
      return key === previous ? pending : Promise.reject(new PublicError('正在提交，请稍后再试。'))
    if (key !== previous) requestId = crypto.randomUUID()
    previous = key
    pending = write(value, requestId)
      .then((result) => {
        previous = undefined
        return result
      })
      .finally(() => {
        pending = undefined
      })
    return pending
  }
}

/** 输入项目端口，返回仅能搜索、创建和核验阶段的用例。访问、版本和校验错误向上传递。 */
export function createProjects(api: ProjectsPort) {
  const submit = submission(async (form: { title: string; deadline: string | null }, requestId) => {
    const receipt = await api.create({ ...form, requestId })
    return receipt.id
  })
  return {
    list: (keyword = '', status: Filter = 'all') => api.list(keyword.trim(), status),
    create: (title: string, deadline: string | null) => submit({ title: title.trim(), deadline }),
    async enter(id: number, stage: number) {
      await api.project(id, stage)
      return '/projects/' + id + '/stages/' + stage
    },
  }
}
