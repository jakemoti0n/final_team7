/**
 * 계절 꾸밈 (방문자 안내 /visitor, 로봇 하단 디스플레이 /display). 운영자가 display.json의 "theme"으로 켜고 끈다.
 * 서버는 GET /api/v1/visitor/state의 theme으로 알려 주고, 데모(?demo)는 서버가 없으므로 주소의 ?theme=winter로 미리 본다.
 * 장식만 더하고 내용·순환·상태 색은 바꾸지 않는다 (ui/DESIGN.md §6 「겨울 꾸밈」).
 */
export type Theme = 'winter'
const THEMES: readonly string[] = ['winter']

/** 지금 쓸 꾸밈. 모르는 값이면 꾸밈 없음 (예전·새 서버가 다른 이름을 보내도 화면이 깨지지 않게) */
export function pickTheme(stateTheme: unknown, demo: boolean, search: string): Theme | null {
  const value = demo ? new URLSearchParams(search).get('theme') : stateTheme
  return typeof value === 'string' && THEMES.includes(value) ? value as Theme : null
}

/** 눈송이 하나. left·top은 0~1 비율(멈춘 화면에서의 자리), size px, delay·duration 초(delay는 음수라 처음부터 흩어져 내린다), drift px */
export interface Snowflake { left: number; top: number; size: number; delay: number; duration: number; drift: number }

/** 고정 시드로 만든 눈송이 n개. 매번 같은 자리라 스크린샷·시험이 흔들리지 않는다 */
export function snowflakes(n: number, seed = 7): Snowflake[] {
  let s = seed >>> 0
  const random = () => {   // mulberry32
    s = (s + 0x6d2b79f5) >>> 0
    let t = s
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
  const round = (v: number, d = 3) => Math.round(v * 10 ** d) / 10 ** d
  return Array.from({ length: n }, (_, i) => {
    const duration = round(9 + random() * 9, 1)
    return {
      // 칸을 고르게 나눈 뒤 칸 안에서만 흔들어 한쪽에 몰리지 않게
      left: round((i + 0.15 + random() * 0.7) / n),
      top: round(random()),
      size: round(0.6 + random() * 0.8, 2),
      delay: -round(random() * duration, 1),
      duration,
      drift: Math.round((random() - 0.5) * 60),
    }
  })
}
