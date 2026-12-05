import { describe, expect, it } from 'vitest'
import { binState, countsText, fillText, needsEmptying, parseEcoStatus, resetErrorText, resetQuestion, totalText, type EcoBin, type EcoStatus } from './eco'

const bin: EcoBin = {
  robot_id: 'LIMBO-01', receiving: true, included: true, last_received_at: '2026-12-02T05:00:00Z', age_s: 12, quality: 'ok',
  method: 'ai_bin_inspection', since_reset: { correct: 3, total: 5 }, reset_at: '2026-12-02T01:00:00Z', reset_pending: false,
  bin_fill: { level: 'filling', smooth: 52.4, measured_at: '2026-12-02T04:58:00Z' },
}
const base: EcoStatus = { eco: { state: 'initial' }, robots: [bin, { ...bin, robot_id: 'LIMBO-02', since_reset: { correct: 6, total: 8 } }], min_samples: 20, saved: true }

describe('분리수거 수거함 카드 (로봇별 수거함, 나무는 합계)', () => {
  it('서버 응답 모양을 검사한다', () => {
    expect(parseEcoStatus(base)).toEqual(base)
    expect(parseEcoStatus({ ...base, robots: [] })).not.toBeNull()
    const empty = { ...bin, since_reset: null, last_received_at: null, age_s: null, quality: null, method: null }
    expect(parseEcoStatus({ ...base, robots: [empty] })).not.toBeNull()
    expect(parseEcoStatus(null)).toBeNull()
    expect(parseEcoStatus({ ...base, eco: { state: 'great' } })).toBeNull()
    expect(parseEcoStatus({ ...base, robots: 'LIMBO-01' })).toBeNull()
    expect(parseEcoStatus({ ...base, robots: [{ ...bin, since_reset: { correct: 6, total: 5 } }] })).toBeNull()
    expect(parseEcoStatus({ ...base, robots: [{ ...bin, robot_id: '' }] })).toBeNull()
    expect(parseEcoStatus({ ...base, robots: [{ ...bin, included: 'yes' }] })).toBeNull()
    // 채움 단계: 예전 서버(없음)는 모름, 모양이 틀리면 거부
    const { bin_fill: _, ...old } = bin
    expect(parseEcoStatus({ ...base, robots: [old] })?.robots[0].bin_fill).toBeNull()
    expect(parseEcoStatus({ ...base, robots: [{ ...bin, bin_fill: { level: 'empty', smooth: null, measured_at: null } }] })).not.toBeNull()
    expect(parseEcoStatus({ ...base, robots: [{ ...bin, bin_fill: { level: 'full', smooth: 1, measured_at: null } }] })).toBeNull()
    expect(parseEcoStatus({ ...base, robots: [{ ...bin, bin_fill: { level: 'empty', smooth: '1', measured_at: null } }] })).toBeNull()
  })

  it('합계가 판정되면 성공률·단계·합계 건수', () => {
    expect(totalText({ ...base, eco: { state: 'positive', level: 4, rate_percent: 92, correct: 23, total: 25 } }))
      .toBe('잘 되고 있음 · 성공률 92 % · 나무 4/4단계 · 합계 25건')
    expect(totalText({ ...base, eco: { state: 'negative', level: 2, rate_percent: 73, correct: 22, total: 30 } }))
      .toBe('개선 필요 · 성공률 73 % · 나무 2/4단계 · 합계 30건')
  })

  it('합계가 판정 전이면 이유를 고른다', () => {
    const none = { ...bin, last_received_at: null, since_reset: null }
    expect(totalText({ ...base, robots: [none] })).toBe('판정 전 · 아직 받은 값 없음')
    expect(totalText({ ...base, robots: [{ ...bin, included: false, receiving: false }] })).toBe('판정 전 · 지금 합계에 넣을 수거함 없음')
    expect(totalText(base)).toBe('판정 전 · 합계 13건 (20건부터 판정)')   // 5 + 8
    expect(totalText({ ...base, robots: [base.robots[1], { ...bin, included: false }] })).toBe('판정 전 · 합계 8건 (20건부터 판정)')
  })

  it('로봇마다 합계에 들어가는지 밝힌다', () => {
    expect(binState(bin)).toBe('합계에 들어감')
    expect(binState({ ...bin, last_received_at: null, since_reset: null })).toBe('Pi에게서 받은 값 없음')
    expect(binState({ ...bin, last_received_at: null, since_reset: null, reset_pending: true })).toBe('비운 뒤 첫 값을 기다리는 중')
    expect(binState({ ...bin, receiving: false, included: false })).toBe('최근에 받지 못함 (Pi 꺼짐·연결 끊김) · 합계에서 빠짐')
    expect(binState({ ...bin, quality: 'camera_error', included: false })).toBe('Pi가 셀 수 없다고 보냄 (camera_error) · 합계에서 빠짐')
    expect(binState({ ...bin, method: 'model_prediction', included: false })).toBe('판정에 쓰지 않는 확인 방법 · 합계에서 빠짐')
  })

  it('비운 뒤 건수와 그 로봇만의 성공률', () => {
    expect(countsText(bin)).toBe('확인 5건 중 맞음 3건 (60 %)')
    expect(countsText({ ...bin, since_reset: { correct: 0, total: 0 } })).toBe('확인 0건 중 맞음 0건')
    expect(countsText({ ...bin, since_reset: null })).toBe('받은 값 없음')
    expect(countsText({ ...bin, since_reset: null, reset_pending: true })).toBe('—')
  })

  it('비움 확인 문구는 그 로봇만 비운다고 밝힌다', () => {
    expect(resetQuestion(bin)).toBe('LIMBO-01의 수거함을 비웠나요?\n지금까지 센 5건을 빼고 0건부터 다시 셉니다. 다른 로봇의 수거함은 그대로입니다. 되돌릴 수 없습니다.')
    expect(resetQuestion({ ...bin, since_reset: null })).toBe('LIMBO-01의 수거함을 비웠나요?\n0건부터 다시 셉니다. 다른 로봇의 수거함은 그대로입니다. 되돌릴 수 없습니다.')
    expect(resetErrorText('eco_state_unavailable', 503)).toContain('저장하지 못했습니다')
    expect(resetErrorText('invalid_robot_id', 422)).toContain('max_robots')
    expect(resetErrorText(undefined, 500)).toBe('수거함 비움을 하지 못했습니다 (500).')
  })
})

