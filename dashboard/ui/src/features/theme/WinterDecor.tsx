import { useMemo, type CSSProperties } from 'react'
import { snowflakes } from './theme'

/**
 * 겨울(크리스마스) 꾸밈 조각. 모두 장식이라 aria-hidden이고 누를 수 없다(pointer-events:none).
 * 움직임은 CSS(transform·opacity)만 쓰고, 움직임을 줄이는 설정이면 멈춘다 (style.css 「겨울 꾸밈」).
 */

/** 전구 줄: 칸마다 늘어진 전선 한 토막과 가운데 전구 하나. 색은 빨강·금색·흰색·연두가 차례로 */
export function Garland({ count, className }: { count: number; className: string }) {
  return <div className={`winter-garland ${className}`} aria-hidden="true" data-testid="winter-garland"
    style={{ gridTemplateColumns: `repeat(${count}, 1fr)` }}>
    {Array.from({ length: count }, (_, i) => <span key={i}><i /></span>)}
  </div>
}

/** 브랜드 「L」 위에 비스듬히 얹는 산타 모자 */
export function SantaHat({ className }: { className: string }) {
  return <svg className={`winter-hat ${className}`} viewBox="0 0 40 34" aria-hidden="true" data-testid="winter-hat">
    <path className="winter-hat-cap" d="M5 26 C8 12 18 3 30 5 C34 6 36 10 35 15 C31 11 26 11 24 15 C22 19 26 23 33 26 Z" />
    <rect className="winter-hat-fur" x="2" y="24" width="34" height="8" rx="4" />
    <circle className="winter-hat-fur" cx="34" cy="17" r="4.5" />
  </svg>
}

/** 내리는 눈. 부모 안에서 위에서 아래로 (부모가 높이 --snow-h를 정하고 넘치는 것을 자른다) */
export function Snowfall({ count, seed, className }: { count: number; seed: number; className: string }) {
  const flakes = useMemo(() => snowflakes(count, seed), [count, seed])
  return <div className={`winter-snow ${className}`} aria-hidden="true" data-testid="winter-snow">
    {flakes.map((f, i) => <i key={i} style={{
      left: `${f.left * 100}%`, '--top': f.top, '--size': f.size, '--drift': `${f.drift}px`,
      animationDuration: `${f.duration}s`, animationDelay: `${f.delay}s`,
    } as CSSProperties} />)}
  </div>
}

/** 「LIMBO가 지나갑니다」 카드의 종 (겨울 꾸밈일 때 스피커 대신) */
export function BellIcon({ className }: { className: string }) {
  return <svg className={className} viewBox="0 0 24 24" aria-hidden="true" data-testid="winter-bell">
    <path d="M12 3a1.5 1.5 0 0 1 1.5 1.5v.6A6 6 0 0 1 18 11v4l2 2.5H4L6 15v-4a6 6 0 0 1 4.5-5.9v-.6A1.5 1.5 0 0 1 12 3z" />
    <path d="M9.5 19.5a2.5 2.5 0 0 0 5 0z" />
  </svg>
}
