import { useCallback, useEffect, useState } from 'react'
import { api } from '../../auth'
import { ageText, timeText } from '../../format'
import { Card } from '../../components/Card'
import { countsText, judgementText, parseEcoStatus, resetErrorText, resetQuestion, type EcoStatus } from './eco'

const POLL_MS = 5000

/**
 * 플릿 현황의 「분리수거 수거함」: 하단 디스플레이 나무(장면 ⑤)의 지금 판정과 비운 뒤 건수, 「수거함 비움」 버튼.
 * 비움은 서버가 기억하므로(PRD v0.3.10) Raspberry Pi가 꺼져 있어도 누를 수 있다
 */
export function EcoCard() {
  const [status, setStatus] = useState<EcoStatus | null>(null)
  const [off, setOff] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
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
  const reset = async () => {
    if (!window.confirm(resetQuestion(status))) return
    setBusy(true)
    setNotice('')
    try {
      const response = await api('/api/v1/eco/reset', { method: 'POST', cache: 'no-store' })
      if (!response.ok) {
        const body = await response.json().catch(() => null)
        setProblem(resetErrorText(body?.error?.code, response.status))
        return
      }
      const parsed = parseEcoStatus(await response.json())
      if (parsed) setStatus(parsed)
      setProblem('')
      setNotice(parsed?.reset_pending ? '비웠습니다. Pi가 다음에 보내는 값부터 0건으로 셉니다.' : '비웠습니다. 지금부터 0건으로 다시 셉니다.')
    } catch {
      setProblem('서버에 연결할 수 없어 수거함 비움을 하지 못했습니다.')
    } finally {
      setBusy(false)
    }
  }
  if (off) return <Card title="분리수거 수거함" className="eco-card"><div className="eco-body">
    <p className="muted">이 서버는 분리수거 성공률을 받지 않도록 설정되어 있습니다(ECO_TOKEN 없음).</p>
  </div></Card>
  return <Card title="분리수거 수거함" className="eco-card"><div className="eco-body">
    <p className="eco-judgement" data-testid="eco-judgement">{status ? judgementText(status) : '불러오는 중…'}</p>
    {status && <dl>
      <div><dt>비운 뒤</dt><dd data-testid="eco-counts">{countsText(status)}</dd></div>
      <div><dt>마지막 수신</dt><dd>{status.last_received_at ? `${timeText(status.last_received_at)} · ${ageText(status.age_s)}` : '받은 적 없음'}</dd></div>
      <div><dt>마지막 비움</dt><dd data-testid="eco-reset-at">{status.reset_at ? timeText(status.reset_at) : '기록 없음'}</dd></div>
    </dl>}
    {status && !status.saved && <p className="muted">이 서버는 비움 기록을 파일에 남기지 않습니다(eco_state_file 없음). 서버를 다시 켜면 잊습니다.</p>}
    <div className="eco-actions">
      <button type="button" onClick={() => void reset()} disabled={busy || !status}>{busy ? '비우는 중…' : '수거함 비움'}</button>
      <span className="muted">재활용 통을 비운 뒤 누르세요. Pi가 꺼져 있어도 됩니다.</span>
    </div>
    {notice && <p className="auth-notice" role="status">{notice}</p>}
    {problem && <p className="auth-error" role="alert">{problem}</p>}
  </div></Card>
}
