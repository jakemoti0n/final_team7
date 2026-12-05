import { useCallback, useEffect, useState } from 'react'
import { api } from '../../auth'
import { ageText, timeText } from '../../format'
import { Card } from '../../components/Card'
import { binState, countsText, fillText, needsEmptying, parseEcoStatus, resetErrorText, resetQuestion, totalText, type EcoBin, type EcoStatus } from './eco'

const POLL_MS = 5000

/**
 * 플릿 현황의 「분리수거 수거함」. 로봇마다 수거함과 Raspberry Pi가 한 대씩 있고(PRD v0.3.11),
 * 하단 화면 나무(장면 ⑤)는 모든 로봇의 합계다. 그래서 위에 합계 판정, 아래에 로봇별 건수와 그 로봇의 「수거함 비움」.
 * 비움은 서버가 로봇별로 기억하므로 그 로봇의 Pi가 꺼져 있어도 누를 수 있다
 */
export function EcoCard() {
  const [status, setStatus] = useState<EcoStatus | null>(null)
  const [off, setOff] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await api('/api/v1/eco', { cache: 'no-store', signal })
      if (response.status === 404) { setOff(true); return }
      if (!response.ok) { setProblem(`분리수거 상태를 읽지 못했습니다 (${response.status}).`); return }
      const parsed = parseEcoStatus(await response.json())
      setOff(false)
      setStatus(parsed)
      setProblem(parsed ? '' : '분리수거 상태를 읽을 수 없습니다 (서버 응답 형식).')
    } catch (exc) {
      if ((exc as Error).name !== 'AbortError') setProblem('서버에 연결할 수 없어 분리수거 상태를 갱신하지 못했습니다.')
    }
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    const timer = setInterval(() => void load(controller.signal), POLL_MS)
    return () => { clearInterval(timer); controller.abort() }
  }, [load])
  const reset = async (bin: EcoBin) => {
    if (!window.confirm(resetQuestion(bin))) return
    setBusy(bin.robot_id)
    setNotice('')
    try {
      const response = await api(`/api/v1/eco/reset?robot_id=${encodeURIComponent(bin.robot_id)}`, { method: 'POST', cache: 'no-store' })
      if (!response.ok) {
        const body = await response.json().catch(() => null)
        setProblem(resetErrorText(body?.error?.code, response.status))
        return
      }
      const parsed = parseEcoStatus(await response.json())
      if (parsed) setStatus(parsed)
      setProblem('')
      const after = parsed?.robots.find(r => r.robot_id === bin.robot_id)
      setNotice(after?.reset_pending ? `${bin.robot_id} 수거함을 비웠습니다. 그 Pi가 다음에 보내는 값부터 0건으로 셉니다.` : `${bin.robot_id} 수거함을 비웠습니다. 지금부터 0건으로 다시 셉니다.`)
    } catch {
      setProblem('서버에 연결할 수 없어 수거함 비움을 하지 못했습니다.')
    } finally {
      setBusy(null)
    }
  }
  if (off) return <Card title="분리수거 수거함" className="eco-card"><div className="eco-body">
    <p className="muted">이 서버는 분리수거 성공률을 받지 않도록 설정되어 있습니다(ECO_TOKEN 없음).</p>
  </div></Card>
  return <Card title="분리수거 수거함" className="eco-card"><div className="eco-body">
    <div className="eco-total">
      <span className="eco-label">하단 화면 나무 · 모든 로봇 합계</span>
      <p className="eco-judgement" data-testid="eco-judgement">{status ? totalText(status) : '불러오는 중…'}</p>
    </div>
    {status && <ul className="eco-bins" aria-label="로봇별 수거함">{status.robots.map(bin => <li key={bin.robot_id} data-testid="eco-bin" className={needsEmptying(bin) ? 'eco-bin-full' : undefined}>
      <div className="eco-bin-head"><strong>{bin.robot_id}</strong><span className="muted" data-testid="eco-bin-state">{binState(bin)}</span></div>
      <dl>
        <div><dt>채움</dt><dd data-testid="eco-fill">{fillText(bin)}{bin.bin_fill?.measured_at ? ` · ${timeText(bin.bin_fill.measured_at)} 판정` : ''}</dd></div>
        <div><dt>비운 뒤</dt><dd data-testid="eco-counts">{countsText(bin)}</dd></div>
        <div><dt>마지막 수신</dt><dd>{bin.last_received_at ? `${timeText(bin.last_received_at)} · ${ageText(bin.age_s)}` : '받은 적 없음'}</dd></div>
        <div><dt>마지막 비움</dt><dd data-testid="eco-reset-at">{bin.reset_at ? timeText(bin.reset_at) : '기록 없음'}</dd></div>
      </dl>
      <button type="button" onClick={() => void reset(bin)} disabled={busy !== null}>{busy === bin.robot_id ? '비우는 중…' : `${bin.robot_id} 수거함 비움`}</button>
    </li>)}</ul>}
    <p className="muted">그 로봇의 재활용 통을 비운 뒤 누르세요. 다른 로봇의 수거함은 그대로이고, Pi가 꺼져 있어도 됩니다.</p>
    {status && !status.saved && <p className="muted">이 서버는 비움 기록을 파일에 남기지 않습니다(eco_state_file 없음). 서버를 다시 켜면 잊습니다.</p>}
    {notice && <p className="auth-notice" role="status">{notice}</p>}
    {problem && <p className="auth-error" role="alert">{problem}</p>}
  </div></Card>
}
