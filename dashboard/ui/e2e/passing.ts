import type { Page } from '@playwright/test'

/**
 * 저장소 display.json은 「지나갑니다」가 꺼져 있다(timing.passing_s 0). 데모도 그 설정을 따르므로,
 * 창을 보는 시험은 서버 내용 응답의 passing_s만 켜서 넘긴다(저장소 파일은 그대로). 시험이 내용을 따로 가로채면 그쪽이 앞선다
 */
export async function passingOn(page: Page) {
  await page.route('**/api/v1/display/content', async route => {
    const response = await route.fetch()
    const body = await response.json()
    if (body?.timing?.passing_s === 0) body.timing.passing_s = 8
    await route.fulfill({ response, json: body })
  })
}
