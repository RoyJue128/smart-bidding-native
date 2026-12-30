// 开放参数只测试格式和范围。投标限价与废标结论仍由服务端判断。
// 所有比例样本为十进制文本，不使用浮点报价运算。
import { equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import { parseRules, warningDays } from '../../apps/web/src/domain/rules.ts'

test('预警天数只接受 1–730 的十进制整数，拒绝空串、小数、越界和科学计数法', () => {
  for (const value of ['0', '731', '91.2', '1e2', '', '-4', '12天'])
    throws(() => warningDays(value), /1–730/)
  equal(warningDays('1'), 1)
  equal(warningDays('730'), 730)
})

test('限价提醒保留精确小数，星号与关键页非空、去重、不得提交公式', () => {
  const rule = {
    revision: 0,
    certWarnDays: 730,
    starSymbols: ['★'],
    limitWarnPct: '50',
    requiredContractPages: ['scope'],
  }
  for (const limitWarnPct of ['50', '99.99', '100.00'])
    equal(parseRules({ ...rule, limitWarnPct }).limitWarnPct, limitWarnPct)
  for (const limitWarnPct of ['49.99', '100.01', '50.001', '50e0', '0', '1+99'])
    throws(() => parseRules({ ...rule, limitWarnPct }))
  for (const change of [
    { starSymbols: [] },
    { starSymbols: ['★', '★'] },
    { starSymbols: ['!'] },
    { requiredContractPages: [] },
    { requiredContractPages: ['date', 'date'] },
    { requiredContractPages: ['invalid'] },
  ])
    throws(() => parseRules({ ...rule, ...change }))
})
