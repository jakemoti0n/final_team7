import { useEffect, useReducer, useRef, useState, type ReactNode } from 'react'
import QRCode from 'qrcode'
import { ProgressBar, ReceiveTimeline, RouteLine, SensorBars, Sparkline } from './charts'
import { LiveProvider } from './live'
import { MockProvider, demoMap, demoRobots, scenarios, type BridgeVersion, type Patrol, type Scenario } from './demo'
import { commandNames, resultLabels, type Command, type Outcome, type RequestResult } from './commands'
import { LiveControl, driveControl, lockReason, stopReason, waypointLocked } from './control'
import { fromPixel, headingDeg, isMapInfo, toPixel, uncertaintyPx, type MapInfo, type Waypoint } from './map'
import { names, topicKeys, type Alert, type Provider, type Snapshot, type View } from './types'

// 화면 구성: 휴대폰 앱처럼 아래 탭 4개(홈·경로·알림·상태). 한 탭에서 할 일은 하나.
//   홈   = 지금 상태 한 문장 + 지도 + 주행 버튼 하나
//   경로 = waypoint 목록 편집
//   알림 = 최근 알림
//   상태 = 연결·이동·센서 수신 상세 (개발자용 포함)
// 넓은 화면에서도 가운데 폰 폭(480px)으로 둔다.

