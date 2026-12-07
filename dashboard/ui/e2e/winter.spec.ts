import { expect, test, type Locator, type Page } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { passingOn } from './passing'

// 겨울(크리스마스) 꾸밈: display.json "theme": "winter" (데모는 ?theme=winter로 미리 본다). ui/DESIGN.md §6
const screen = (page: Page) => page.getByTestId('display-screen')

/** QR 한가운데를 눌렀을 때 맞는 것이 QR 자체인지 (장식이 QR을 가리지 않는지) */
const qrOnTop = (qr: Locator) => qr.evaluate(svg => {
  const box = svg.getBoundingClientRect()
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2)
  return !!hit && svg.contains(hit)
})

test('winter display demo: lights, hat, snow behind the cards, bell on passing, QR never covered', async ({ page }) => {
  test.setTimeout(90000)
  await passingOn(page)   // 저장소 display.json은 「지나갑니다」 꺼짐. 종을 보려고 켠다
  mkdirSync('../artifacts', { recursive: true })
  await page.setViewportSize({ width: 1920, height: 1080 })
  await page.goto('/display?demo&theme=winter')
  await expect(screen(page)).toHaveAttribute('data-theme', 'winter')
  await expect(page.getByTestId('winter-garland').locator('i')).toHaveCount(24)
  await expect(page.getByTestId('winter-hat')).toBeVisible()
  await expect(page.getByTestId('winter-snow').locator('i')).toHaveCount(36)
  // 눈은 카드 뒤 층: 큰 QR 한가운데에는 QR이 있다
  const qr = page.getByTestId('display-qr')
  expect(await qrOnTop(qr)).toBe(true)
  expect(await page.getByTestId('winter-snow').evaluate(el => getComputedStyle(el).zIndex)).toBe('-1')
  // 「지나갑니다」는 종 아이콘 (데모 로봇이 3 s에 출발)
  await expect(page.getByTestId('display-passing')).toBeVisible({ timeout: 8000 })
  await expect(page.getByTestId('winter-bell')).toBeVisible()
  await page.waitForTimeout(800)
  await page.screenshot({ path: '../artifacts/display-winter-passing.png' })
  await expect(page.getByTestId('display-passing')).toHaveCount(0, { timeout: 8000 })
  await page.waitForTimeout(800)
  await page.screenshot({ path: '../artifacts/display-winter-location.png' })
  // 팜플렛은 위 72 px만 가린다는 약속이라 전구 줄을 뺀다. 작은 QR도 가리지 않는다
  await expect(screen(page)).toHaveAttribute('data-scene', 'slides', { timeout: 16000 })
  await expect(page.getByTestId('winter-garland')).toBeHidden()
  expect(await qrOnTop(page.getByTestId('display-mini-qr').getByTestId('display-qr'))).toBe(true)
  // ⑤ 나무
  await expect(screen(page)).toHaveAttribute('data-scene', 'eco', { timeout: 30000 })
  await expect(page.getByTestId('winter-garland')).toBeVisible()
  expect(await qrOnTop(page.getByTestId('display-mini-qr').getByTestId('display-qr'))).toBe(true)
  await page.waitForTimeout(800)
  await page.screenshot({ path: '../artifacts/display-winter-eco.png' })
})

test('winter decorations hold still when the viewer asks for less motion, and are gone without the theme', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/display?demo&theme=winter')
  const flake = page.getByTestId('winter-snow').locator('i').first()
  expect(await flake.evaluate(el => getComputedStyle(el).animationName)).toBe('none')
  expect(await page.getByTestId('winter-garland').locator('i').first().evaluate(el => getComputedStyle(el).animationName)).toBe('none')
  // 모르는 꾸밈 이름이나 꾸밈 없음이면 장식이 하나도 없다 (데모 주소의 theme이 서버 설정보다 앞선다)
  for (const url of ['/display?demo&theme=none', '/display?demo&theme=summer', '/visitor?demo&theme=none']) {
    await page.goto(url)
    await expect(page.getByTestId(url.startsWith('/display') ? 'display-hud' : 'visitor-count')).toBeVisible()
    await expect(page.locator('[data-theme]')).toHaveCount(0)
    for (const id of ['winter-garland', 'winter-hat', 'winter-snow']) await expect(page.getByTestId(id)).toHaveCount(0)
  }
})

test('demo screens follow the server setting: the repository display.json turns winter on', async ({ page, request }) => {
  expect((await (await request.get('/api/v1/visitor/state')).json()).theme).toBe('winter')
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/display?demo')
  await expect(screen(page)).toHaveAttribute('data-theme', 'winter')
  await expect(page.getByTestId('display-demo')).toBeVisible()          // 데이터는 그대로 가상
  await page.goto('/visitor?demo')
  await expect(page.locator('.visitor')).toHaveAttribute('data-theme', 'winter')
  await expect(page.getByTestId('visitor-count')).toHaveText('LIMBO 2대 운행 중')
})

test('winter visitor page on a phone: snow and lights in the header, greeting, map and list untouched', async ({ page }) => {
  mkdirSync('../artifacts', { recursive: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/visitor?demo&theme=winter')
  await expect(page.locator('.visitor')).toHaveAttribute('data-theme', 'winter')
  await expect(page.getByTestId('visitor-greeting')).toHaveText('즐거운 크리스마스 보내세요')
  await expect(page.getByTestId('winter-hat')).toBeVisible()
  await expect(page.getByTestId('winter-garland').locator('i')).toHaveCount(10)
  // 눈은 머리 띠 안에만
  const head = (await page.locator('.visitor-head').boundingBox())!
  const snow = (await page.getByTestId('winter-snow').boundingBox())!
  expect(snow.y + snow.height).toBeLessThanOrEqual(head.y + head.height + 1)
  await expect(page.getByTestId('visitor-count')).toHaveText('LIMBO 2대 운행 중')
  await expect(page.getByTestId('visitor-robot')).toHaveCount(3)
  // 가로로 넘치지 않는다 (모자·전구가 화면 밖으로 밀지 않게)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.waitForTimeout(500)
  await page.screenshot({ path: '../artifacts/visitor-winter-390.png', fullPage: true })
})
