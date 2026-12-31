// 协调后台任务的项目过滤和带版本写入。刷新始终读取持久队列。
// 不自行推进进度或应用迟到结果，实际权限及租约由后端复核。
import { type Action, controls, type Job, type JobsPort, PublicError } from '../domain/viewState.ts'
import { submission } from './projects.ts'

export type { Action, Job } from '../domain/viewState.ts'
export { controls } from '../domain/viewState.ts'

/** 输入队列端口，返回续读和任务操作。版本过期、非法状态或服务拒绝时操作失败。 */
export function createJobs(api: JobsPort) {
  const change = submission(
    ({ id, revision, action }: { id: number; revision: number; action: Action }, requestId) =>
      api.control(id, action, { requestId, revision }),
  )
  return {
    async list(project?: number) {
      const rows = await api.jobs()
      return project === undefined ? rows : rows.filter((row) => row.project === project)
    },
    async change(job: Job, action: Action) {
      const allowed = controls(job)
      if (!(action === 'retries' ? allowed.retry : allowed.cancel))
        throw new PublicError('任务已变化，请刷新后核对进度。')
      return change({ id: job.id, revision: job.revision, action })
    },
  }
}