export function ageText(age: number | null, delta = 0) {
  if (age === null) return '—'
  const value = Math.max(0, age + delta)
  return value < 1 ? `${value.toFixed(1)}초 전` : value < 60 ? `${Math.floor(value)}초 전` : `${Math.floor(value / 60)}분 ${Math.floor(value % 60)}초 전`
}
export function timeText(utc: string | null) {
  if (!utc) return '—'
  const date = new Date(utc)
  const dateFormat = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit' })
  const time = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(date)
  return dateFormat.format(date) === dateFormat.format(new Date()) ? time : `${dateFormat.format(date)} ${time}`
}
const labels: Record<string, string> = { checking: '연결 확인 중', connected: '연결됨', delayed: '수신 지연', disconnected: '연결 끊김', never_received: '미수신', receiving: '수신 중', unknown: '현재 확인 불가', unconfirmed: '확인 전', moving: '이동 중', stopped: '정지 상태' }
type Tone = 'good' | 'warn' | 'bad' | 'neutral'
function Badge({ status, tone: forced, children }: { status: string; tone?: Tone; children?: ReactNode }) {
  const tone = forced ?? (['connected', 'receiving', 'moving', 'success', 'done'].includes(status) ? 'good' : ['delayed', 'warning'].includes(status) ? 'warn' : ['disconnected', 'failed', 'error'].includes(status) ? 'bad' : 'neutral')
  return <span className={`badge ${tone}`}><span aria-hidden="true">{tone === 'good' ? '●' : tone === 'warn' || tone === 'bad' ? '!' : '○'}</span>{children ?? labels[status]}</span>
}
function Card({ title, children, className = '' }: { title: string; children: ReactNode; className?: string }) {
  return <section className={`card ${className}`} aria-label={title}><h2 className="card-heading">{title}</h2>{children}</section>
}
/** 요청 후 경과 초. 서버 명령은 서버가 잰 값 + 받은 뒤 지난 시간, 화면 자체 결과는 브라우저 시계 */
function requestAge(result: RequestResult, delta: number) {
  return result.age_s != null ? result.age_s + delta : Math.max(0, (Date.now() - Date.parse(result.at)) / 1000)
}
const FOLD_AFTER_S = 60
function ResultBox({ result, delta }: { result: RequestResult; delta: number }) {
  const stageLabels = { waiting: '대기', running: '진행 중', done: '완료', failed: '실패', unknown: '확인 불가' }
  const age = requestAge(result, delta)
  const [open, setOpen] = useState(false)
  if (result.result !== 'pending' && age >= FOLD_AFTER_S && !open) return <div className="result folded" role="status">
    <Badge status={result.result}>{resultLabels[result.command][result.result]}</Badge><span>{ageText(age)}</span><button className="link" onClick={() => setOpen(true)}>자세히</button></div>
  return <div className="result" role="status" aria-busy={result.result === 'pending'}>
    <Badge status={result.result}>{resultLabels[result.command][result.result]}</Badge>
    <p>{result.detail}</p>
    <ol className="steps">{['요청 전송', '로봇 응답', '상태 확인'].map((label, i) => <li key={label} className={result.stages[i]}>{label}<strong>{stageLabels[result.stages[i]]}</strong></li>)}</ol>
    <small>요청 시각 {timeText(result.at)} · {ageText(age)}</small>{result.id !== '—' && <small className="request-id">요청 ID {result.id}</small>}
  </div>
}
const waypointLockHint = '주행 완료 후 변경 가능합니다'
type WaypointMode = { kind: 'add' } | { kind: 'move'; index: number }
type WaypointDocument = { revision: string; waypoints: Waypoint[]; file: string; applies: string }
type WaypointChange = { action: 'add'; waypoint: Waypoint } | { action: 'move'; name: string; x: number; y: number } | { action: 'delete'; name: string } | { action: 'rename'; name: string; new_name: string } | { action: 'reorder'; order: string[] }
function WaypointPanel({ demo, map, view, document, problem, locked, onChange, mode, picked, setMode, setPicked, onSelect }: {
  demo: MockProvider | null; map: MapInfo | null; view: View; document: WaypointDocument | null; problem: string | null; locked: boolean; onSelect: (name: string | null) => void
  onChange: (change: WaypointChange) => Promise<void>; mode: WaypointMode | null; picked: [number, number] | null
  setMode: (mode: WaypointMode | null) => void; setPicked: (point: [number, number] | null) => void
}) {
  const [name, setName] = useState('')
  const [type, setType] = useState<'pass' | 'stop'>('stop')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [renameIndex, setRenameIndex] = useState<number | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [dragIndex, setDragIndex] = useState<number | null>(null)
  const [overIndex, setOverIndex] = useState<number | null>(null)
  const [selected, setSelected] = useState<number | null>(null)
  const waypoints = map?.waypoints ?? []
  const patrol = view.serverProblem ? null : view.snapshot?.patrol
  const nextIndex = patrol?.state && patrol.state !== 'completed' ? patrol.waypoint_index : -1
  useEffect(() => { onSelect(selected === null ? null : waypoints[selected]?.name ?? null) }, [selected, waypoints, onSelect])
  useEffect(() => { if (locked) { setMode(null); setPicked(null); setRenameIndex(null); setDragIndex(null); setOverIndex(null); setSelected(null) } }, [locked, setMode, setPicked])
  const begin = (next: WaypointMode) => { setRenameIndex(null); setMode(next); setPicked(null); setMessage(''); if (next.kind === 'add') { setName(`WP-${waypoints.length + 1}`); setType('stop') } }
  const apply = async (change: WaypointChange, success: string) => {
    if (locked) { setMessage(waypointLockHint); return }
    setBusy(true); setMessage('')
    try {
      if (demo) {
        const updated = change.action === 'add' ? [...waypoints, change.waypoint]
          : change.action === 'move' ? waypoints.map(w => w.name === change.name ? { ...w, x: change.x, y: change.y } : w)
            : change.action === 'delete' ? waypoints.filter(w => w.name !== change.name)
              : change.action === 'rename' ? waypoints.map(w => w.name === change.name ? { ...w, name: change.new_name } : w)
                : change.order.map(name => waypoints.find(w => w.name === name)!)
        demo.setWaypoints(updated)
      } else await onChange(change)
      setMode(null); setPicked(null); setRenameIndex(null); setMessage(`${success}${demo ? ' 데모 경로에 반영했습니다.' : ' 저장했습니다. 순찰 노드를 다시 시작하면 적용됩니다.'}`)
    } catch (err) { setMessage(err instanceof Error ? err.message : 'Waypoint 변경에 실패했습니다.') }
    finally { setBusy(false) }
  }
  const save = () => {
    if (!mode || !picked) return
    const [x, y] = picked
    if (mode.kind === 'add') {
      const label = name.trim()
      if (!label || label.length > 32 || waypoints.some(w => w.name.toLowerCase() === label.toLowerCase())) {
        setMessage('이름은 1~32자이며 기존 지점과 달라야 합니다.'); return
      }
      void apply({ action: 'add', waypoint: { name: label, type, x, y } }, `${label} 지점을`)
    } else {
      const target = waypoints[mode.index]
      if (target) void apply({ action: 'move', name: target.name, x, y }, `${target.name} 지점의 위치를`)
    }
  }
  const saveName = () => {
    if (renameIndex === null) return
    const target = waypoints[renameIndex]
    const next = renameDraft.trim()
    if (!target) return
    if (!next || next.length > 32 || waypoints.some((w, i) => i !== renameIndex && w.name.toLowerCase() === next.toLowerCase())) {
      setMessage('이름은 1~32자이며 기존 지점과 달라야 합니다.'); return
    }
    if (next === target.name) { setRenameIndex(null); return }
    void apply({ action: 'rename', name: target.name, new_name: next }, `${target.name} 지점의 이름을 ${next}(으)로 변경해`)
  }
  const dropAt = (index: number) => {
    if (dragIndex === null || locked || busy || (!demo && !document)) return
    const from = dragIndex
    setDragIndex(null); setOverIndex(null)
    if (from === index) return
    const updated = [...waypoints]
    const [moved] = updated.splice(from, 1)
    updated.splice(index, 0, moved)
    if (updated[updated.length - 1].type !== 'stop') {
      setMessage('마지막 지점은 정지 지점이어야 합니다.'); return
    }
    void apply({ action: 'reorder', order: updated.map(w => w.name) }, `${moved.name} 지점의 순서를 변경해`)
  }
  const editable = !locked && !busy && (demo !== null || document !== null)
  const choose = (i: number) => { setSelected(current => current === i ? null : i); setRenameIndex(null); setMessage('') }
  return <section className="waypoint-panel" aria-label="Waypoint 목록" title={locked ? waypointLockHint : undefined}>
    <div className="waypoint-heading"><strong>순찰 지점</strong><span>{waypoints.length}개{locked && ' · 주행 완료 후 변경 가능'}</span></div>
    <p className="muted">{demo ? '데모 경로예요. 새로고침하면 처음으로 돌아가요.' : document ? `변경하면 ${document.file}에 저장되고 다음 순찰 시작부터 적용돼요.` : problem || 'Waypoint 설정을 불러오는 중이에요.'}</p>
    {waypoints.length ? <ol className="waypoint-list">{waypoints.map((w, i) => <li key={w.name} className={`${overIndex === i && dragIndex !== i ? 'drag-over' : ''} ${selected === i ? 'selected' : ''} ${i === nextIndex ? 'next' : ''}`} onDragOver={event => { if (dragIndex !== null && editable) { event.preventDefault(); event.dataTransfer.dropEffect = 'move'; setOverIndex(i) } }} onDragLeave={() => { if (overIndex === i) setOverIndex(null) }} onDrop={event => { event.preventDefault(); dropAt(i) }}>
      <button type="button" className="waypoint-row-main" aria-expanded={selected === i} onClick={() => choose(i)}><span className="waypoint-no">{i + 1}</span><span className="waypoint-name"><strong>{w.name}</strong><small>{w.type === 'stop' ? '정지' : '통과'} · {w.x.toFixed(2)}, {w.y.toFixed(2)} m{i === nextIndex && ' · 다음 목표'}</small></span></button>
      <span className="waypoint-drag-wrap" title={locked ? waypointLockHint : '끌어서 순서 변경'}><button className="waypoint-drag" type="button" draggable={editable} disabled={!editable} aria-label={`${w.name} 순서 끌어서 변경`} title="끌어서 순서 변경" onDragStart={event => { setDragIndex(i); event.dataTransfer.setData('text/plain', w.name); event.dataTransfer.effectAllowed = 'move' }} onDragEnd={() => { setDragIndex(null); setOverIndex(null) }}>⋮⋮</button></span>
      {selected === i && renameIndex !== i && <span className="waypoint-actions"><button type="button" disabled={!editable} onClick={() => { setMode(null); setPicked(null); setRenameIndex(i); setRenameDraft(w.name); setMessage('') }}>이름 변경</button><button type="button" disabled={!editable} onClick={() => begin({ kind: 'move', index: i })}>위치 교체</button><button type="button" className="danger" disabled={!editable || (!demo && (waypoints.length === 1 || i === waypoints.length - 1))} title={!demo && i === waypoints.length - 1 ? '마지막 정지 지점은 삭제할 수 없어요' : undefined} onClick={() => void apply({ action: 'delete', name: w.name }, `${w.name} 지점을 삭제해`)}>삭제</button></span>}
      {renameIndex === i && !locked && <div className="waypoint-rename"><label>새 이름<input autoFocus value={renameDraft} maxLength={32} onChange={event => setRenameDraft(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') saveName(); if (event.key === 'Escape') setRenameIndex(null) }} /></label><button type="button" className="primary" disabled={locked || busy} onClick={saveName}>저장</button><button type="button" disabled={busy} onClick={() => setRenameIndex(null)}>취소</button></div>}
    </li>)}</ol> : <p className="muted">저장된 지점이 없어요.</p>}
    {!mode && <span title={locked ? waypointLockHint : undefined}><button className="waypoint-add" type="button" disabled={!editable || !map} onClick={() => { setSelected(null); begin({ kind: 'add' }) }}>+ 새 지점 만들기</button></span>}
    {mode && !locked && <div className="waypoint-editor" role="region" aria-label={mode.kind === 'add' ? '새 지점' : '위치 교체'}>
      <div className="waypoint-steps"><span className={picked ? 'done' : 'now'}>1 지도에서 위치 누르기</span><span className={picked ? 'now' : ''}>2 {mode.kind === 'add' ? '이름·종류 정하기' : '저장'}</span></div>
      <p role="status">{picked ? `선택한 위치: ${picked[0].toFixed(2)}, ${picked[1].toFixed(2)} m` : mode.kind === 'add' ? '왼쪽 지도에서 새 지점의 위치를 누르세요.' : `${waypoints[mode.index]?.name ?? '지점'}의 새 위치를 지도에서 누르세요.`}</p>
      {mode.kind === 'add' && picked && <div className="waypoint-fields"><label>이름<input autoFocus value={name} maxLength={32} onChange={e => setName(e.target.value)} /></label><label>종류<select value={type} onChange={e => setType(e.target.value as 'pass' | 'stop')}><option value="stop">정지 (로봇이 멈춰 기다림)</option><option value="pass">통과 (지나가기만)</option></select></label></div>}
      {mode.kind === 'add' && picked && type === 'pass' && <small>통과 지점은 마지막 정지 지점 앞에 들어가요.</small>}
      <div className="waypoint-actions"><button type="button" className="primary" disabled={locked || !picked || busy} onClick={save}>{busy ? '저장 중…' : '저장'}</button><button type="button" disabled={busy} onClick={() => { setMode(null); setPicked(null) }}>취소</button></div></div>}
    {message && <p className="waypoint-message" role="status">{message}</p>}
  </section>
}
const patrolLabels: Record<string, string> = { waiting_localization: '위치 확인 중', patrolling: '순찰 중', pausing: '멈추는 중', paused: '일시정지', completed: '순찰 완료', failed: '순찰 실패' }
const patrolTones: Record<string, Tone> = { patrolling: 'good', pausing: 'warn', paused: 'warn', failed: 'bad' }
/** 순찰 노드가 이동 실패를 사유로 알린 경우 (상태는 그대로 patrolling·paused, docs/CONTROL_SCREEN.md A 4단계 A안) */
export function patrolLabel(state: string, reason: string): { label: string; tone: Tone; note: string } {
  const retry = /^navigation failed, retry (\d+\/\d+)$/.exec(reason)
  if (state === 'patrolling' && retry) return { label: `순찰 중 · 이동 다시 시도 (${retry[1]})`, tone: 'warn', note: '이동이 막혀 잠시 뒤 다시 갑니다.' }
  if (state === 'paused' && reason === 'navigation failed') return { label: '이동 실패 · 확인 후 재개', tone: 'warn', note: '여러 번 다시 가 봐도 막혀서 멈췄습니다. 주변을 확인한 뒤 재개를 눌러 주세요.' }
  return { label: patrolLabels[state] ?? state, tone: patrolTones[state] ?? 'neutral', note: '' }
}
/** 홈 맨 위 한 문장: 지금 로봇이 뭘 하고 있는지 (제목) + 한 줄 보충 */
export function headline(view: View): { tone: Tone; title: string; sub: string } {
  const state = view.snapshot
  const connection = view.serverProblem ? 'unknown' : state?.bridge.status ?? 'checking'
  if (view.serverProblem) return { tone: 'bad', title: '서버와 연결이 끊겼어요', sub: '로봇 상태를 받아올 수 없어요' }
  if (connection === 'disconnected') return { tone: 'bad', title: '로봇과 연결이 끊겼어요', sub: `마지막 수신 ${timeText(state?.bridge.last_received_at ?? null)}` }
  if (connection === 'checking') return { tone: 'warn', title: '로봇 연결을 확인하고 있어요', sub: '아직 받은 정보가 없어요' }
  const patrol = state?.patrol
  const old = connection === 'delayed'
  if (!patrol) return { tone: 'neutral', title: '순찰 상태를 기다리고 있어요', sub: old ? '로봇 상태가 늦게 오고 있어요' : '순찰 프로그램의 첫 보고를 기다려요' }
  if (!patrol.state) return { tone: patrol.update_count ? 'warn' : 'neutral', title: patrol.update_count ? '순찰 프로그램이 꺼져 있어요' : '순찰 상태를 기다리고 있어요', sub: patrol.update_count ? '주행 시작을 누르면 다시 띄워요' : '순찰 프로그램의 첫 보고를 기다려요' }
  const shown = patrolLabel(patrol.state, patrol.reason)
  const target = patrol.state === 'completed' ? `${patrol.waypoint_count}개 지점을 모두 지났어요` : `다음 목표 ${patrol.waypoint_name || '—'} (${Math.min(patrol.waypoint_index + 1, patrol.waypoint_count)}/${patrol.waypoint_count})`
  if (old) return { tone: 'warn', title: `${shown.label} (마지막 상태)`, sub: '로봇 상태가 늦게 오고 있어서 지금 상태는 알 수 없어요' }
  return { tone: shown.tone, title: shown.label, sub: shown.note || (patrol.state === 'failed' && patrol.reason ? `사유: ${patrol.reason}` : target) }
}
const FOLLOW_SPAN_M = 10   // 로봇 따라가기: 로봇 중심 가로세로 10 m
const HISTORY_S = 60       // 속도 스파크라인 길이(초)
const TIMELINE_S = 30      // 수신 타임라인 칸 수(초)
export function MapView({ map, view, delta, onPick, followFirst = false, highlight = null, picked = null }: { map: MapInfo | null; view: View; delta: number; onPick?: (point: [number, number]) => void; followFirst?: boolean; highlight?: string | null; picked?: [number, number] | null }) {
  const [follow, setFollow] = useState(followFirst)
  const pose = view.snapshot?.pose
  const patrol = view.serverProblem ? null : view.snapshot?.patrol
  const has = !!pose && pose.x != null && pose.y != null && pose.yaw != null
  const stale = view.serverProblem || !pose || pose.stale
  if (!map) return <section className="map-card" aria-label="지도"><p className="empty">{view.snapshot?.map_available === false ? '서버에 지도가 설정되지 않았어요' : '지도를 불러오고 있어요'}</p></section>
  const points = map.waypoints.map(w => toPixel(map, w.x, w.y))
  const next = patrol?.state && patrol.state !== 'completed' ? patrol.waypoint_index : -1
  const [rx, ry] = has ? toPixel(map, pose!.x!, pose!.y!) : [0, 0]
  const span = FOLLOW_SPAN_M / map.resolution
  const box = follow && has ? [rx - span / 2, ry - span / 2, span, span] : [0, 0, map.width, map.height]
  const unit = Math.max(box[2], box[3]) / 100   // 표시 크기는 보이는 범위 기준 (확대해도 점·글자가 커지지 않게)
  return <section className="map-card" aria-label="지도">
    <div className={`map-frame ${onPick ? 'editing' : ''}`}><svg viewBox={box.join(' ')} role="img" aria-label="순찰 지도와 로봇 위치" onClick={event => {
      if (!onPick) return
      const svg = event.currentTarget, matrix = svg.getScreenCTM()
      if (!matrix) return
      const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse())
      if (point.x < 0 || point.x > map.width || point.y < 0 || point.y > map.height) return
      onPick(fromPixel(map, point.x, point.y))
    }}>
      {map.image ? <image href={map.image} width={map.width} height={map.height} className="map-image" /> : <rect width={map.width} height={map.height} className="map-blank" />}
      <polyline points={points.map(p => p.join(',')).join(' ')} className="route" strokeWidth={unit * .4} strokeDasharray={`${unit * 1.4} ${unit}`} />
      {map.waypoints.map((w, i) => { const [x, y] = points[i]; const tone = i === next ? 'next' : patrol && i < patrol.waypoint_index ? 'passed' : ''
        return <g key={w.name} className={`waypoint ${tone} ${w.name === highlight ? 'selected' : ''}`}>{w.type === 'stop' ? <rect x={x - unit * 1.1} y={y - unit * 1.1} width={unit * 2.2} height={unit * 2.2} strokeWidth={unit * .35} /> : <circle cx={x} cy={y} r={unit * 1.1} strokeWidth={unit * .35} />}
          {i === next && <circle cx={x} cy={y} r={unit * 2.4} className="next-ring" strokeWidth={unit * .4} />}<text x={x + unit * 2} y={y - unit * 1.6} fontSize={unit * 3.4}>{w.name}</text></g> })}
      {picked && (() => { const [px, py] = toPixel(map, picked[0], picked[1]); return <g className="picked" transform={`translate(${px} ${py})`}><circle r={unit * 2.2} strokeWidth={unit * .5} /><path d={`M ${-unit * 3.2} 0 H ${unit * 3.2} M 0 ${-unit * 3.2} V ${unit * 3.2}`} strokeWidth={unit * .4} /></g> })()}
      {has && <g className={`robot ${stale ? 'stale' : ''}`} transform={`translate(${rx} ${ry})`}>
        <circle r={Math.max(uncertaintyPx(map, pose!.position_std_m), unit * 2.6)} className="uncertainty" strokeWidth={unit * .25} />
        <g transform={`rotate(${headingDeg(pose!.yaw!)})`}><path d={`M ${unit * 4.4} 0 L ${-unit * 2.7} ${unit * 3} L ${-unit * 1.3} 0 L ${-unit * 2.7} ${-unit * 3} Z`} className="robot-mark" strokeWidth={unit * .3} /></g></g>}
    </svg>
      <button className="map-toggle" aria-pressed={follow} disabled={!has} onClick={() => setFollow(f => !f)}>{follow ? '전체 보기' : '따라가기'}</button>
    </div>
    <div className="map-legend"><span role="status">{!has ? '로봇 위치 수신 대기' : stale ? `위치 확인 불가 · 마지막 위치 ${ageText(pose!.age_s, delta)}` : `위치 ${ageText(pose!.age_s, delta)}`}</span>
      {onPick && <span className="map-pick-hint">지도에서 지점 위치를 누르세요</span>}
      <span className="legend-keys"><span><i className="key next" />다음 목표</span><span><i className="key stop" />정지</span><span><i className="key pass" />통과</span></span></div>
  </section>
}
/** 홈 아래 고정 영역: 주행 버튼 하나 + 보조로 순찰 종료. 요청 결과는 버튼 위에 */
function ActionBar({ demo, live, view, delta, request }: { demo: MockProvider | null; live: LiveControl | null; view: View; delta: number; request: RequestResult | null }) {
  // 주행 시작·순찰 종료도 일시정지·재개와 같은 명령 통로: 서버가 쌓고 로봇의 Bridge가 로봇 컴퓨터에서 실행한다
  const { action, reason } = driveControl(view, request)
  const stopLock = stopReason(view, lockReason(view, request))
  const pending = request?.result === 'pending'
  const stopping = pending && request?.command === 'stop'
  const launcher = view.snapshot?.launcher
  const send = (command: Command) => { if (demo) demo.request(command); else void live!.send(view, command) }
  const label = action === 'start' ? '주행 시작' : action === 'pause' ? '주행 정지' : '주행 재개'
  const busyLabel = action === 'start' ? '주행 시작 중' : action === 'pause' ? '정지 요청 중' : '재개 요청 중'
  // 노드가 0이 아닌 코드로 끝났으면 알려 준다. 로그는 로봇 컴퓨터에 있다
  const exitNote = launcher?.state === 'exited' && launcher.exit_code ? `순찰 노드가 종료 코드 ${launcher.exit_code}로 끝났어요. 로그(로봇 컴퓨터): ${launcher.log ?? '—'}` : ''
  return <section className="card action-bar controls" aria-label="순찰 제어"><h2 className="card-heading">순찰 제어<span title={stopLock || undefined}><button className="patrol-stop link" type="button" disabled={!!stopLock} aria-busy={stopping} onClick={() => send('stop')}>{stopping ? '종료 중…' : '순찰 종료'}</button></span></h2>
    {request && <ResultBox key={request.id} result={request} delta={delta} />}
    <div className="action-row">
      <button className={`command ${action === 'pause' ? 'pause' : 'resume'}`} disabled={!!reason || pending} aria-busy={pending && request?.command !== 'stop'} aria-describedby="control-reason" onClick={() => send(action)}><span aria-hidden="true">{action === 'pause' ? '■' : '▷'}</span>{pending && request?.command !== 'stop' ? busyLabel : label}</button>
    </div>
    <p id="control-reason" role="status" className={`muted ${reason || exitNote ? '' : 'sr-only'}`}>{exitNote || reason || (action === 'start' ? '저장된 경로로 새 순찰을 시작해요' : action === 'pause' ? '지금 순찰을 잠시 멈춰요' : '멈춘 지점부터 이어서 순찰해요')}</p>
  </section>
}
function DemoTools({ demo }: { demo: MockProvider }) {
  const [, redraw] = useState(0)
  const outcomes: Record<Outcome, string> = { success: '성공', reject: '명시적 거절', no_response: '응답 없음', no_confirmation: '응답 후 상태 확인 없음', late: '제한 시간 후 늦은 결과' }
  return <details className="card demo-tools" aria-label="데모 시나리오 도구" open><summary className="card-heading">데모 시나리오 도구<small>시나리오 변경·초기화 시 진행 요청과 결과가 지워집니다.</small></summary><div className="tools-inner">
    <label>화면 상태<select aria-label="화면 상태" value={demo.scenario} onChange={e => demo.reset(e.target.value as Scenario)}>{Object.entries(scenarios).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    <label>Bridge 버전<select aria-label="Bridge 버전" value={demo.bridgeVersion} onChange={e => demo.setBridgeVersion(e.target.value as BridgeVersion)}><option value="current">현재 (주행 시작·순찰 종료 지원)</option><option value="legacy">이전 버전 (시작·종료 미지원)</option></select></label>
    <label>가상 순찰 상태<select aria-label="가상 순찰 상태" value={demo.patrol} onChange={e => demo.setPatrol(e.target.value as Patrol)}><option value="paused">일시 중단 · 재개할 작업 있음</option><option value="patrolling">이미 순찰 중</option><option value="empty">재개할 작업 없음</option><option value="unknown">상태 미확인</option></select></label>
    {(Object.keys(commandNames) as Command[]).map(command => <label key={command}>{commandNames[command]} 결과<select aria-label={`${commandNames[command]} 결과`} value={demo.outcomes[command]} onChange={e => { demo.outcomes[command] = e.target.value as Outcome; redraw(n => n + 1) }}>{Object.entries(outcomes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>)}
    <label>응답 제한 시간(초)<input aria-label="응답 제한 시간(초)" type="number" min="0.1" max="60" step="0.1" defaultValue="5" onChange={e => { const n = Number(e.target.value); if (Number.isFinite(n) && n >= .1 && n <= 60) demo.machine.responseTimeout = n * 1000 }} /></label>
    <label>상태 확인 제한 시간(초)<input aria-label="상태 확인 제한 시간(초)" type="number" min="0.1" max="60" step="0.1" defaultValue="5" onChange={e => { const n = Number(e.target.value); if (Number.isFinite(n) && n >= .1 && n <= 60) demo.machine.confirmationTimeout = n * 1000 }} /></label>
    <div className="tools-buttons"><button onClick={() => demo.reset()}>시나리오 초기화</button><button onClick={() => demo.disconnect()}>진행 중 연결 끊기</button></div>
  </div></details>
}
/** 상태 한 줄 요약 (docs/CONTROL_SCREEN.md D): 정상 / 확인 필요 / 연결 끊김 */
export function overall(view: View): { tone: Tone; label: string; detail: string } {
  const state = view.snapshot
  if (view.serverProblem) return { tone: 'bad', label: '연결 끊김', detail: '서버 상태를 갱신할 수 없음' }
  const bridge = state?.bridge.status ?? 'checking'
  if (bridge === 'disconnected') return { tone: 'bad', label: '연결 끊김', detail: '로봇과 연결 끊김' }
  if (bridge === 'checking') return { tone: 'warn', label: '확인 필요', detail: '로봇 연결 확인 중' }
  if (bridge === 'delayed') return { tone: 'warn', label: '확인 필요', detail: '로봇 상태 수신 지연' }
  const late = topicKeys.filter(key => state!.topics[key].status !== 'receiving')
  if (late.length) return { tone: 'warn', label: '확인 필요', detail: late.map(key => `${names[key]} ${state!.topics[key].status === 'never_received' ? '미수신' : '수신 지연'}`).join(', ') }
  return { tone: 'good', label: '정상', detail: '' }
}
function Reception({ state, serverProblem, delta }: { state: Snapshot | null; serverProblem: boolean; delta: number }) {
  return <section className="card reception"><h2 className="card-heading">센서 수신 상세<small>개발자용 · 토픽 4개의 수신 상태</small></h2>
    <table><thead><tr><th>항목</th><th>수신 상태</th><th>마지막 수신</th><th>수신 빈도</th></tr></thead>
      <tbody>{topicKeys.map(key => {
        const topic = state?.topics[key]
        const status = serverProblem ? 'unknown' : topic?.status ?? 'never_received'
        const hz = status === 'receiving' ? topic?.receive_hz : null
        return <tr key={key} className={status === 'delayed' ? 'delayed-row' : ''}>
          <th scope="row">{names[key]}</th><td data-label="수신 상태"><span role="status"><Badge status={status} /></span>{status === 'unknown' && <small>{topic?.received_count ? '마지막 수신 이력 보존' : '수신 기록 없음'}</small>}</td>
          <td data-label="마지막 수신"><span>{ageText(topic?.age_s ?? null, delta)}</span><small>{timeText(topic?.last_received_at ?? null)}</small></td>
          <td data-label="수신 빈도">{hz == null ? '—' : `${hz.toFixed(1)} Hz`}{status === 'receiving' && hz == null && <small>측정 중</small>}{status !== 'receiving' && topic?.last_receive_hz != null && <small>마지막 값 {topic.last_receive_hz.toFixed(1)} Hz</small>}</td>
        </tr>
      })}</tbody></table>
    <div className="table-note"><p>수신 상태는 데이터가 들어오는지만 나타냅니다. 센서의 정상 작동 여부를 판단하는 정보는 아닙니다.</p><p>수신 지연 기준 · {state ? topicKeys.map(key => `${names[key]} ${state.settings.topic_delay_s[key]}초`).join(' / ') : '설정 수신 대기'}</p></div>
  </section>
}
const severityNames: Record<Alert['severity'], string> = { error: '오류', warning: '주의', info: '안내' }
function AlertRow({ alert }: { alert: Alert }) {
  return <li className={`alert-row ${alert.severity} ${alert.active ? '' : 'past'}`}><i aria-hidden="true" /><time dateTime={alert.at}>{timeText(alert.at)}</time><span>{alert.message}</span>{alert.active ? <small>지속 중</small> : alert.severity !== 'info' ? <small className="past-note">끝남</small> : null}</li>
}
/** 상태 탭 '순찰 프로그램' 타일 보조 줄: Bridge의 순찰 노드 실행 정보 */
function launcherNote(launcher: Snapshot['launcher']): string {
  if (!launcher) return '이전 Bridge · 프로그램 상태 없음'
  if (launcher.other_patrol_running) return '화면 밖에서 띄운 순찰 노드 실행 중'
  if (launcher.state === 'running') return `실행 중${launcher.pid ? ` · PID ${launcher.pid}` : ''}`
  if (launcher.state === 'exited') return launcher.exit_code ? `종료 코드 ${launcher.exit_code} · 로그 ${launcher.log ?? '—'}` : '정상 종료'
  return '아직 띄운 적 없음'
}

/** 참가자 페이지(/guest) QR. 데모에서 폰으로 찍어 볼 수 있게 머리줄에 둔다 */
function GuestQr({ robot }: { robot: string }) {
  const url = `${location.origin}/guest?robot=${encodeURIComponent(robot)}`
  const [image, setImage] = useState('')
  useEffect(() => { let alive = true; QRCode.toDataURL(url, { margin: 1, width: 180, color: { dark: '#141414', light: '#ffffff' } }).then(v => { if (alive) setImage(v) }); return () => { alive = false } }, [url])
  return <details className="guest-qr"><summary>참가자 QR</summary><div className="guest-qr-pop">{image && <img src={image} alt={`참가자 페이지 QR: ${url}`} width={180} height={180} />}<a href={url} target="_blank" rel="noreferrer">{url}</a><small>팜플렛·로봇·바닥에 붙는 QR. 조작 없이 위치와 행사 안내만 보여요.</small></div></details>
}

type Tab = 'home' | 'route' | 'alerts' | 'status'
const icons: Record<Tab, string> = {
  home: 'M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z',
  route: 'M4 19c4 0 4-6 8-6s4 6 8 6M6 5a2 2 0 1 0 0 .1M18 5a2 2 0 1 0 0 .1',
  alerts: 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20h4',
  status: 'M4 20h16M7 16V9M12 16V4M17 16v-6',
}
const tabs: { key: Tab; label: string }[] = [{ key: 'home', label: '홈' }, { key: 'route', label: '경로' }, { key: 'alerts', label: '알림' }, { key: 'status', label: '상태' }]
const isTab = (value: string): value is Tab => tabs.some(t => t.key === value)
/** 화면 선택: 넓으면 왼쪽 세로 레일, 좁으면 아래 탭 바 (CSS로 모양만 바뀜) */
function TabBar({ tab, setTab, alertCount }: { tab: Tab; setTab: (tab: Tab) => void; alertCount: number }) {
  return <nav className="tab-bar" aria-label="화면 선택">{tabs.map(t => <button key={t.key} type="button" role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}>
    <span className="tab-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d={icons[t.key]} /></svg>{t.key === 'alerts' && alertCount > 0 && <i className="tab-count">{alertCount}</i>}</span>{t.label}{t.key === 'alerts' && alertCount > 0 && <span className="sr-only"> ({alertCount}건 지속 중)</span>}</button>)}</nav>
}

export default function App() {
  // 실제 화면은 서버 한 대 = 로봇 한 대. 데모는 로봇 3대를 가상으로 두고 번갈아 본다
  const [providers] = useState<Provider[]>(() => location.pathname === '/demo' ? demoRobots.map(robot => new MockProvider(robot)) : [new LiveProvider()])
  const [index, setIndex] = useState(0)
  const provider = providers[index]
  const demo = provider instanceof MockProvider ? provider : null
  const [views, setViews] = useState<View[]>(() => providers.map(p => p.current))
  const view = views[index]
  const [now, setNow] = useState(performance.now())
  const [, redraw] = useReducer((n: number) => n + 1, 0)
  const [live] = useState(() => demo ? null : new LiveControl(redraw))
  const [liveMap, setLiveMap] = useState<MapInfo | null>(null)
  const [waypointDocument, setWaypointDocument] = useState<WaypointDocument | null>(null)
  const [waypointProblem, setWaypointProblem] = useState<string | null>(null)
  const [waypointMode, setWaypointMode] = useState<WaypointMode | null>(null)
  const [picked, setPicked] = useState<[number, number] | null>(null)
  const [highlight, setHighlight] = useState<string | null>(null)   // 경로 탭에서 고른 지점을 지도에 강조
  // 탭은 주소의 #뒤에 둬서 새로고침해도 같은 탭이 열린다
  const [tab, setTabState] = useState<Tab>(() => { const key = location.hash.slice(1); return isTab(key) ? key : 'home' })
  const setTab = (next: Tab) => { setTabState(next); history.replaceState(null, '', next === 'home' ? location.pathname : `#${next}`) }
  const map = demo ? { ...demoMap, waypoints: demo.waypoints } : liveMap
  useEffect(() => {
    const unsubs = providers.map((p, i) => p.subscribe(v => setViews(current => current.map((old, j) => j === i ? v : old))))
    providers.forEach(p => p.start())
    const timer = setInterval(() => setNow(performance.now()), 200)
    return () => { clearInterval(timer); unsubs.forEach(fn => fn()); providers.forEach(p => p.dispose()) }
  }, [providers])
  const pickRobot = (i: number) => { setIndex(i); setWaypointMode(null); setPicked(null) }
  // 최근 수신 기록 (도식용): 로봇마다 1초 칸에 "이번 초에 새 텔레메트리를 받았나"와 그때 속도
  const histories = useRef<Map<number, { at: number; seq: number | null; speed: number | null }[]>>(new Map())
  const snapshot = view.snapshot
  useEffect(() => {
    const list = histories.current.get(index) ?? []
    const seq = snapshot?.bridge.sequence ?? null
    const last = list[list.length - 1]
    if (last && last.seq === seq && seq !== null) return   // 같은 보고를 다시 그린 것
    list.push({ at: performance.now(), seq, speed: view.serverProblem ? null : snapshot?.motion.current?.linear_speed_mps ?? null })
    histories.current.set(index, list.filter(r => performance.now() - r.at <= HISTORY_S * 1000))
  }, [index, snapshot, view.serverProblem])
  const recent = (() => {
    const list = histories.current.get(index) ?? []
    const received = Array.from({ length: TIMELINE_S }, (_, i) => { const from = now - (TIMELINE_S - i) * 1000; return list.some(r => r.seq !== null && r.at >= from && r.at < from + 1000) })
    const speeds = Array.from({ length: HISTORY_S }, (_, i) => { const from = now - (HISTORY_S - i) * 1000; const r = list.filter(r => r.at >= from && r.at < from + 1000).pop(); return r ? r.speed : null })
    return { received, speeds }
  })()
  const mapAvailable = !!view.snapshot?.map_available
  useEffect(() => {
    if (demo || liveMap || !mapAvailable) return
    const controller = new AbortController()
    fetch('/api/v1/map', { signal: controller.signal }).then(r => r.ok ? r.json() : null).then(value => { if (isMapInfo(value)) setLiveMap(value) }).catch(() => {})
    return () => controller.abort()
  }, [demo, liveMap, mapAvailable])
  useEffect(() => {
    if (demo || !liveMap) return
    const controller = new AbortController()
    fetch('/api/v1/waypoints', { signal: controller.signal }).then(r => { if (!r.ok) throw new Error(r.status === 404 ? 'Waypoint API를 사용할 수 없습니다. Dashboard 서버를 다시 시작하고 설정을 확인하세요.' : 'Waypoint 목록을 읽지 못했습니다.'); return r.json() }).then(value => {
      if (value && Array.isArray(value.waypoints) && typeof value.revision === 'string') {
        setWaypointDocument(value)
        setWaypointProblem(null)
        setLiveMap(current => current ? { ...current, waypoints: value.waypoints } : current)
      }
    }).catch(err => { if (!controller.signal.aborted) setWaypointProblem(err instanceof Error ? err.message : 'Waypoint 목록을 읽지 못했습니다.') })
    return () => controller.abort()
  }, [demo, !!liveMap])
  const changeWaypoint = async (change: WaypointChange) => {
    if (!waypointDocument) throw new Error('Waypoint 설정을 불러오지 못했습니다.')
    let response: Response
    try {
      response = await fetch('/api/v1/waypoints', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ revision: waypointDocument.revision, ...change }) })
    } catch { throw new Error('서버에 연결할 수 없습니다.') }
    if (!response.ok) {
      if (response.status === 409) {
        const latest = await fetch('/api/v1/waypoints').then(r => r.ok ? r.json() : null).catch(() => null)
        if (latest) { setWaypointDocument(latest); setLiveMap(current => current ? { ...current, waypoints: latest.waypoints } : current) }
      }
      const body = await response.json().catch(() => null)
      throw new Error(body?.error?.code === 'patrol_active' ? waypointLockHint : body?.error?.code === 'revision_conflict' ? '다른 곳에서 경로가 변경되어 목록을 새로 불러왔습니다. 확인 후 다시 시도하세요.' : body?.error?.message || 'Waypoint 변경에 실패했습니다.')
    }
    const updated: WaypointDocument = await response.json()
    setWaypointDocument(updated)
    setLiveMap(current => current ? { ...current, waypoints: updated.waypoints } : current)
  }
  const state = view.snapshot
  const summary = overall(view)
  const delta = Math.max(0, (now - view.receivedMono) / 1000)
  const connection = view.serverProblem ? 'unknown' : state?.bridge.status ?? 'checking'
  const motionStatus = view.serverProblem ? 'unknown' : state?.motion.status ?? 'unconfirmed'
  const current = view.serverProblem ? null : state?.motion.current
  const value = current ?? state?.motion.last_valid
  const retained = !!value && !current
  const request = demo ? demo.machine.current : live!.current(view)
  const locked = waypointLocked(view, request)
  const head = headline(view)
  const patrol = view.serverProblem ? null : state?.patrol
  const pose = view.serverProblem ? null : state?.pose
  const progress = patrol?.state ? { done: patrol.state === 'completed' ? patrol.waypoint_count : patrol.waypoint_index, total: patrol.waypoint_count } : null
  const robotId = state?.robot_id ?? 'LIMBO-01'
  // 홈 머리줄은 "지금 뭘 하고 있나" 한 문장 (템플릿의 인사 한 줄 자리). 다른 탭은 탭 이름
  const alerts = state?.alerts ?? []
  const bySeverity = (severity: Alert['severity']) => alerts.filter(a => a.severity === severity)
  const activeAlerts = alerts.filter(a => a.active && a.severity !== 'info')
  const alertTone: Tone = activeAlerts.some(a => a.severity === 'error') ? 'bad' : activeAlerts.length ? 'warn' : 'good'
  const receiving = topicKeys.filter(key => !view.serverProblem && state?.topics[key].status === 'receiving').length
  const titles: Record<Tab, [string, string]> = {
    home: [head.title, `${robotId} · ${head.sub}`], route: ['경로', '순찰 지점 편집'],
    alerts: [activeAlerts.length ? `확인할 알림 ${activeAlerts.length}건` : '이상 없어요', `${robotId} · 최근 ${alerts.length}건`],
    status: [summary.label, `${robotId} · ${summary.detail || '연결 · 이동 · 센서 모두 정상'}`] }
  const headTone: Partial<Record<Tab, Tone>> = { home: head.tone, alerts: alertTone, status: summary.tone }
  const nextIndex = !patrol?.state ? null : patrol.state === 'completed' ? -1 : patrol.waypoint_index
  const livePose = pose && pose.x != null && pose.y != null && !pose.stale ? { x: pose.x, y: pose.y } : null
  return <div className="app">
    {demo && <div className="demo-banner">데모 데이터 · 실제 로봇을 제어하지 않아요</div>}
    <div className="frame">
      <header className="top-bar"><div className="brand-row"><div className="brand"><span className="brand-dot" aria-hidden="true" /><h1>LIMBO</h1>{demo ? <span className="mode-tag">데모</span> : <span className="robot">{state?.robot_id ?? 'LIMBO-01'}</span>}</div>
        {providers.length > 1 && <div className="robots" role="tablist" aria-label="로봇 선택">{views.map((v, i) => { const s = overall(v), p = providers[i], id = v.snapshot?.robot_id ?? (p instanceof MockProvider ? p.robotId : 'LIMBO')
          return <button key={id} type="button" role="tab" aria-selected={i === index} className={`robot-chip ${s.tone}`} onClick={() => pickRobot(i)}><span aria-hidden="true">{s.tone === 'good' ? '●' : s.tone === 'neutral' ? '○' : '!'}</span>{id}<span className="sr-only"> {s.label}</span></button> })}</div>}</div>
        <div className="top-right"><button type="button" className="overall" onClick={() => setTab('status')} aria-label={`전체 상태 ${summary.label}${summary.detail ? ` · ${summary.detail}` : ''}, 상태 탭 열기`}><Badge status={summary.label} tone={summary.tone}>{summary.label}</Badge></button>
          <span className="clock">{state?.bridge.last_received_at ? `로봇 수신 ${ageText(state.bridge.age_s, delta)}` : '수신 기록 없음'}</span>
          {demo && <GuestQr robot={demo.robotId} />}</div></header>
      <TabBar tab={tab} setTab={setTab} alertCount={activeAlerts.length} />
      <main className={`page page-${tab}`}>
        <div className={`page-head ${tab === 'home' ? head.tone : ''}`} {...(tab === 'home' ? { role: 'status', 'aria-live': 'polite' as const, 'aria-label': '순찰 상태' } : {})}><h2 className="page-title">{titles[tab][0]}</h2><p className="page-sub">{titles[tab][1]}</p></div>
        {/* 홈: 위에서 아래로 "확인 → 상황 → 조치". 1줄 숫자 타일 4개(같은 급·같은 모양) → 지도 8 + 노선도 4 → 원인(센서·알림) 4+4 + 조치 4 (흐름 끝에 버튼) */}
        {tab === 'home' && <div className="home-grid">
          <div className="kpi-row">
            <section className="card kpi" aria-label="속도"><h2 className="card-heading">속도{motionStatus !== 'moving' && <Badge status={motionStatus} />}</h2>
              <div className={`big ${retained ? 'muted' : ''}`}><strong>{value ? value.linear_speed_mps.toFixed(2) : '—'}</strong><span>m/s</span></div>
              <Sparkline values={recent.speeds} max={0.8} label={`최근 ${HISTORY_S}초 속도`} /></section>
            <section className="card kpi" aria-label="연결"><h2 className="card-heading">연결{connection !== 'connected' && <Badge status={connection} />}</h2>
              <div className="big"><strong>{state?.bridge.last_received_at ? ageText(state.bridge.age_s, delta) : '—'}</strong></div>
              <ReceiveTimeline cells={recent.received} label={`최근 ${TIMELINE_S}초 수신 ${recent.received.filter(Boolean).length}회`} /></section>
            <section className="card kpi progress" aria-label="순찰 진행"><h2 className="card-heading">순찰 진행</h2>
              <div className="big"><strong>{progress ? progress.done : '—'}</strong><span>/ {progress ? progress.total : '—'} 지점</span></div>
              <ProgressBar done={progress?.done ?? 0} total={progress?.total ?? 0} /></section>
            <section className="card kpi" aria-label="알림"><h2 className="card-heading">알림</h2>
              <div className="big"><strong>{activeAlerts.length}</strong><span>건</span></div>
              {state?.alerts.length ? <span className="alert-dots" role="img" aria-label={`최근 알림 ${state.alerts.length}건`}>{state.alerts.slice(0, 8).map(alert => <i key={alert.id} className={alert.severity} />)}</span> : <p className="all-clear"><i aria-hidden="true">✓</i>이상 없음</p>}</section>
          </div>
          <MapView map={map} view={view} delta={delta} />
          <section className="card route-card" aria-label="경로"><h2 className="card-heading">경로<button type="button" className="link" onClick={() => setTab('route')}>편집</button></h2>
            <RouteLine waypoints={map?.waypoints ?? []} next={nextIndex} pose={livePose} /></section>
          <section className="card tiles" aria-label="센서 수신"><h2 className="card-heading">센서 수신</h2>
            <SensorBars rows={topicKeys.map(key => { const topic = state?.topics[key]; const status = view.serverProblem ? 'unknown' : topic?.status ?? 'never_received'
              return { name: names[key], hz: status === 'receiving' ? topic?.receive_hz ?? null : null, status, text: status === 'receiving' ? '측정 중' : labels[status] } })} /></section>
          <section className="card alerts mini" aria-label="최근 알림"><h2 className="card-heading">최근 알림<button type="button" className="link" onClick={() => setTab('alerts')}>전체 보기</button></h2>
            {state?.alerts.length ? <ul className="alert-line">{state.alerts.slice(0, 4).map(alert => <li key={alert.id} className={alert.severity}><i /><time dateTime={alert.at}>{timeText(alert.at).slice(0, 5)}</time><span>{alert.message.replace(/^데모 · /, '')}</span></li>)}</ul> : <p className="all-clear"><i aria-hidden="true">✓</i>이상 없음</p>}</section>
          <ActionBar demo={demo} live={live} view={view} delta={delta} request={request} />
        </div>}
        {tab === 'route' && <div className="route-grid">
          <MapView map={map} view={view} delta={delta} onPick={waypointMode ? setPicked : undefined} highlight={highlight} picked={waypointMode ? picked : null} />
          <WaypointPanel demo={demo} map={map} view={view} document={waypointDocument} locked={locked} problem={waypointProblem} onChange={changeWaypoint} mode={waypointMode} picked={picked} setMode={setWaypointMode} setPicked={setPicked} onSelect={setHighlight} />
        </div>}
        {/* 알림: 타일 4개(지속 중 · 오류 · 주의 · 안내) → 긴 목록 하나 */}
        {tab === 'alerts' && <div className="tab-grid">
          <div className="kpi-row">
            <section className="card kpi" aria-label="지속 중인 알림"><h2 className="card-heading">지속 중</h2><div className="big"><strong>{activeAlerts.length}</strong><span>건</span></div>
              {activeAlerts.length ? <span className="alert-dots" role="img" aria-label={`지속 중 ${activeAlerts.length}건`}>{activeAlerts.slice(0, 8).map(a => <i key={a.id} className={a.severity} />)}</span> : <p className="all-clear"><i aria-hidden="true">✓</i>이상 없음</p>}</section>
            {(['error', 'warning', 'info'] as const).map(severity => { const rows = bySeverity(severity)
              return <section key={severity} className={`card kpi sev-${severity} ${rows.length ? '' : 'zero'}`} aria-label={severityNames[severity]}><h2 className="card-heading">{severityNames[severity]}</h2><div className="big"><strong>{rows.length}</strong><span>건</span></div>
                <span className="alert-dots" role="img" aria-label={`${severityNames[severity]} ${rows.length}건`}>{rows.slice(0, 8).map(a => <i key={a.id} className={a.active ? severity : `${severity} past`} />)}</span></section> })}
          </div>
          <section className="card alerts wide" aria-label="최근 알림"><h2 className="card-heading">최근 알림<small>흐린 점은 끝난 알림</small></h2>
            {alerts.length ? <ul>{alerts.map(alert => <AlertRow key={alert.id} alert={alert} />)}</ul> : <p className="empty">최근 알림이 없어요</p>}</section>
        </div>}
        {/* 상태: 타일 4개(연결 · 이동 · 순찰 프로그램 · 센서) → 수신 표 → (데모) 도구 */}
        {tab === 'status' && <div className="tab-grid">
          <div className="kpi-row">
            <section className="card kpi" aria-label="연결"><h2 className="card-heading">연결{connection !== 'connected' && <Badge status={connection} />}</h2>
              <div className="big"><strong>{state?.bridge.last_received_at ? ageText(state.bridge.age_s, delta) : '—'}</strong></div>
              <small>{state?.bridge.last_received_at ? `마지막 수신 ${timeText(state.bridge.last_received_at)}` : '수신 기록 없음'}</small>
              <ReceiveTimeline cells={recent.received} label={`최근 ${TIMELINE_S}초 수신 ${recent.received.filter(Boolean).length}회`} /></section>
            <section className="card kpi" aria-label="이동"><h2 className="card-heading">이동<Badge status={motionStatus} /></h2>
              <div className={`big ${retained ? 'muted' : ''}`}><strong>{value ? value.linear_speed_mps.toFixed(2) : '—'}</strong><span>m/s</span></div>
              <small>{!view.serverProblem && state?.motion.rotating ? '회전 중 · ' : ''}{retained ? '마지막 수신 값' : value ? '주행 정보로 추정' : '주행 정보 수신 대기'}</small>
              <Sparkline values={recent.speeds} max={0.8} label={`최근 ${HISTORY_S}초 속도`} /></section>
            <section className="card kpi" aria-label="순찰 프로그램"><h2 className="card-heading">순찰 프로그램</h2>
              <div className="big"><strong>{patrol?.state ? patrolLabel(patrol.state, patrol.reason).label : patrol?.update_count ? '꺼짐' : '대기'}</strong></div>
              <small>{launcherNote(state?.launcher)}</small></section>
            <section className="card kpi" aria-label="센서"><h2 className="card-heading">센서</h2>
              <div className="big"><strong>{receiving}</strong><span>/ {topicKeys.length} 수신 중</span></div>
              <ProgressBar done={receiving} total={topicKeys.length} /></section>
          </div>
          <Reception state={state} serverProblem={view.serverProblem} delta={delta} />
          {demo && <DemoTools demo={demo} />}
          <footer><a href={demo ? '/' : '/demo'}>{demo ? '실제 수신 화면으로 →' : '가상 제어 데모 보기 →'}</a><span>표시 시각 Asia/Seoul</span></footer>
        </div>}
      </main>
    </div>
  </div>
}
