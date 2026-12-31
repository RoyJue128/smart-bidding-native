// 阶段二输入与回显边界，使用合成数据，不解析实际文件。
// 服务端才负责计价和规则裁决，前端不能把处理记录当作消除风险。
import { equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import {
  draftOffer,
  fixed,
  priceRows,
  reasonText,
  riskLabel,
  sheetMime,
  trialInput,
} from '../../apps/web/src/domain/priceInput.ts'

test('定点字段保留输入精度和尾零，不接受指数、超位、舍入或非十进制值', () => {
  for (const raw of ['0.01', '1.00', '9999999999.99']) equal(fixed('quantity', raw), raw)
  for (const raw of ['0.0001', '46.0000', '9999999999.9999']) equal(fixed('unit', raw), raw)
  for (const invalid of [
    '-1',
    'NaN',
    'Infinity',
    '2e4',
    ' +2',
    '0x21',
    '1,000',
    '',
    '3.14159',
    '10000000000.00',
  ])
    throws(() => fixed('unit', invalid))
  throws(() => fixed('quantity', '1.001'))
})

test('上传只接受白名单内非空报价表，20 MiB 边界按原件计算', () => {
  const file = { name: '演示.CSV', size: 20 * 1024 * 1024, type: 'text/csv' }
  equal(sheetMime(file), 'text/csv')
  equal(sheetMime({ ...file, name: '演示.xls', type: '' }), 'application/vnd.ms-excel')
  equal(
    sheetMime({ ...file, name: '演示.xlsx', type: '' }),
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  )
  for (const change of [
    { name: '演示.xlsm' },
    { name: '../演示.csv' },
    { name: '演示.csv.pdf' },
    { type: 'application/pdf' },
    { size: 0 },
    { size: file.size + 1 },
  ])
    throws(() => sheetMime({ ...file, ...change }))
})

test('暂不响应按去除首尾空白后的文本校验，七字拒绝，八字可提交，说明不得留空', () => {
  throws(() => reasonText('defer', '  尚未核实来源页  '))
  equal(reasonText('defer', '  证明材料尚待补充  '), '证明材料尚待补充')
  throws(() => reasonText('note', '  '))
})

test('补件、历史引用、暂缓或人工说明不能改变服务端风险', () => {
  for (const action of ['asset', 'history', 'defer', 'note'] as const) {
    equal(riskLabel('red', action).includes('废标'), true)
    equal(riskLabel('amber', action).includes('待'), true)
  }
  equal(riskLabel('green', null).includes('已满足'), true)
})

test('七行报价、整机和配件保持角色、行序及精度，错行提示位置且不产生小计', () => {
  const regular = ['230', '54', '68', '18', '7', '45', '40'].map((unitPriceWan, index) => ({
    itemName: '设备' + index,
    qty: '1',
    unitPriceWan,
    role: 'item' as const,
  }))
  const rows = [
    ...regular,
    { itemName: '整机', qty: '1.00', unitPriceWan: '46.0000', role: 'whole' as const },
    { itemName: '备件', qty: '1', unitPriceWan: '52.44', role: 'part' as const },
  ]
  const result = priceRows(rows)
  equal(result.length, 9)
  equal(result[7]?.unitPriceWan, '46.0000')
  equal(result[8]?.role, 'part')
  equal(Object.hasOwn(result[8] ?? {}, 'subtotalWan'), false)
  throws(
    () => priceRows([...regular, { itemName: '设备', qty: '1', unitPriceWan: '12.34156', role: 'item' }]),
    /第 8 行/,
  )
})

test('数量与技术数值正数，单价和缺漏金额可为零。整机不重复，理由不靠空白凑字数', () => {
  const line = { itemName: '体验机', role: 'whole' as const, qty: '1', unitPriceWan: '0' }
  const input = {
    rows: [line],
    parameters: [{ key: 'powerW' as const, value: '750.00' }],
    omittedWan: '0.00',
    roundingAccepted: false,
  }
  equal(draftOffer(input).parameters[0]?.value, '750.00')
  for (const entry of [
    { rows: [{ ...line, qty: '0.00' }] },
    { rows: [line, line] },
    { omittedWan: '1.001' },
    { parameters: [{ key: 'windMs' as const, value: '0' }] },
  ])
    throws(() => draftOffer({ ...input, ...entry }))
  throws(() => reasonText('defer', '尚 未 核 实 来 源 页'))
})

test('基准价和报价序列二选一，零分母和指数表达式被拒绝，不预估分数', () => {
  equal(trialInput('benchmark', '472.000000').benchmarkWan, '472.000000')
  equal(trialInput('bids', '460,462.00\n478').validBidsWan?.join('/'), '460/462.00/478')
  for (const raw of ['0', '0.000', '1e2', '', '-1']) throws(() => trialInput('benchmark', raw))
})
