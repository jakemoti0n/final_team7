import { useEffect, useState } from 'react'
import { MockProvider, demoMap, demoRobots } from './demo'
import { MapView, headline } from './App'
import type { View } from './types'

// 참가자용 페이지 (/guest?robot=LIMBO-01): 팜플렛·로봇·바닥 QR로 들어온다. 로그인 없음, 조작 없음.
// 할 일 하나: "쓰레기통 로봇이 지금 어디 있고 나한테 오고 있나". 지금은 데모 데이터로만 돈다.

/** 데모용 행사 안내. 실제 행사 문구로 바꾸면 된다 */
const eventInfo = {
  name: '광주 AI사관학교 파이널 프로젝트 발표회',
  place: '2층 로비',
  schedule: [['14:00', '개회 · 팀 소개'], ['14:30', 'LIMBO 시연 (로비 순찰)'], ['15:30', '부스 관람 · 질의응답'], ['16:30', '시상 · 폐회']],
  tips: ['캔·페트병은 라벨을 떼고 넣어 주세요', '뜨거운 음료 컵은 비우고 넣어 주세요', '로봇이 멈춰 있을 때 넣어 주세요'],
}

/** 다음 목표까지 남은 거리(m)와 예상 시간(초). 속도가 0이면 시간은 null */
export function eta(view: View, map: typeof demoMap) {
  const s = view.snapshot
  const pose = s?.pose, patrol = s?.patrol
  if (!pose || pose.x == null || pose.y == null || !patrol?.state || patrol.state === 'completed') return null
  const target = map.waypoints[patrol.waypoint_index]
  if (!target) return null
  const distance = Math.hypot(target.x - pose.x, target.y - pose.y)
  const speed = s?.motion.current?.linear_speed_mps ?? 0
  return { name: target.name, distance, seconds: speed > .02 ? distance / speed : null }
}
function etaText(value: ReturnType<typeof eta>) {
  if (!value) return ''
  const { distance, seconds } = value
  const dist = distance < 1 ? '1 m 안쪽' : `약 ${Math.round(distance)} m`
  if (seconds == null) return `${dist} 남음`
  return seconds < 60 ? `${dist} · 약 ${Math.max(5, Math.round(seconds / 5) * 5)}초 뒤 도착` : `${dist} · 약 ${Math.round(seconds / 60)}분 뒤 도착`
}
/** 참가자에게 보여 줄 한 문장. 관제 문장(headline)보다 쉬운 말로 */
function guestLine(view: View, map: typeof demoMap): { title: string; sub: string; tone: string } {
  const s = view.snapshot
  const connection = view.serverProblem ? 'unknown' : s?.bridge.status ?? 'checking'
  if (view.serverProblem || connection === 'disconnected') return { title: '지금은 로봇 위치를 알 수 없어요', sub: '잠시 뒤 다시 열어 주세요', tone: 'bad' }
  if (connection === 'checking' || !s?.patrol) return { title: '로봇 위치를 찾고 있어요', sub: '잠시만 기다려 주세요', tone: 'neutral' }
  const state = s.patrol.state
  const next = eta(view, map)
  if (state === 'patrolling') return { title: next ? `${next.name} 구역으로 가고 있어요` : '로비를 돌고 있어요', sub: etaText(next), tone: 'good' }
  if (state === 'paused' || state === 'pausing') return { title: '잠시 멈춰 있어요', sub: '지금 쓰레기를 넣기 좋아요', tone: 'warn' }
  if (state === 'waiting_localization') return { title: '출발 준비 중이에요', sub: '곧 로비를 돌기 시작해요', tone: 'neutral' }
  if (state === 'completed') return { title: '오늘 순찰을 마쳤어요', sub: '고정 쓰레기통을 이용해 주세요', tone: 'neutral' }
  return { title: '지금은 쉬고 있어요', sub: '고정 쓰레기통을 이용해 주세요', tone: 'neutral' }
}

export default function GuestPage() {
  const wanted = new URLSearchParams(location.search).get('robot')
  const [provider] = useState(() => new MockProvider(demoRobots.find(r => r.id === wanted) ?? demoRobots[0]))
  const [view, setView] = useState<View>(provider.current)
  const [now, setNow] = useState(performance.now())
  useEffect(() => { const unsub = provider.subscribe(setView); provider.start(); const timer = setInterval(() => setNow(performance.now()), 500); return () => { clearInterval(timer); unsub(); provider.dispose() } }, [provider])
  const map = { ...demoMap, waypoints: provider.waypoints }
  const line = guestLine(view, map)
  const delta = Math.max(0, (now - view.receivedMono) / 1000)
  const robot = view.snapshot?.robot_id ?? provider.robotId
  return <div className="guest">
    <header className="guest-head"><div className="brand"><span className="brand-dot" aria-hidden="true" /><h1>LIMBO</h1><span className="robot">{robot}</span></div><span className="mode-tag">데모</span></header>
    <main className="guest-body">
      <section className={`guest-line ${line.tone}`} role="status" aria-live="polite"><h2>{line.title}</h2><p>{line.sub || ' '}</p></section>
      <MapView map={map} view={view} delta={delta} followFirst />
      <section className="card guest-about" aria-label="로봇 안내"><h2 className="card-heading">이 로봇은</h2>
        <p><strong>움직이는 쓰레기통</strong>이에요. 로비를 돌다가 사람이 다가오면 <strong>잠시 멈춰서 기다려요</strong>. 앞에 서서 쓰레기를 넣어 주세요.</p>
        <ul className="guest-tips">{eventInfo.tips.map(tip => <li key={tip}>{tip}</li>)}</ul></section>
      <section className="card guest-event" aria-label="행사 안내"><h2 className="card-heading">행사 안내</h2>
        <strong className="guest-event-name">{eventInfo.name}</strong><p className="muted">{eventInfo.place}</p>
        <ol className="guest-schedule">{eventInfo.schedule.map(([time, what]) => <li key={time}><time>{time}</time><span>{what}</span></li>)}</ol></section>
      <footer className="guest-foot"><span>관제 화면 기준 {headline(view).title}</span><a href="/demo">관제 화면(데모) →</a></footer>
    </main>
  </div>
}
