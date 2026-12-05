/**
 * 관제 화면 「분리수거 수거함」 카드의 계산 (화면 그리기와 나눠 단위 시험).
 * 서버: GET /api/v1/eco (전체 합계 + 로봇별 수거함), POST /api/v1/eco/reset?robot_id= (그 로봇의 수거함 비움).
 * 근거: PRD 하단 디스플레이 v0.3.10~11. 로봇마다 수거함과 Pi가 한 대씩 있고, 하단 화면 나무는 모든 로봇의 합계다.
 * Pi는 평생 누적을 보내고 서버가 비운 순간의 누적을 로봇별 기준점으로 빼므로, Pi가 꺼져 있어도 비울 수 있다.
 * 채움 단계(bin_fill, PRD v0.3.13)는 성공률과 따로인 지금 상태. 수거함 비움과 상관없다.
 */
import { BIN_FILL_LEVELS, type BinFillLevel } from '../visitor/visitor'
export type EcoJudgement = { state: 'initial' | 'positive' | 'negative'; level?: number; rate_percent?: number; correct?: number; total?: number }
export type EcoCounts = { correct: number; total: number }
/** level: 3단계, smooth: Pi가 판정에 쓴 지표(%), measured_at: Pi가 그 단계를 판정한 시각(UTC). 예전 Pi면 null */
export type BinFill = { level: BinFillLevel; smooth: number | null; measured_at: string | null }
export type EcoBin = {
  robot_id: string
  receiving: boolean
  included: boolean
  last_received_at: string | null
  age_s: number | null
  quality: string | null
  method: string | null
  since_reset: EcoCounts | null
  reset_at: string | null
  reset_pending: boolean
  bin_fill: BinFill | null
}
export type EcoStatus = { eco: EcoJudgement; robots: EcoBin[]; min_samples: number; saved: boolean }

const count = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 0
const text = (v: unknown): v is string | null => v === null || typeof v === 'string'

function parseBin(value: unknown): EcoBin | null {
  const v = value as Partial<Record<keyof EcoBin, unknown>> | null
  if (!v || typeof v !== 'object' || typeof v.robot_id !== 'string' || !v.robot_id) return null
  const since = v.since_reset as Partial<EcoCounts> | null
  if (since !== null && !(since && count(since.correct) && count(since.total) && since.correct <= since.total)) return null
  if (typeof v.receiving !== 'boolean' || typeof v.included !== 'boolean' || typeof v.reset_pending !== 'boolean') return null
  if (!text(v.last_received_at) || !text(v.reset_at) || !text(v.quality) || !text(v.method)) return null
  if (!(v.age_s === null || (typeof v.age_s === 'number' && v.age_s >= 0))) return null
  const fill = (v.bin_fill ?? null) as Partial<BinFill> | null   // 예전 서버면 없다 → 모름
  if (fill !== null && !(typeof fill === 'object' && BIN_FILL_LEVELS.includes(fill.level as BinFillLevel)
    && (fill.smooth === null || (typeof fill.smooth === 'number' && Number.isFinite(fill.smooth))) && text(fill.measured_at))) return null
  return { ...v, bin_fill: fill } as EcoBin
}

/** 서버 응답을 검사. 모양이 다르면 null (화면은 「읽을 수 없음」) */
export function parseEcoStatus(value: unknown): EcoStatus | null {
  const v = value as Partial<Record<keyof EcoStatus, unknown>> | null
  if (!v || typeof v !== 'object') return null
  const eco = v.eco as Partial<EcoJudgement> | null
  if (!eco || !['initial', 'positive', 'negative'].includes(eco.state as string)) return null
  if (!Array.isArray(v.robots) || typeof v.saved !== 'boolean' || !count(v.min_samples)) return null
  const robots = v.robots.map(parseBin)
  if (robots.some(r => r === null)) return null
  return { eco: eco as EcoJudgement, robots: robots as EcoBin[], min_samples: v.min_samples, saved: v.saved }
}

