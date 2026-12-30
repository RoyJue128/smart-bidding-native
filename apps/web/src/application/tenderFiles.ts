// 文件提交按选择对象区分同名文件。未确认回执前只在内存留一次请求号。
// 不读取文件正文，不按文件名推断补遗已经落库，内容去重由服务端执行。
import { submission } from './projects.ts'

/** 输入实际写入端口，返回单次并发提交器。同一对象重试沿用请求号，异参并发或服务拒绝时抛公开错误。 */
export function fileSubmission<Input extends { file: File }, Output>(
  write: (input: Input, requestId: string) => Promise<Output>,
) {
  const selected = new WeakMap<File, number>()
  let sequence = 0
  const send = submission(({ input }: { input: Input; sequence: number }, key) => write(input, key))
  return (input: Input) => {
    const number = selected.get(input.file) ?? ++sequence
    selected.set(input.file, number)
    return send({ input, sequence: number })
  }
}
