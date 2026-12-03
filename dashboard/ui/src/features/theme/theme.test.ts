import { describe, expect, it } from 'vitest'
import { pickTheme, snowflakes } from './theme'

describe('season theme', () => {
  it('takes the server value, or the address in the demo, and ignores unknown names', () => {
    expect(pickTheme('winter', false, '')).toBe('winter')
    expect(pickTheme(null, false, '?theme=winter')).toBeNull()          // 실제 화면은 주소로 켤 수 없다 (운영자가 display.json으로)
    expect(pickTheme('summer', false, '')).toBeNull()
    expect(pickTheme(undefined, false, '')).toBeNull()                   // 예전 서버
    expect(pickTheme('winter', true, '?demo')).toBeNull()                // 데모 상태(가상)의 값은 보지 않는다
    expect(pickTheme(null, true, '?demo&theme=winter')).toBe('winter')
    expect(pickTheme(null, true, '?demo', 'winter')).toBe('winter')      // 데모도 서버 설정을 따른다
    expect(pickTheme(null, true, '?demo&theme=none', 'winter')).toBeNull() // 주소가 서버 설정보다 앞선다
    expect(pickTheme(null, true, '?demo', 'summer')).toBeNull()
    expect(pickTheme(null, true, '?demo&theme=Winter')).toBeNull()
  })

  it('makes the same snowflakes every time, spread across the width', () => {
    const flakes = snowflakes(24, 11)
    expect(flakes).toHaveLength(24)
    expect(snowflakes(24, 11)).toEqual(flakes)
    expect(snowflakes(24, 12)).not.toEqual(flakes)
    flakes.forEach((f, i) => {
      expect(f.left).toBeGreaterThanOrEqual(i / 24)                      // 칸마다 하나씩 (한쪽에 몰리지 않게)
      expect(f.left).toBeLessThan((i + 1) / 24)
      expect(f.top).toBeGreaterThanOrEqual(0)
      expect(f.top).toBeLessThanOrEqual(1)
      expect(f.delay).toBeLessThanOrEqual(0)
      expect(-f.delay).toBeLessThanOrEqual(f.duration)
      expect(f.duration).toBeGreaterThanOrEqual(9)
    })
  })
})