/** 하단 화면 나무(모든 로봇 합계)가 지금 어떤지와 그 이유 한 줄 */
export function totalText(s: EcoStatus): string {
  const { eco } = s
  if (eco.state !== 'initial') return `${eco.state === 'positive' ? '잘 되고 있음' : '개선 필요'} · 성공률 ${eco.rate_percent} % · 나무 ${eco.level}/4단계 · 합계 ${eco.total}건`
  if (!s.robots.some(r => r.last_received_at)) return '판정 전 · 아직 받은 값 없음'
  const parts = s.robots.filter(r => r.included && r.since_reset)
  if (!parts.length) return '판정 전 · 지금 합계에 넣을 수거함 없음'
  const total = parts.reduce((sum, r) => sum + r.since_reset!.total, 0)
  if (total < s.min_samples) return `판정 전 · 합계 ${total}건 (${s.min_samples}건부터 판정)`
  return '판정 전'
}

/** 로봇 한 대의 수거함이 합계에 들어가는지와 그 이유 */
export function binState(r: EcoBin): string {
  if (!r.last_received_at) return r.reset_pending ? '비운 뒤 첫 값을 기다리는 중' : 'Pi에게서 받은 값 없음'
  if (!r.receiving) return '최근에 받지 못함 (Pi 꺼짐·연결 끊김) · 합계에서 빠짐'
  if (r.quality !== 'ok') return `Pi가 셀 수 없다고 보냄 (${r.quality}) · 합계에서 빠짐`
  if (r.reset_pending) return '비운 뒤 첫 값을 기다리는 중'
  if (!r.included) return '판정에 쓰지 않는 확인 방법 · 합계에서 빠짐'
  return '합계에 들어감'
}

/** 비운 뒤 건수 (오래된 값이어도 마지막 값을 보인다. 합계에서 빠졌는지는 binState가 밝힘) */
export function countsText(r: EcoBin): string {
  if (!r.since_reset) return r.reset_pending ? '—' : '받은 값 없음'
  const { correct, total } = r.since_reset
  return `확인 ${total}건 중 맞음 ${correct}건${total ? ` (${Math.floor(100 * correct / total)} %)` : ''}`
}

const FILL_LABEL: Record<BinFillLevel, string> = { empty: '비어 있음', filling: '차는 중', near_full: '거의 가득 · 비울 때' }

/** 채움 단계 한 줄 (판정 시각은 화면이 붙인다). 최근에 받지 못했으면 마지막 값임을 밝힌다 */
export function fillText(r: EcoBin): string {
  if (!r.bin_fill) return r.last_received_at ? '모름 (Pi가 채움 단계를 보내지 않음)' : '받은 값 없음'
  const { level, smooth } = r.bin_fill
  return `${FILL_LABEL[level]}${smooth === null ? '' : ` · 지표 ${smooth.toFixed(1)}`}${r.receiving ? '' : ' · 마지막 값'}`
}

/** 비울 때가 됐는가 (카드에서 그 줄을 눈에 띄게) */
export function needsEmptying(r: EcoBin): boolean {
  return r.receiving && r.bin_fill?.level === 'near_full'
}

export function resetQuestion(r: EcoBin): string {
  const now = r.since_reset ? `지금까지 센 ${r.since_reset.total}건을 빼고 ` : ''
  return `${r.robot_id}의 수거함을 비웠나요?\n${now}0건부터 다시 셉니다. 다른 로봇의 수거함은 그대로입니다. 되돌릴 수 없습니다.`
}

/** 수거함 비움이 실패했을 때의 문구 (서버 오류 코드 → 한국어) */
export function resetErrorText(code: string | undefined, status: number): string {
  if (code === 'eco_state_unavailable') return '서버가 비움 기록을 저장하지 못했습니다. 서버의 /data 쓰기 권한·디스크를 확인하세요.'
  if (code === 'eco_not_configured') return '이 서버는 분리수거 성공률을 받지 않도록 설정되어 있습니다.'
  if (code === 'invalid_robot_id') return '로봇 이름이 맞지 않거나, 수거함을 둘 수 있는 로봇 수(max_robots)를 넘었습니다.'
  if (code === 'cross_site_request') return '다른 사이트에서 보낸 요청이라 거절했습니다. 이 주소에서 직접 다시 시도하세요.'
  return `수거함 비움을 하지 못했습니다 (${status}).`
}
