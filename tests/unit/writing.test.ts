// 验证合成大纲的先序、边界和人工编辑保护。
// 不依赖服务端审核，不在浏览器代算金额或评分。
import { deepEqual, equal, throws } from 'node:assert/strict'
import { test } from 'node:test'

import {
  addChild,
  editable,
  fill,
  gaps,
  levels,
  move,
  paragraphs,
  pendingText,
  placeholders,
  removeBranch,
  sameBase,
} from '../../apps/web/src/domain/editorState.ts'
import type { Chapter } from '../../apps/web/src/domain/writing.ts'
const root: Chapter = {
  id: 'r-1',
  parent: '',
  title: '方案',
  mandatory: true,
  anchor: '1',
  scores: [],
  assets: [],
  mode: 'text',
}
const a: Chapter = { ...root, id: 'n-1', parent: root.id, mandatory: false, anchor: '', scores: ['s1'] }
const b = { ...a, id: 'n-2' }
const child = { ...a, id: 'n-3', parent: a.id }
const tree = [root, a, child, b]
test('评分映射去重，漏项、空标题、无来源均不算覆盖', () => {
  const pending = gaps([...tree, { ...b, id: 'n-4', title: '  ', scores: ['别包'] }], ['s1', 's2'])
  deepEqual(pending.missing, ['s2'])
  equal(pending.covered, 1)
  deepEqual(pending.empty, ['n-4'])
  equal(pending.complete, false)
  equal(gaps(tree, []).complete, false)
  equal(gaps(tree, ['s1']).complete, true)
})
test('有序树移动和删除携带子节点，锁定法定骨架、固定表和必答项', () => {
  deepEqual(levels(tree), [1, 2, 3, 2])
  deepEqual(move(tree, a, 1), [root, b, a, child])
  deepEqual(move([root, b, a, child], a, -1), tree)
  deepEqual(removeBranch(tree, a), [root, b])
  equal(editable(root), false)
  equal(editable({ ...a, mode: 'opening' }), false)
  equal(editable({ ...a, mandatory: true }), false)
  throws(() => removeBranch(tree, root))
  throws(() => move(tree, a, -1))
  throws(() => removeBranch([root, a, { ...child, mode: 'technical' }], a))
  throws(() => levels([root, a, b, child]))
  throws(() => levels([root, a, a]))
  throws(() => levels([root, child]))
})
test('仅按所选父节点添加二三级，拒绝越级、重复编号和伪造法定来源', () => {
  const id = 'u-' + 'a'.repeat(32)
  const next = addChild(tree, a, id)
  equal(next[3]?.parent, a.id)
  equal(next[3]?.anchor, '')
  equal(next[3]?.mandatory, false)
  throws(() => addChild(tree, child, id))
  throws(() => addChild(tree, a, 'r-2'))
  throws(() => addChild(next, a, id))
})
test('同名占位符精确定位，保留空白与特殊字符，正文已变或未填时拒绝', () => {
  const text = '  【待补充】\n【待补充：期限】【待补充】 '
  const marks = placeholders(text)
  equal(marks.length, 3)
  const last = marks.at(-1)
  if (!last) throw Error('未识别')
  equal(fill(text, last, '$&'), '  【待补充】\n【待补充：期限】$& ')
  throws(() => fill('已更改', last, '新值'))
  throws(() => fill(text, last, '  '))
  deepEqual(paragraphs('甲\n乙'), ['甲', '乙'])
})
test('迟到的候选不能覆盖人工稿，跨包、跨章、项目或正文版本变化必须人工核对', () => {
  const row = { id: a.id, human: '原文', version: 2, draft: '候选' }
  const ref = { id: 1, package: '2', revision: 5 }
  const edit = pendingText(ref, row, ' 人工稿\n')
  const arrived = { ...row, draft: '新建议' }
  equal(sameBase(edit, ref, arrived), true)
  equal(edit.text, ' 人工稿\n')
  for (const delta of [{ revision: 6 }, { package: '3' }, { id: 2 }])
    equal(sameBase(edit, { ...ref, ...delta }, row), false)
  for (const delta of [{ id: b.id }, { human: '别人已保存' }, { version: 3 }])
    equal(sameBase(edit, ref, { ...row, ...delta }), false)
})
