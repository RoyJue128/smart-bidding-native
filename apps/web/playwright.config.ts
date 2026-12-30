// 仅驱动本机隔离夹具，实际 origin 和授权上下文由用例注入。
// 不启动共享服务，不持久化会话、追踪、截图或视频。
import type { PlaywrightTestConfig } from '@playwright/test'

export default {
  testDir: '../../tests/e2e',
  outputDir: './build/playwright',
  workers: 1,
  fullyParallel: false,
  retries: 0,
  forbidOnly: true,
  reporter: 'line',
  use: {
    browserName: 'chromium',
    launchOptions: { chromiumSandbox: true },
    locale: 'zh-CN',
    viewport: { width: 1440, height: 900 },
    trace: 'off',
    screenshot: 'off',
    video: 'off',
    serviceWorkers: 'block',
  },
} satisfies PlaywrightTestConfig
