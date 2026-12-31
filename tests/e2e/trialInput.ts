// 从匿名标准输入接收当前栈专属账号，拒绝外部来源。
import { readFileSync } from 'node:fs'

import type { Trial } from './reviewStack'
const keys = ['origin', 'account', 'password', 'project', 'control', 'clean'] as const

function valid(data: unknown): data is Trial {
  if (data === null || typeof data !== 'object' || Array.isArray(data)) return false
  return (
    Object.keys(data).length === keys.length &&
    keys.every((key) => {
      const item: unknown = Object.getOwnPropertyDescriptor(data, key)?.value
      return typeof item === 'string' && item.length > 0
    })
  )
}

/** 返回回环样本，出错不得展示输入。 */
export function input(): Trial {
  const d: unknown = JSON.parse(readFileSync(0, 'utf8'))
  if (!valid(d)) throw Error('缺少本轮参数')
  if (!/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(d.origin) || new URL(d.origin).origin !== d.origin)
    throw Error('仅限回环')
  if (!d.account.endsWith('@example.com') || d.password.length < 12 || !/^\d+$/.test(d.project))
    throw Error('需要本轮合成样本')
  return d
}
