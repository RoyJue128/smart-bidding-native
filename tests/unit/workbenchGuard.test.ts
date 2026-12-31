// 用进程内传输桩检查同轮首账失败后持续阻断，绝不监听或访问真实接收器。
// 仅验证实例状态和默认私有入口，不能代替独立台账和权限联调。
import { deepStrictEqual, equal, rejects } from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import http from 'node:http'
import { syncBuiltinESMExports } from 'node:module'
import { test } from 'node:test'

import { runOutboundProbe } from '../../apps/web/src/adapters/guard.ts'

test('首账失败后同一进程不能通过新调用解除熔断，并发也不得开启第二笔', async (context) => {
  const paths: string[] = []
  const original = process.env.M0_RECEIVER_URL
  const request = context.mock.method(
    http,
    'request',
    (options: { path: string }, incoming: (reply: object) => void) => {
      paths.push(options.path)
      const response = new EventEmitter()
      return Object.assign(new EventEmitter(), {
        end: () =>
          queueMicrotask(() =>
            incoming(Object.assign(response, { statusCode: 503, resume: () => response.emit('end') })),
          ),
      })
    },
  )
  try {
    syncBuiltinESMExports()
    process.env.M0_RECEIVER_URL = 'http://127.0.0.1:8123'
    deepStrictEqual(await runOutboundProbe('offline'), { executed: 0, requests: 0 })
    const first = runOutboundProbe('ledger_failure')
    await rejects(runOutboundProbe('outbound_ok'), /已阻断/)
    deepStrictEqual(await first, { executed: 0, requests: 0 })
    await rejects(runOutboundProbe('outbound_ok'), /已阻断/)
    equal(paths.length, 1)
    deepStrictEqual(paths, ['/ledger'])
  } finally {
    if (original === undefined) delete process.env.M0_RECEIVER_URL
    else process.env.M0_RECEIVER_URL = original
    request.mock.restore()
    syncBuiltinESMExports()
  }
})
