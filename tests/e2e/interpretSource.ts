// 核对真实预览页和预标的第二包限价位置，禁止使用替代图片。
// 只读取当前锚点绑定的框及图片，不保存正文、截图或身份信息。
import { expect, type Locator, type Response } from '@playwright/test'

const JOB_MS = 180_000

/** 检查预览响应、页面绑定和实际高亮位置。缺少图片或高亮即失败。 */
export async function matchPage(panel: Locator, reply: Response) {
  expect(reply.status()).toBe(200)
  expect(reply.headers()['cache-control']).toContain('no-store')
  const input: unknown = await reply.json()
  if (
    !input ||
    typeof input !== 'object' ||
    !('imageBase64' in input) ||
    typeof input.imageBase64 !== 'string'
  )
    throw Error('原文预览缺少水印页')
  const search = new URL(reply.url()).searchParams
  const anchorId = search.get('anchorId')
  const revision = search.get('revision')
  if (!anchorId || !revision) throw Error('原文定位缺少锚点或版本')
  expect(input).toMatchObject({ page: 4, anchorId, revision: Number(revision) })
  const figure = panel.locator('figure')
  await expect(figure).toHaveAttribute('data-anchor', anchorId)
  await expect(figure).toHaveAttribute('data-revision', revision)
  const image = panel.getByRole('img', { name: '带水印原文第 4 页' })
  await expect(image).toBeVisible({ timeout: JOB_MS })
  await expect(image).toHaveAttribute('data-testid', 'preview-page')
  await expect
    .poll(() =>
      image.evaluate(
        (node, encoded) =>
          node instanceof HTMLImageElement &&
          node.complete &&
          node.naturalWidth > 0 &&
          node.src === 'data:image/png;base64,' + encoded,
        input.imageBase64,
      ),
    )
    .toBe(true)
  const box = await image.boundingBox()
  const overlay = await panel.getByTestId('preview-highlight').boundingBox()
  if (!box || !overlay) throw Error('未显示原文高亮')
  const center = (overlay.y + overlay.height / 2 - box.y) / box.height
  expect(center).toBeGreaterThan(0.25)
  expect(center).toBeLessThan(0.37)
}
