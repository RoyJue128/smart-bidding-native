// 定义预览定位数据和原图到视口的坐标换算。
// 不解析招标内容，不推断所属组织、实际页码或权限。
export interface Anchor {
  readonly projectId: string
  readonly anchorId: string
  readonly revision: number
}

export interface BoundingBox {
  readonly x0: number
  readonly y0: number
  readonly x1: number
  readonly y1: number
}

export interface WatermarkedPage {
  readonly anchorId: string
  readonly revision: number
  readonly page: number
  readonly bbox: BoundingBox
  readonly imageBase64: string
}

/** 输入归一化行框，返回是否完全在页内且有面积。非有限值返回 false，不抛异常。 */
export function isPageBox({ x0, y0, x1, y1 }: BoundingBox): boolean {
  return 0 <= x0 && x0 < x1 && x1 <= 1 && 0 <= y0 && y0 < y1 && y1 <= 1
}

/** 输入与页面绑定的有效行框，返回随图像同尺度缩放的百分比定位。无业务异常。 */
export function highlightStyle(box: BoundingBox) {
  const percent = (ratio: number) => `${ratio * 100}%`
  return {
    left: percent(box.x0),
    top: percent(box.y0),
    width: percent(box.x1 - box.x0),
    height: percent(box.y1 - box.y0),
  }
}
