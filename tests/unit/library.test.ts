// 按 P2 文件边界、置信度和分类行为独立列例。
// 合成元数据只检验交互预检，服务端仍校验文件内容和归属。
import { deepStrictEqual, equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import {
  assetMatches,
  type AssetRow,
  assetTotals,
  CATEGORIES,
  confidence,
  fileHint,
  selectedRow,
} from '../../apps/web/src/domain/library.ts'
import { parseRoute } from '../../apps/web/src/domain/viewState.ts'

const MB = 1024 * 1024
const PDF = { name: '扫描件.PDF', type: 'application/pdf', size: 50 * MB }
const IMAGE = { name: '复核.jpeg', type: 'image/jpeg', size: 20 * MB }

test('工作台从五分类资料入口进入，不能从 URL 注入签名或文件路径', () => {
  equal(parseRoute('/kb').page, 'library')
  equal(Object.keys(CATEGORIES).length, 5)
  throws(() => parseRoute('/kb/1'))
})

test('文档与图片均包含大小上界，历史投标书只接受成品文档', () => {
  for (const file of [PDF, IMAGE]) {
    equal(fileHint(file, 'library'), '')
    for (const size of [file.size + 1, 0, -1, Number.NaN])
      equal(Boolean(fileHint({ ...file, size }, 'library')), true)
  }
  equal(fileHint(PDF, 'history'), '')
  equal(
    fileHint(
      {
        ...PDF,
        name: '成品.docx',
        type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      },
      'history',
    ),
    '',
  )
  for (const file of [
    IMAGE,
    { ...PDF, name: 'a.doc' },
    { ...PDF, name: 'a.pdf.js' },
    { ...PDF, type: 'text/html' },
    { ...PDF, name: '../a.pdf' },
  ])
    equal(Boolean(fileHint(file, 'history')), true)
})

test('OCR 比例按原始值判别，缺置信度不视为通过，展示不把低置信度进位到 85%', () => {
  deepStrictEqual(confidence(null), { warn: true, label: '未提供置信度' })
  deepStrictEqual(confidence('0'), { warn: true, label: '0%' })
  deepStrictEqual(confidence('0.8499'), { warn: true, label: '84.99%' })
  deepStrictEqual(confidence('0.85'), { warn: false, label: '85%' })
  deepStrictEqual(confidence('1.0'), { warn: false, label: '100%' })
  equal(confidence('0.849999').warn, true)
  for (const invalid of ['1.01', '-1', '', 'NaN', '0.1e3']) throws(() => confidence(invalid))
})

test('跨类预警、名称搜索与侧栏去重使用服务端状态，删除或过滤后不保留旧详情', () => {
  const base: AssetRow = {
    id: 1,
    title: '证照',
    category: '企业信息与证照',
    revision: 2,
    expiry: 'valid',
    missing: [],
    review: false,
  }
  const due: AssetRow = { ...base, id: 2, expiry: 'expiring', review: true }
  const missing: AssetRow = {
    ...base,
    id: 3,
    title: 'PERF-006',
    category: '业绩合同',
    missing: ['供货范围页'],
    review: true,
  }
  const rows = [base, due, missing, { ...base, id: 4, expiry: 'expired' as const }]
  deepStrictEqual(assetTotals(rows), { total: 4, expiring: 1, expired: 1, pending: 2, warnings: 3 })
  equal(assetMatches(missing, base.category, 'current', ''), false)
  equal(assetMatches(missing, base.category, 'missing', 'perf'), true)
  equal(assetMatches(base, base.category, 'warnings', ''), false)
  equal(assetMatches(due, base.category, 'expiring', ''), true)
  equal(assetMatches(due, base.category, 'expired', ''), false)
  equal(selectedRow(rows, 2), due)
  equal(selectedRow([missing], 2), missing)
  equal(selectedRow([], 2), undefined)
})
