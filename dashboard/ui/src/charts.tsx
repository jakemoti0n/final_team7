import type { Waypoint } from './map'

// 홈 카드용 작은 도식들. 글 대신 모양으로 보여 주고, 읽어 주는 값은 aria-label에 둔다.
// 전부 SVG 하나씩이라 CSS 변수(--lime, --ink 등)로 색이 따라온다.

/** 노선도: 지점을 위에서 아래로 한 줄로 늘어놓고 로봇이 어느 두 지점 사이 어디쯤인지 표시.
 *  next = 다음 목표 번호, -1 = 전부 지남(완료), null = 모름 */
export function RouteLine({ waypoints, next, pose }: { waypoints: Waypoint[]; next: number | null; pose: { x: number; y: number } | null }) {
  const n = waypoints.length
  if (!n) return <p className="muted">경로가 없어요</p>
  const row = 10, x = 6                                  // 한 줄 높이·선 위치 (viewBox 단위)
  const ys = waypoints.map((_, i) => row * i + row / 2)
  let robotY: number | null = null, left: number | null = null
  if (pose && next != null && next >= 0 && next < n) {
    const prev = waypoints[(next - 1 + n) % n], target = waypoints[next]
    const whole = Math.hypot(target.x - prev.x, target.y - prev.y)
    left = Math.hypot(target.x - pose.x, target.y - pose.y)
    const frac = whole > 0 ? Math.min(1, Math.max(0, 1 - left / whole)) : 1
    const from = next === 0 ? ys[0] - row * .6 : ys[next - 1]  // 첫 지점으로 갈 때는 줄 위쪽에서 내려온다
    robotY = from + (ys[next] - from) * frac
  }
  const label = next != null && next >= 0 && next < n ? `다음 목표 ${waypoints[next].name} (${next + 1}/${n})${left != null ? `, ${left.toFixed(0)} m 남음` : ''}` : next === -1 ? `지점 ${n}개 모두 지남` : `지점 ${n}개`
  return <svg className="route-line" viewBox={`0 0 100 ${row * n}`} role="img" aria-label={label}>
    <line x1={x} y1={ys[0]} x2={x} y2={ys[n - 1]} className="line-track" />
    {waypoints.map((w, i) => { const tone = next == null ? '' : i === next ? 'next' : next === -1 || i < next ? 'passed' : ''
      return <g key={w.name} className={tone}>
        {w.type === 'stop' ? <rect x={x - 1.8} y={ys[i] - 1.8} width={3.6} height={3.6} rx={.6} /> : <circle cx={x} cy={ys[i]} r={1.8} />}
        <text x={x + 6} y={ys[i]} className="line-name" dominantBaseline="central">{w.name}</text>
        {i === next && left != null && <text x={98} y={ys[i]} className="line-note" textAnchor="end" dominantBaseline="central">{left.toFixed(0)} m 남음</text>}
      </g> })}
    {robotY != null && <g className="line-robot" transform={`translate(${x} ${robotY})`}><circle r={2.8} /><path d="M 0 1.5 L -1.5 -1 L 1.5 -1 Z" /></g>}
  </svg>
}

/** 진행 막대: 지난 지점 수 / 전체 */
export function ProgressBar({ done, total }: { done: number; total: number }) {
  const frac = total > 0 ? Math.min(1, done / total) : 0
  return <span className="progress-bar" role="img" aria-label={`${done} / ${total} 지점`}><i style={{ width: `${frac * 100}%` }} /></span>
}

/** 스파크라인: 최근 값들 (null은 끊긴 구간) */
export function Sparkline({ values, max, label }: { values: (number | null)[]; max: number; label: string }) {
  const w = 100, h = 28
  const step = values.length > 1 ? w / (values.length - 1) : w
  const y = (v: number) => h - 2 - Math.min(1, v / max) * (h - 4)
  const parts: string[] = []
  values.forEach((v, i) => { if (v != null) parts.push(`${values[i - 1] == null ? 'M' : 'L'} ${(i * step).toFixed(1)} ${y(v).toFixed(1)}`) })
  return <svg className="sparkline" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label={label}>
    <path d={parts.join(' ')} />
  </svg>
}

/** 수신 타임라인: 1초 칸 N개, 받은 칸만 채움 */
export function ReceiveTimeline({ cells, label }: { cells: boolean[]; label: string }) {
  const n = cells.length, gap = 1.2, w = (100 - gap * (n - 1)) / n
  return <svg className="timeline" viewBox="0 0 100 14" preserveAspectRatio="none" role="img" aria-label={label}>
    {cells.map((on, i) => <rect key={i} x={i * (w + gap)} y={0} width={w} height={14} rx={1} className={on ? 'on' : 'off'} />)}
  </svg>
}

/** 센서 막대: 이름 · 막대 · 숫자 */
export function SensorBars({ rows }: { rows: { name: string; hz: number | null; status: string; text: string }[] }) {
  return <ul className="sensor-bars" aria-label="센서 수신">{rows.map(row => {
    const frac = row.hz == null ? 0 : Math.min(1, row.hz / Math.max(10, row.hz))
    return <li key={row.name} className={row.status}><span className="bar-name">{row.name}</span>
      <span className="bar" role="img" aria-label={`${row.name} ${row.text}`}><i style={{ width: `${frac * 100}%` }} /></span>
      <span className="bar-value">{row.hz == null ? row.text : <>{row.hz.toFixed(1)}<small>Hz</small></>}</span></li>
  })}</ul>
}
