// 按预览契约检查页内行框和高亮区域，原点位于整页左上角。
// 只验证领域函数交付的百分比，浏览器排版和水印由联调用例核验。
import { deepStrictEqual, equal, match, ok } from 'node:assert/strict'
import { test } from 'node:test'

import { type BoundingBox, highlightStyle, isPageBox } from '../../apps/web/src/domain/anchor.ts'

const PAGE = { x0: 0, y0: 0, x1: 1, y1: 1 } as const
const FIELDS = ['x0', 'y0', 'x1', 'y1'] as const

test('整页可触及四条边，靠右下角的窄框仍有面积', () => {
  equal(isPageBox(PAGE), true)
  equal(isPageBox({ ...PAGE, x0: 1 - Number.EPSILON, y0: 1 - Number.EPSILON }), true)
  deepStrictEqual(highlightStyle(PAGE), { left: '0%', top: '0%', width: '100%', height: '100%' })
})

test('拒绝零宽、零高和单轴反向，不自动交换端点', () => {
  equal(isPageBox({ ...PAGE, x0: 0.5, x1: 0.5 }), false)
  equal(isPageBox({ ...PAGE, y0: 0.5, y1: 0.5 }), false)
  equal(isPageBox({ ...PAGE, x0: 0.75, x1: 0.25 }), false)
  equal(isPageBox({ ...PAGE, y0: 0.75, y1: 0.25 }), false)
})

test('有正面积但越过任一页边时拒绝，不裁切', () => {
  equal(isPageBox({ ...PAGE, x0: -Number.EPSILON }), false)
  equal(isPageBox({ ...PAGE, y0: -Number.EPSILON }), false)
  equal(isPageBox({ ...PAGE, x1: 1 + Number.EPSILON }), false)
  equal(isPageBox({ ...PAGE, y1: 1 + Number.EPSILON }), false)
})

for (const field of FIELDS) {
  test(`${field} 为非有限数时返回 false`, () => {
    for (const value of [NaN, Infinity, -Infinity]) {
      equal(isPageBox({ ...PAGE, [field]: value }), false, String(value))
    }
  })
}

// 用页面尺寸解读 CSS 百分比。只允许浮点换算误差，不允许提前舍入到整像素。
function checkPixels(percent: string, extent: number, expected: number) {
  match(percent, /^\d+(?:\.\d+)?%$/)
  const pixels = (Number(percent.slice(0, -1)) * extent) / 100
  ok(Math.abs(pixels - expected) < 1e-10, `${percent} × ${extent}px 应为 ${expected}px`)
}

function checkRegion(
  box: BoundingBox,
  width: number,
  height: number,
  expected: readonly [number, number, number, number],
) {
  const style = highlightStyle(box)
  checkPixels(style.left, width, expected[0])
  checkPixels(style.top, height, expected[1])
  checkPixels(style.width, width, expected[2])
  checkPixels(style.height, height, expected[3])
}

test('契约两页在原尺寸和半尺寸下保持行框位置与大小', () => {
  const first = { x0: 0.08, y0: 0.2, x1: 0.92, y1: 0.26 }
  const second = { x0: 0.08, y0: 0.1, x1: 0.92, y1: 0.16 }
  checkRegion(first, 400, 500, [32, 100, 336, 30])
  checkRegion(second, 400, 500, [32, 50, 336, 30])
  checkRegion(first, 200, 250, [16, 50, 168, 15])
  checkRegion(second, 200, 250, [16, 25, 168, 15])
})

test('左边缘在半像素前、正中和之后，右边缘均落在第 75 像素', () => {
  const fixed = { y0: 0.25, x1: 0.75, y1: 0.875 }
  checkRegion({ ...fixed, x0: 0.12499 }, 100, 150, [12.499, 37.5, 62.501, 93.75])
  checkRegion({ ...fixed, x0: 0.125 }, 100, 150, [12.5, 37.5, 62.5, 93.75])
  checkRegion({ ...fixed, x0: 0.12501 }, 100, 150, [12.501, 37.5, 62.499, 93.75])
})