describe('수거함 채움 단계 (PRD v0.3.13, 수거함 비움과 따로)', () => {
  it('단계와 지표, 오래된 값은 마지막 값이라고', () => {
    expect(fillText(bin)).toBe('차는 중 · 지표 52.4')
    expect(fillText({ ...bin, bin_fill: { level: 'near_full', smooth: 71, measured_at: null } })).toBe('거의 가득 · 비울 때 · 지표 71.0')
    expect(fillText({ ...bin, bin_fill: { level: 'empty', smooth: null, measured_at: null } })).toBe('비어 있음')
    expect(fillText({ ...bin, receiving: false })).toBe('차는 중 · 지표 52.4 · 마지막 값')
    expect(fillText({ ...bin, bin_fill: null })).toBe('모름 (Pi가 채움 단계를 보내지 않음)')
    expect(fillText({ ...bin, bin_fill: null, last_received_at: null })).toBe('받은 값 없음')
  })

  it('거의 가득이고 지금 받고 있을 때만 비울 때로 표시', () => {
    const full = { ...bin, bin_fill: { level: 'near_full', smooth: 71, measured_at: null } } as const
    expect(needsEmptying(full)).toBe(true)
    expect(needsEmptying({ ...full, receiving: false })).toBe(false)
    expect(needsEmptying(bin)).toBe(false)
  })
})
