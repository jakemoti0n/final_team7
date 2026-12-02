/**
 * 관제 화면 「분리수거 수거함」 카드의 계산 (화면 그리기와 나눠 단위 시험).
 * 서버: GET /api/v1/eco (상태), POST /api/v1/eco/reset (수거함 비움). 근거: PRD 하단 디스플레이 v0.3.10 「집계 기간」
 * Pi는 평생 누적을 보내고, 서버가 비운 순간의 누적을 기준점으로 빼서 판정한다. 그래서 Pi가 꺼져 있어도 비울 수 있다.
 */
export type EcoJudgement = { state: 'initial' | 'positive' | 'negative'; level?: number; rate_percent?: number; correct?: number; total?: number }
export type EcoCounts = { correct: number; total: number }
export type EcoStatus = {
  eco: EcoJudgement
  receiving: boolean
  last_received_at: string | null
  age_s: number | null
  quality: string | null
  since_reset: EcoCounts | null
  reset_at: string | null
  reset_pending: boolean
  min_samples: number
  saved: boolean
}

const count = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 0
const text = (v: unknown): v is string | null => v === null || typeof v === 'string'

/** 서버 응답을 검사. 모양이 다르면 null (화면은 「읽을 수 없음」) */
export function parseEcoStatus(value: unknown): EcoStatus | null {
  const v = value as Partial<Record<keyof EcoStatus, unknown>> | null
  if (!v || typeof v !== 'object') return null
  const eco = v.eco as Partial<EcoJudgement> | null
  if (!eco || !['initial', 'positive', 'negative'].includes(eco.state as string)) return null
  const since = v.since_reset as Partial<EcoCounts> | null
  if (since !== null && !(since && count(since.correct) && count(since.total) && since.correct <= since.total)) return null
  if (typeof v.receiving !== 'boolean' || typeof v.reset_pending !== 'boolean' || typeof v.saved !== 'boolean') return null
  if (!text(v.last_received_at) || !text(v.reset_at) || !text(v.quality) || !count(v.min_samples)) return null
  if (!(v.age_s === null || (typeof v.age_s === 'number' && v.age_s >= 0))) return null
  return v as EcoStatus
}

/** 지금 나무가 어떤지와 그 이유 한 줄 */
export function judgementText(s: EcoStatus): string {
  const { eco } = s
  if (eco.state !== 'initial') return `${eco.state === 'positive' ? '잘 되고 있음' : '개선 필요'} · 성공률 ${eco.rate_percent} % · 나무 ${eco.level}/4단계`
  if (s.last_received_at === null) return s.reset_pending ? '판정 전 · 비운 뒤 첫 값을 기다리는 중' : '판정 전 · 아직 받은 값 없음'
  if (!s.receiving) return '판정 전 · 최근에 받지 못함 (Pi 꺼짐·연결 끊김)'
  if (s.quality !== 'ok') return `판정 전 · Pi가 셀 수 없다고 보냄 (${s.quality})`
  if (s.reset_pending) return '판정 전 · 비운 뒤 첫 값을 기다리는 중'
  if (s.since_reset && s.since_reset.total < s.min_samples) return `판정 전 · 비운 뒤 ${s.since_reset.total}건 (${s.min_samples}건부터 판정)`
  return '판정 전'
}

/** 비운 뒤 건수. 오래된 값도 보여 주되 그렇다고 밝힌다 */
export function countsText(s: EcoStatus): string {
  if (!s.since_reset) return s.reset_pending ? '비운 뒤 첫 값을 기다리는 중' : '받은 값 없음'
  const { correct, total } = s.since_reset
  return `확인 ${total}건 중 맞음 ${correct}건${s.receiving ? '' : ' (마지막으로 받은 값)'}`
}

export function resetQuestion(s: EcoStatus | null): string {
  const now = s?.since_reset ? `지금까지 센 ${s.since_reset.total}건을 빼고 ` : ''
  return `수거함을 비웠나요?\n${now}0건부터 다시 셉니다. 되돌릴 수 없습니다.`
}

/** 수거함 비움이 실패했을 때의 문구 (서버 오류 코드 → 한국어) */
export function resetErrorText(code: string | undefined, status: number): string {
  if (code === 'eco_state_unavailable') return '서버가 비움 기록을 저장하지 못했습니다. 서버의 /data 쓰기 권한·디스크를 확인하세요.'
  if (code === 'eco_not_configured') return '이 서버는 분리수거 성공률을 받지 않도록 설정되어 있습니다.'
  if (code === 'cross_site_request') return '다른 사이트에서 보낸 요청이라 거절했습니다. 이 주소에서 직접 다시 시도하세요.'
  return `수거함 비움을 하지 못했습니다 (${status}).`
}
